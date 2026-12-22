const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const base = path.resolve(__dirname, "..");
const tick = () => new Promise((resolve) => setImmediate(resolve));

function appWith(api, storage = {}) {
  let app;
  vm.runInNewContext(fs.readFileSync(path.join(base, "app.js"), "utf8"), {
    require: () => api,
    App(value) {
      app = value;
    },
    wx: {
      showToast() {},
      showModal: ({ success }) => success({ confirm: true }),
      getStorageSync: (key) => storage[key],
      setStorageSync: (key, value) => {
        storage[key] = value;
      },
      removeStorageSync: (key) => {
        delete storage[key];
      },
    },
    decodeURIComponent,
    Promise,
  });
  return app;
}

test("ready includes server login/binding; warm scan queues and retains referral", async () => {
  const calls = [],
    releases = [];
  const app = appWith({
    login(ref) {
      calls.push(ref);
      return new Promise((resolve) => releases.push(resolve));
    },
  });
  app.onLaunch({ query: { scene: "r=ROOT" } });
  app.onShow({ query: { scene: "r=ROOT" } });
  await tick();
  assert.deepEqual(calls, ["ROOT"]);
  let ready = false;
  app.ready.then(() => {
    ready = true;
  });
  await tick();
  assert.equal(ready, false);
  app.onShow({ query: { ref: "NEWROOT" } });
  releases[0]({ agent: { parentId: "parent" } });
  await tick();
  assert.deepEqual(calls, ["ROOT", "NEWROOT"]);
  releases[1]({ agent: { parentId: "other-parent" } });
  await app.ready;
  assert.equal(app.globalData.authenticated, true);
});

test("token expiration renews concurrent requests only once", async () => {
  const storage = {},
    calls = [];
  let logins = 0;
  const context = {
    module: { exports: {} },
    require() {
      return { API_BASE_URL: "https://test" };
    },
    wx: {
      getStorageSync(key) {
        return storage[key];
      },
      setStorageSync(key, value) {
        storage[key] = value;
      },
      removeStorageSync(key) {
        delete storage[key];
      },
      login({ success }) {
        logins++;
        setImmediate(() => success({ code: "wx-code" }));
      },
      request(opts) {
        calls.push(opts.url);
        setImmediate(() =>
          opts.success(
            opts.url.endsWith("/login")
              ? { statusCode: 200, data: { accessToken: "new-token" } }
              : {
                  statusCode: storage.agent_access_token ? 200 : 401,
                  data: { ok: true },
                },
          ),
        );
      },
    },
    Promise,
  };
  vm.runInNewContext(
    fs.readFileSync(path.join(base, "services/api.js"), "utf8"),
    context,
  );
  const api = context.module.exports;
  await Promise.all([
    api.request("/api/agent/overview"),
    api.request("/api/agent/team"),
  ]);
  assert.equal(logins, 1);
  assert.equal(storage.agent_access_token, "new-token");
  assert.equal(calls.filter((x) => x.endsWith("/login")).length, 1);
});

test("team and ledger retain the 101st record through pagination", async () => {
  const requests = [];
  const fake = {
    request(url) {
      requests.push(url);
      const page = Number(
        new URL(url, "https://test").searchParams.get("page"),
      );
      const start = (page - 1) * 50;
      return Promise.resolve({
        items: Array.from({ length: Math.min(50, 101 - start) }, (_, i) => ({
          id: String(start + i),
        })),
        page,
        total: 101,
        totalPages: 3,
      });
    },
  };
  let pager;
  const module = { exports: {} };
  vm.runInNewContext(
    fs.readFileSync(path.join(base, "services/pager.js"), "utf8"),
    { require: () => fake, module, Set, Promise },
  );
  pager = module.exports;
  for (const resource of ["team", "ledger"]) {
    let page;
    vm.runInNewContext(
      fs.readFileSync(path.join(base, `pages/${resource}/index.js`), "utf8"),
      {
        require: (name) =>
          name.endsWith("/locale")
            ? {
                localizedPage(value) {
                  page = value;
                },
              }
            : pager,
        Page(value) {
          page = value;
        },
        getApp: () => ({ ready: Promise.resolve() }),
        wx: { stopPullDownRefresh() {} },
        Date,
        Promise,
      },
    );
    page.setData = (values) => Object.assign(page.data, values);
    page.data.month = "2026-10";
    await page.reload();
    await page.loadMore();
    await page.loadMore();
    assert.equal(page.data.items.length, 101);
    assert.equal(page.data.page, 3);
  }
  assert.equal(requests.length, 6);
});

