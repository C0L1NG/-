const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

function mount(file, request) {
  let definition;
  vm.runInNewContext(fs.readFileSync(file, "utf8"), {
    require: (name) =>
      name.endsWith("/locale")
        ? {
            localizedPage: (value) => (definition = value),
            translate: (text) => text,
          }
        : name.includes("privacy")
          ? { syncPrivacy() {} }
          : { request },
    Page: (value) => {
      definition = value;
    },
    wx: { getStorageSync: () => "session" },
    getApp: () => ({}),
  });
  return {
    ...definition,
    data: { ...definition.data },
    setData(patch) {
      Object.assign(this.data, patch);
    },
  };
}

test("agent keeps the last balance and can update activity when overview fails", async () => {
  const page = mount("miniprogram/pages/home/index.js", async (path) => {
    if (path.includes("overview"))
      throw Object.assign(new Error("unavailable"), { statusCode: 500 });
    return { items: [{ id: "new", commissionAmount: "12.30" }] };
  });
  page.data.overview = { balance: "10.00" };
  await page.load();
  assert.equal(page.data.overview.balance, "10.00");
  assert.equal(page.data.items[0].id, "new");
  assert.equal(page.authFailure, false);
  assert.match(page.data.error, /概览/);
});

test("owner daily brief updates independently from full-period overview", async () => {
  const page = mount(
    "admin_miniprogram/pages/dashboard/index.js",
    async (path) => {
      if (path.includes("period=day")) return { paidOrderCount: 3 };
      throw new Error("unavailable");
    },
  );
  page.data.all = { totalGmv: "50.00" };
  await page.load();
  assert.equal(page.data.all.totalGmv, "50.00");
  assert.equal(page.data.day.paidOrderCount, 3);
  assert.equal(page.data.loading, false);
});

test("agent clears cached money on identity denial while retaining network-failure behavior", async () => {
  const page = mount("miniprogram/pages/home/index.js", async () => {
    throw Object.assign(new Error("revoked"), { statusCode: 401 });
  });
  page.data.overview = { balance: "123.45" };
  page.data.items = [{ id: "private" }];
  page.data.updatedAt = "yesterday";
  await page.load();
  assert.equal(page.data.overview, null);
  assert.equal(page.data.items.length, 0);
  assert.equal(page.data.updatedAt, "");
});

test("progress keeps the latest successful data after out-of-order refreshes", async () => {
  const pending = [];
  const page = mount(
    "miniprogram/pages/progress/index.js",
    () => new Promise((resolve, reject) => pending.push({ resolve, reject })),
  );
  const old = page.load();
  await Promise.resolve();
  const current = page.load();
  await Promise.resolve();
  pending[1].resolve({
    monthEarned: "200.00",
    ownEarnings: "140.00",
    teamEarnings: "60.00",
  });
  await current;
  pending[0].resolve({
    monthEarned: "100.00",
    ownEarnings: "70.00",
    teamEarnings: "30.00",
  });
  await old;
  const failing = page.load();
  await Promise.resolve();
  pending[2].reject(new Error("network"));
  await failing;
  assert.equal(page.data.summary.monthEarned, "200.00");
  assert.equal(page.data.share, 70);
  assert.equal(page.data.loading, false);
  assert.equal(page.data.error, "network");
});

test("daily data cannot survive UTC rollover or access denial", async () => {
  let status = 500;
  const page = mount(
    "admin_miniprogram/pages/dashboard/index.js",
    async (path) => {
      if (path.includes("period=day")) throw { statusCode: status };
      return { platformTotalRevenue: "200.00" };
    },
  );
  page.data.dayDate = "2001-01-01";
  page.data.day = { paidOrderCount: 99 };
  await page.load();
  assert.equal(page.data.day, null);
  assert.match(page.data.allAt, /UTC/);
  page.data.dayDate = new Date().toISOString().slice(0, 10);
  page.data.day = { paidOrderCount: 33 };
  await page.load();
  assert.equal(page.data.day.paidOrderCount, 33);
  status = 403;
  await page.load();
  assert.equal(page.data.all, null);
  assert.equal(page.data.day, null);
});

test("owner child retry replays refresh at the last page, or the original append", async () => {
  let page,
    fail = true;
  const calls = [];
  vm.runInNewContext(
    fs.readFileSync("admin_miniprogram/pages/team/index.js", "utf8"),
    {
      wx: { getStorageSync: () => "same" },
      require: () => ({
        localizedPage: (p) => (page = p),
        fetchPages: async (url, first, last) => {
          calls.push([first, last]);
          if (fail) throw new Error("offline");
          return { page: last, totalPages: 2, items: [{ id: "new" }] };
        },
      }),
    },
  );
  page.setData = (patch) => Object.assign(page.data, patch);
  Object.assign(page.data, { open: "owner", childPage: 1, childTotalPages: 1 });
  await page.children(true);
  fail = false;
  await page.retryChildren();
  assert.equal(page.data.children[0].id, "new");
  fail = true;
  await page.children();
  fail = false;
  await page.retryChildren();
  assert.deepEqual(calls, [
    [1, 1],
    [1, 1],
    [2, 2],
    [2, 2],
  ]);
});

test("home expands exactly the selected activity and both clients format signs", () => {
  const page = mount("miniprogram/pages/home/index.js", async () => ({}));
  const tap = (id) => page.toggleEntry({ currentTarget: { dataset: { id } } });
  tap("last-month");
  assert.equal(page.data.entryId, "last-month");
  tap("new");
  assert.equal(page.data.entryId, "new");
  tap("new");
  assert.equal(page.data.entryId, "");
  for (const root of ["miniprogram", "admin_miniprogram"]) {
    const module = { exports: {} };
    vm.runInNewContext(fs.readFileSync(root + "/services/format.wxs", "utf8"), {
      module,
    });
    const { tone, amount } = module.exports;
    assert.equal(tone("-10.01"), "refund-amount");
    assert.equal(tone("0.00"), "neutral");
    assert.equal(tone("0.01"), "gain");
    assert.equal(amount("-10000.01"), "−10,000.01");
  }
});
