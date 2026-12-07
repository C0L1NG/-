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
    wx: {},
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
