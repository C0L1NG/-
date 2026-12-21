const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
function service(path, request) {
  const mod = { exports: {} };
  vm.runInNewContext(fs.readFileSync(path, "utf8"), {
    module: mod,
    require: () => ({ request }),
  });
  return mod.exports;
}
function makePage(request, app) {
  const pager = service("miniprogram/services/pager.js", request);
  let page;
  vm.runInNewContext(
    fs.readFileSync("miniprogram/pages/ledger/index.js", "utf8"),
    {
      require: () => ({
        ...pager,
        localizedPage: (p) => (page = p),
        syncPrivacy() {},
      }),
      getApp: () => app,
    },
  );
  page.setData = (values) => Object.assign(page.data, values);
  return page;
}

test("owner rebuilds reordered pages once and never publishes a partial ranking", async () => {
  const rows = Array.from({ length: 40 }, (_, id) => ({ id }));
  let version = "old",
    calls = 0;
  const { fetchPages } = service(
    "admin_miniprogram/services/loaded-pages.js",
    async (page) => {
      calls++;
      return {
        items: rows.slice((page - 1) * 20, page * 20),
        rankVersion: version,
        page,
        total: 40,
        totalPages: 2,
      };
    },
  );
  const args = [(p) => p, 1, 1, () => true];
  const initial = await fetchPages(...args);
  rows.unshift(rows.pop());
  version = "new";
  const data = await fetchPages(
    (p) => p,
    2,
    2,
    () => true,
    initial.items,
    initial.rankVersion,
  );
  assert.equal(data.items.length, 40);
  assert.equal(data.items[0].id, 39);
  assert.equal(calls, 4);
});
test("cached ledger after login recovers from page zero and uses returned cursor", async () => {
  const app = { globalData: { loggedOut: true } },
    urls = [];
  const page = makePage(async (url) => {
    urls.push(url);
    return {
      items: [{ id: urls.length }],
      total: 2,
      totalPages: 2,
      page: urls.length,
      nextCursor: "a|b",
    };
  }, app);
  await page.onLoad();
  await page.onShow();
  assert.equal(urls.length, 0);
  app.globalData = { sessionVersion: 1 };
  await page.onShow();
  assert.equal(page.data.page, 1);
  assert.equal(page.data.error, "");
  await page.loadMore();
  assert.match(urls[1], /cursor=a%7Cb/);
});
test("agent offset fallback re-reads a moving boundary without dropping an entry", async () => {
  const rows = Array.from({ length: 100 }, (_, id) => ({ id }));
  const page = makePage(
    async (url) => {
      const page = +new URL(url, "https://example.org").searchParams.get(
        "page",
      );
      return {
        items: rows.slice(50 * (page - 1), 50 * page),
        totalPages: Math.ceil(rows.length / 50),
        page,
        total: rows.length,
      };
    },
    { globalData: {} },
  );
  await page.onLoad();
  rows.unshift({ id: 101 });
  await page.loadMore();
  await page.loadMore();
  assert.equal(page.data.items.length, 101);
  assert.equal(page.data.items[0].id, 101);
});
