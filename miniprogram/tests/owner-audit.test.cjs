const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

test("native request failures supply localized feedback instead of an empty audit", async () => {
  const message = "请求未能完成，请稍后重试。";
  for (const root of ["miniprogram", "admin_miniprogram"]) {
    for (const [errMsg, code] of [
      ["request:fail network unavailable", "NETWORK_UNAVAILABLE"],
      ["request:fail timeout", "NETWORK_TIMEOUT"],
    ]) {
      const runtime = {
        module: { exports: {} },
        require: () => ({ API_BASE_URL: "https://example.invalid" }),
        wx: {
          getStorageSync: () => "test-token",
          request: ({ fail }) => fail({ errMsg }),
        },
      };
      vm.runInNewContext(
        fs.readFileSync(root + "/services/api.js", "utf8"),
        runtime,
      );
      await assert.rejects(runtime.module.exports.request("/test"), {
        code,
        message,
      });
    }
  }
});

test("owner audit sends search and inclusive UTC day, ignores old filters", async () => {
  let page;
  const requests = [];
  const shared = {
    module: { exports: {} },
    require: () => ({
      request: (url) =>
        new Promise((resolve) => requests.push({ url, resolve })),
    }),
  };
  vm.runInNewContext(
    fs.readFileSync("admin_miniprogram/services/loaded-pages.js", "utf8"),
    shared,
  );
  vm.runInNewContext(
    fs.readFileSync("admin_miniprogram/pages/audit/index.js", "utf8"),
    {
      wx: { getStorageSync: () => "owner-token" },
      require: (path) =>
        path.endsWith("/locale")
          ? {
              localizedPage: (value) => {
                page = value;
              },
            }
          : shared.module.exports,
    },
  );
  page.setData = (patch) => Object.assign(page.data, patch);
  Object.assign(page.data, {
    search: "FL / 6",
    from: "2026-11-30",
    to: "2026-11-30",
  });
  const first = page.apply();
  const second = page.clear();
  assert.match(
    requests[0].url,
    /q=FL%20%2F%206&from=2026-11-30&to=2026-12-01$/,
  );
  assert.match(requests[1].url, /pageSize=20$/);
  requests[1].resolve({ items: [{ id: "new" }], page: 1, totalPages: 1 });
  await second;
  requests[0].resolve({ items: [{ id: "old" }], page: 1, totalPages: 1 });
  await first;
  assert.equal(page.data.items[0].id, "new");
});

test("refresh failure retains the loaded audit pages and expanded order", async () => {
  let page;
  const calls = [];
  vm.runInNewContext(
    fs.readFileSync("admin_miniprogram/pages/audit/index.js", "utf8"),
    {
      wx: { getStorageSync: () => "owner-token" },
      require: (path) =>
        path.endsWith("/locale")
          ? {
              localizedPage: (value) => {
                page = value;
              },
            }
          : {
              fetchPages: (url, first, last) => {
                calls.push([url(first), url(last)]);
                return Promise.reject(new Error("Offline"));
              },
            },
    },
  );
  page.setData = (patch) => Object.assign(page.data, patch);
  Object.assign(page.data, {
    items: [{ id: "order-1" }, { id: "order-2" }],
    page: 2,
    totalPages: 3,
    open: "order-2",
    updatedAt: "2026-11-30 14:32 UTC",
  });
  await page.onShow();
  assert.equal(page.data.items.length, 2);
  assert.equal(page.data.open, "order-2");
  assert.equal(page.data.updatedAt, "2026-11-30 14:32 UTC");
  assert.equal(page.data.error, "Offline");
  assert.match(calls[0][1], /sort=activity&page=2&/);
});

test("invalid range cannot retry old conditions or lose its error on refresh", async () => {
  let page,
    requests = 0;
  vm.runInNewContext(
    fs.readFileSync("admin_miniprogram/pages/audit/index.js", "utf8"),
    {
      require: () => ({
        localizedPage: (obj) => (page = obj),
        fetchPages: async () => {
          requests++;
          return null;
        },
      }),
    },
  );
  page.setData = (values) => Object.assign(page.data, values);
  Object.assign(page.data, {
    from: "2026-03-21",
    to: "2026-03-01",
    error: "offline",
  });
  page.apply();
  await page.retry();
  await page.load(true);
  assert.equal(requests, 0);
  assert.equal(page.data.invalidRange, true);
  await page.clear();
  assert.equal(requests, 1);
  assert.equal(page.data.invalidRange, false);
});