test("old filter response cannot overwrite a refreshed list", async () => {
  const releases = [];
  const module = { exports: {} };
  vm.runInNewContext(
    fs.readFileSync(path.join(base, "services/pager.js"), "utf8"),
    {
      require: () => ({
        request: () => new Promise((resolve) => releases.push(resolve)),
      }),
      module,
      Set,
      Promise,
    },
  );
  const { reset, pageLoader } = module.exports;
  const page = {
    data: { items: [], page: 0, totalPages: 1, loading: false },
    setData(values) {
      Object.assign(this.data, values);
    },
  };
  const old = pageLoader(page, () => "/old");
  reset(page);
  const current = pageLoader(page, () => "/current");
  releases[1]({ items: [{ id: "current" }], page: 1, totalPages: 1, total: 1 });
  await current;
  releases[0]({ items: [{ id: "old" }], page: 1, totalPages: 1, total: 1 });
  await old;
  assert.equal(page.data.items.map((x) => x.id).join(","), "current");
});

test("the four tabs and all referenced page files exist", () => {
  const app = JSON.parse(fs.readFileSync(path.join(base, "app.json"), "utf8"));
  assert.deepEqual(
    app.tabBar.list.map((x) => x.text),
    ["首页", "进展", "明细", "我的"],
  );
  for (const page of app.pages)
    for (const ext of ["js", "json", "wxml", "wxss"])
      assert.ok(fs.existsSync(path.join(base, `${page}.${ext}`)));
});

test("both native projects have parseable JavaScript and complete page files", () => {
  for (const folder of [base, path.resolve(base, "../admin_miniprogram")]) {
    const app = JSON.parse(
      fs.readFileSync(path.join(folder, "app.json"), "utf8"),
    );
    for (const page of app.pages)
      for (const ext of ["js", "json", "wxml", "wxss"])
        assert.ok(
          fs.existsSync(path.join(folder, `${page}.${ext}`)),
          `${page}.${ext}`,
        );
    function check(dir) {
      for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
        const file = path.join(dir, entry.name);
        if (entry.isDirectory()) check(file);
        else if (file.endsWith(".js"))
          new vm.Script(fs.readFileSync(file, "utf8"), { filename: file });
      }
    }
    check(folder);
  }
});

test("ledger refresh replaces loaded pages without resetting the active filter", async () => {
  const module = { exports: {} };
  const paths = [];
  const items = (ids) => ids.map((id) => ({ id, commissionAmount: "1.00" }));
  vm.runInNewContext(
    fs.readFileSync(path.join(base, "services/pager.js"), "utf8"),
    {
      module,
      require: () => ({
        request: async (url) => {
          paths.push(url);
          const page = paths.length;
          return {
            page,
            total: 4,
            totalPages: 2,
            items: items(page === 1 ? ["new", "old1"] : ["old2", "old3"]),
          };
        },
      }),
    },
  );
  const ledger = {
    data: {
      page: 2,
      role: "PARENT",
      items: items(["old1", "old2", "old3", "old4"]),
    },
    setData(values) {
      Object.assign(this.data, values);
    },
  };
  await module.exports.refreshLoaded(
    ledger,
    (page) => "/activity?page=" + page + "&roleType=" + ledger.data.role,
  );
  assert.deepEqual(paths, [
    "/activity?page=1&roleType=PARENT",
    "/activity?page=2&roleType=PARENT",
  ]);
  assert.equal(
    ledger.data.items.map((item) => item.id).join(","),
    "new,old1,old2,old3",
  );
  assert.equal(ledger.data.role, "PARENT");
});

test("failed scan retries the original referral across restart and lost response", async () => {
  const storage = {};
  const calls = [];
  const failures = [new Error("offline"), new Error("response lost")];
  const api = {
    async login(referral) {
      calls.push(referral);
      if (failures.length) throw failures.shift();
      return { agent: { id: "new-user" } };
    },
    translate: (text) => text,
    feedback: (text) => text,
  };
  const original = appWith(api, storage);
  original.onLaunch({ query: { scene: "r=ROOT01" } });
  await assert.rejects(original.ready);
  const restarted = appWith(api, storage);
  restarted.onLaunch({});
  await assert.rejects(restarted.ready);
  await restarted.authenticate();
  assert.deepEqual(calls, ["ROOT01", "ROOT01", "ROOT01"]);
  assert.equal(restarted.globalData.authenticated, true);
  assert.equal(restarted.globalData.pendingReferral, "");
  restarted.onShow({ query: { scene: "r=ROOT01" } });
  await restarted.ready;
  assert.equal(calls.length, 3);
});

