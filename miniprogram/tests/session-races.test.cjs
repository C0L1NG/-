const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const tick = () => new Promise((resolve) => setImmediate(resolve));

function client(role, TENANT_ID) {
  const storage = {
    [`${role}_access_token`]: "old",
    admin_login_method: "wechat",
  };
  const pending = [];
  const launches = [];
  const app = { globalData: { authenticated: true } };
  const context = {
    module: { exports: {} },
    require: () => ({ API_BASE_URL: "https://test", TENANT_ID }),
    getApp: () => app,
    Promise,
    wx: {
      getStorageSync: (key) => storage[key],
      setStorageSync: (key, value) => {
        storage[key] = value;
      },
      removeStorageSync: (key) => {
        delete storage[key];
      },
      login: ({ success }) => success({ code: "wx-code" }),
      reLaunch(options) {
        launches.push(options.url);
      },
      request: (options) => pending.push(options),
    },
  };
  const folder = role === "agent" ? "miniprogram" : "admin_miniprogram";
  vm.runInNewContext(
    fs.readFileSync(
      path.resolve(__dirname, `../../${folder}/services/api.js`),
      "utf8",
    ),
    context,
  );
  const api = context.module.exports;
  function finish(suffix, data = {}, statusCode = 200) {
    const index = pending.findIndex((item) => item.url.endsWith(suffix));
    assert.ok(index >= 0, `Missing request: ${suffix}`);
    pending.splice(index, 1)[0].success({ statusCode, data });
  }
  return { api, storage, pending, finish, app, launches };
}
for (const role of ["agent", "admin"]) {
  if (role === "agent")
    test(`${role}: logout blocks a late renewal token and request replay`, async () => {
      const { api, storage, pending, finish } = client(role);
      const outcome = api.request(`/api/${role}/overview`).then(
        () => "resolved",
        (e) => e.code || e.statusCode,
      );
      finish("/overview", {}, 401);
      await tick();
      assert.ok(pending.some((item) => item.url.includes("login")));
      const logout = api.logout();
      finish("/logout");
      await logout;
      finish(role === "agent" ? "/login" : "/admin-login", {
        accessToken: "late",
      });
      assert.equal(await outcome, "SESSION_CANCELLED");
      assert.equal(storage[`${role}_access_token`], undefined);
      if (role === "admin") assert.equal(storage.admin_login_method, undefined);
      assert.equal(pending.length, 0);
      await assert.rejects(api.request(`/api/${role}/overview`), {
        code: "SESSION_CANCELLED",
      });
    });
  test(`${role}: a 401 arriving after logout cannot start renewal`, async () => {
    const { api, pending, finish } = client(role);
    const outcome = api
      .request(`/api/${role}/overview`)
      .catch((e) => e.statusCode);
    const logout = api.logout();
    finish("/logout");
    await logout;
    finish("/overview", {}, 401);
    assert.equal(await outcome, 401);
    assert.equal(pending.length, 0);
  });
  test(`${role}: failed server logout still clears locally; explicit login is allowed`, async () => {
    const { api, storage, finish } = client(role);
    const logout = api.logout().catch((e) => e.statusCode);
    finish("/logout", {}, 503);
    assert.equal(await logout, 503);
    assert.equal(storage[`${role}_access_token`], undefined);
    const login = api.login();
    await tick();
    finish(role === "agent" ? "/login" : "/admin-login", {
      accessToken: "fresh",
    });
    await login;
    assert.equal(storage[`${role}_access_token`], "fresh");
  });
  test(`${role}: old explicit login cannot overwrite a new session`, async () => {
    const { api, storage, pending, finish } = client(role);
    const old = api.login().catch((e) => e.code);
    await tick();
    const oldRequest = pending.shift();
    const logout = api.logout();
    finish("/logout");
    await logout;
    const fresh = api.login();
    await tick();
    finish(role === "agent" ? "/login" : "/admin-login", {
      accessToken: "fresh",
    });
    await fresh;
    oldRequest.success({ statusCode: 200, data: { accessToken: "late-old" } });
    assert.equal(await old, "SESSION_CANCELLED");
    assert.equal(storage[`${role}_access_token`], "fresh");
  });
}

for (const role of ["agent", "admin"]) {
  test(`${role}: a late wx.login callback after logout cannot send a new login`, async () => {
    const storage = { [`${role}_access_token`]: "old" },
      pending = [];
    let completeWx;
    const context = {
      module: { exports: {} },
      require: () => ({ API_BASE_URL: "https://test" }),
      Promise,
      wx: {
        getStorageSync: (key) => storage[key],
        setStorageSync: (key, value) => {
          storage[key] = value;
        },
        removeStorageSync: (key) => {
          delete storage[key];
        },
        login: ({ success }) => {
          completeWx = success;
        },
        request: (item) => pending.push(item),
      },
    };
    const folder = role === "agent" ? "miniprogram" : "admin_miniprogram";
    vm.runInNewContext(
      fs.readFileSync(
        path.resolve(__dirname, `../../${folder}/services/api.js`),
        "utf8",
      ),
      context,
    );
    const api = context.module.exports;
    const login = api.login().catch((e) => e.code);
    await tick();
    const logout = api.logout();
    pending.shift().success({ statusCode: 200, data: { ok: true } });
    await logout;
    completeWx({ code: "late-code" });
    assert.equal(await login, "SESSION_CANCELLED");
    assert.equal(pending.length, 0);
  });
}