test("explicitly declining the scan unblocks a rejected invitation", async () => {
  const storage = {};
  const calls = [];
  const app = appWith(
    {
      async login(referral) {
        calls.push(referral);
        if (referral) throw new Error("invalid referral");
        return {};
      },
      feedback: (text) => text,
      translate: (text) => text,
    },
    storage,
  );
  app.onLaunch({ query: { ref: "INVALID" } });
  await assert.rejects(app.ready);
  app.abandonReferral((referral) => app.authenticate(referral));
  await app.ready;
  assert.deepEqual(calls, ["INVALID", ""]);
  assert.equal(storage.folio_pending_referral, undefined);
});

test("scan after explicit logout is retained until manual login or decline", async () => {
  const calls = [],
    storage = {};
  const app = appWith(
    {
      login: async (ref) => {
        calls.push(ref);
        return {};
      },
      translate: (v) => v,
    },
    storage,
  );
  app.globalData.loggedOut = true;
  app.onShow({ query: { scene: "r%3DROOT" } });
  await tick();
  assert.equal(app.globalData.loggedOut, true);
  assert.equal(storage.folio_pending_referral, "ROOT");
  assert.deepEqual(calls, []);
  await app.authenticate();
  assert.deepEqual(calls, ["ROOT"]);
  assert.equal(storage.folio_pending_referral, undefined);
  app.globalData.loggedOut = true;
  app.globalData.authenticated = false;
  app.onShow({ query: { ref: "OTHER" } });
  app.abandonReferral((ref) => app.authenticate(ref));
  await app.ready;
  assert.deepEqual(calls, ["ROOT", ""]);
});

test("explicit logout survives a cold restart with a pending invitation", async () => {
  const storage = { folio_manual_logout: true },
    calls = [];
  const api = {
    login: async (ref) => {
      calls.push(ref);
      return {};
    },
  };
  const first = appWith(api, storage);
  first.onLaunch({});
  first.onShow({ query: { ref: "NEW" } });
  const cold = appWith(api, storage);
  cold.onLaunch({});
  cold.onShow({});
  await tick();
  assert.deepEqual(calls, []);
  assert.equal(cold.globalData.pendingReferral, "NEW");
  await cold.authenticate();
  assert.deepEqual(calls, ["NEW"]);
  assert.equal(storage.folio_manual_logout, undefined);
});

test("guest checkout does not register an agent or claim a client-side payment", async () => {
  const app = appWith({
    login() {
      assert.fail("unexpected login");
    },
  });
  const link = {
    path: "pages/checkout/index",
    query: { ticket: "signed-checkout" },
  };
  app.onLaunch(link);
  app.onShow(link);
  assert.equal(app.globalData.loggedOut, true);
  let page,
    payments = 0;
  const paths = [];
  vm.runInNewContext(
    fs.readFileSync(path.join(base, "pages/checkout/index.js"), "utf8"),
    {
      require(name) {
        if (name.endsWith("/locale"))
          return {
            localizedPage(value) {
              page = value;
            },
          };
        if (name.endsWith("/config"))
          return { API_BASE_URL: "https://example.invalid" };
        return {
          matchesTenant: () => true,
          request() {
            assert.fail("no agent authorization");
          },
        };
      },
      wx: {
        hideShareMenu() {},
        request({ url, header, data, success }) {
          assert.equal(header, undefined);
          assert.equal(data.ticket, "signed-checkout");
          paths.push(url.split("/").pop());
          success({
            statusCode: 200,
            data: url.endsWith("status")
              ? { status: payments === 2 ? "verifying" : "pending" }
              : { package: "prepay_id=test" },
          });
        },
        login({ success }) {
          success({ code: "one-time-grant" });
        },
        requestPayment({ success, fail }) {
          payments++;
          if (payments === 2) fail();
          else success();
        },
      },
    },
  );
  page.setData = (patch) => Object.assign(page.data, patch);
  page.onLoad(link.query);
  await tick();
  await Promise.all([page.pay(), page.pay()]);
  assert.equal(payments, 1);
  assert.deepEqual(paths, ["status", "prepay", "status"]);
  assert.equal(page.data.order.status, "pending");
  await page.pay();
  await page.pay();
  assert.equal(page.data.order.status, "verifying");
  assert.equal(payments, 2);
  assert.ok(!page.onShareAppMessage().path.includes("signed-checkout"));
});