test("agent logout destroys cached tab pages and removes account identity before server confirmation", async () => {
  const { api, storage, launches, finish, app } = client("agent");
  storage.agent_user_id = "previous-user";
  const pending = api.logout().catch(() => {});
  assert.deepEqual(launches, ["/pages/profile/index"]);
  assert.equal(storage.agent_user_id, undefined);
  assert.equal(app.globalData.loggedOut, true);
  finish("/logout", {}, 503);
  await pending;
});

test("agent authorization denial clears all cached tabs; a failed renewal cannot retain the old account", async () => {
  for (const status of [401, 403]) {
    const { api, launches, finish, storage } = client("agent");
    const result = api
      .request("/api/agent/overview")
      .catch((e) => e.statusCode);
    finish("/overview", {}, status);
    if (status === 401) {
      await tick();
      finish("/login", {}, 401);
    }
    assert.equal(await result, status);
    assert.deepEqual(launches, ["/pages/profile/index"]);
    assert.equal(storage.agent_access_token, undefined);
  }
});

for (const role of ["agent", "admin"]) {
  test(`${role}: explicit revocation requires fresh login without replaying the request`, async () => {
    const { api, launches, pending, finish, storage } = client(role);
    const outcome = api
      .request(`/api/${role}/withdrawals`, { method: "POST" })
      .catch((e) => e.statusCode);
    finish("/withdrawals", { code: "SESSION_REVOKED" }, 401);
    await tick();
    assert.equal(pending.length, 0);
    assert.equal(await outcome, 401);
    assert.equal(storage[`${role}_access_token`], undefined);
    assert.equal(launches.length, 1);
  });
}

test("admin: permission loss, expired password login and rejected WeChat renewal remove cached pages", async () => {
  for (const [method, status] of [
    ["password", 401],
    ["wechat", 403],
    ["wechat", 401],
  ]) {
    const { api, launches, finish, storage } = client("admin");
    storage.admin_login_method = method;
    const outcome = api
      .request("/api/admin/overview")
      .catch((e) => e.statusCode);
    finish("/overview", {}, status);
    assert.equal(await outcome, status);
    assert.equal(storage.admin_access_token, undefined);
    assert.equal(storage.admin_login_method, undefined);
    assert.deepEqual(launches, ["/pages/login/index"]);
  }
});

test("admin: logout immediately closes financial pages even if server revocation is delayed", async () => {
  const { api, launches, finish } = client("admin");
  const pending = api.logout();
  assert.deepEqual(launches, ["/pages/login/index"]);
  finish("/logout");
  await pending;
});

for (const role of ["agent", "admin"])
  test(
    role + ": reject an unexpected tenant before storing a session",
    async () => {
      const { api, storage, pending } = client(role, "alpha");
      const outcome = api.login().catch((e) => e.statusCode);
      await tick();
      const item = pending.shift();
      assert.equal(item.header["X-Folio-Tenant"], "alpha");
      item.success({
        statusCode: 200,
        data: { accessToken: "wrong" },
        header: { "x-folio-tenant": "bravo" },
      });
      assert.equal(await outcome, 403);
      assert.notEqual(storage[role + "_access_token"], "wrong");
    },
  );
test("admin: concurrent expired writes never renew or replay without MFA", async () => {
  const { api, pending, launches, finish } = client("admin");
  const calls = [1, 2].map(() =>
    api.request("/review", { method: "POST" }).catch((e) => e.statusCode),
  );
  finish("/review", {}, 401);
  finish("/review", {}, 401);
  assert.deepEqual(await Promise.all(calls), [401, 401]);
  assert.equal(pending.length, 0);
  assert.equal(launches.length, 1);
});

test("both independent packages enforce identical tenant response rules", () => {
  const sources = ["admin_miniprogram", "miniprogram"].map(
    (dir) =>
      fs
        .readFileSync(
          path.resolve(__dirname, "../../", dir, "services/api.js"),
          "utf8",
        )
        .split("const { API_BASE_URL")[0],
  );
  assert.equal(sources[0], sources[1]);
  for (const role of ["admin", "agent"]) {
    const { api } = client(role, "alpha");
    if (role === "agent") {
      assert.equal(api.matchesTenant({ "X-Folio-Tenant": "alpha" }), true);
      assert.equal(api.matchesTenant(null), false);
      assert.equal(
        api.matchesTenant({
          "x-folio-tenant": "alpha",
          "X-Folio-Tenant": "alpha",
        }),
        false,
      );
    }
  }
});
