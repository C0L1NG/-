const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

function mount(request, storage = new Map(), ready = Promise.resolve()) {
  let definition;
  vm.runInNewContext(
    fs.readFileSync("miniprogram/pages/withdrawals/index.js", "utf8"),
    {
      require: (name) =>
        name.endsWith("/locale")
          ? {
              localizedPage: (value) => (definition = value),
              translate: (text) =>
                require("../services/locale").translate(text, "en"),
            }
          : name.includes("privacy")
            ? { syncPrivacy() {} }
            : name.endsWith("/withdrawal-recovery")
              ? require("../services/withdrawal-recovery")
              : { request },
      Page: (page) => {
        definition = page;
      },
      getApp: () => ({ ready }),
      wx: {
        getStorageSync: (key) =>
          key === "agent_user_id"
            ? storage.get(key) || "qa-user"
            : storage.get(key),
        setStorageSync: (key, value) => storage.set(key, value),
        removeStorageSync: (key) => storage.delete(key),
        showToast() {},
      },
    },
  );
  return {
    ...definition,
    storageKey: "agent_withdrawal_intent:qa-user",
    data: { ...definition.data, total: 45 },
    setData(patch) {
      Object.assign(this.data, patch);
    },
  };
}
const tick = () => new Promise(setImmediate);

test("withdrawal paging ignores reversed responses and hidden-page results", async () => {
  const pending = [];
  const page = mount(
    (path) => new Promise((resolve) => pending.push({ path, resolve })),
  );
  const first = page.load();
  page.next();
  function resolve(offset, id) {
    for (const item of pending.slice(offset, offset + 3))
      item.resolve(
        item.path.includes("/withdrawal-eligibility")
          ? { balance: id }
          : { items: [{ id, verified: true }], total: 45 },
      );
  }
  resolve(3, "page-2");
  await tick();
  resolve(0, "page-1");
  await first;
  assert.equal(page.data.page, 2);
  assert.equal(page.data.items[0].id, "page-2");
  assert.equal(page.data.wallet.balance, "page-2");
  const hidden = page.load();
  page.onHide();
  resolve(6, "hidden");
  await hidden;
  assert.equal(page.data.items[0].id, "page-2");
});

test("unknown withdrawal survives reload, locks its payload and looks up instead of duplicating", async () => {
  const storage = new Map();
  const accepted = new Map();
  let posts = 0;
  const request = async (path, options = {}) => {
    if (options.method === "POST") {
      posts++;
      accepted.set(options.data.idempotencyKey, {
        id: "bbbbbbbb-1111-4111-8111-111111111111",
        userId: "qa-user",
        accountScope: "agent",
        amount: options.data.amount,
        accountId: options.data.accountId,
        status: "pending",
      });
      throw new Error("response lost");
    }
    if (path.includes("withdrawal-intents"))
      return accepted.get(
        new URL(path, "https://test.local").searchParams.get("key"),
      );
    return path.includes("withdrawal-eligibility")
      ? { balance: "100.00", debtBalance: "0.00" }
      : { items: [], total: 0 };
  };
  const first = mount(request, storage);
  first.data.amount = "10.00";
  first.data.accountId = "11111111-1111-4111-8111-111111111111";
  await first.submit();
  assert.equal(first.data.recovering, true);
  first.onAmount({ detail: { value: "20.00" } });
  assert.equal(first.data.amount, "10.00");
  const resumed = mount(request, storage);
  resumed.onShow();
  await tick();
  assert.equal(resumed.data.amount, "10.00");
  await resumed.submit();
  assert.equal(posts, 1);
  assert.equal(storage.has("agent_withdrawal_intent:qa-user"), false);
  assert.equal(resumed.data.recovering, false);
});

test("a late result from another account cannot erase the current account draft", async () => {
  const storage = new Map();
  let finish;
  const page = mount(async (path, options = {}) => {
    if (options.method === "POST")
      return new Promise((resolve) => {
        finish = resolve;
      });
    if (path.includes("withdrawal-eligibility"))
      return { balance: "100.00", debtBalance: "0.00" };
    return { items: [], total: 0 };
  }, storage);
  page.data.amount = "10.00";
  page.data.accountId = "account-a";
  const pending = page.submit();
  await tick();
  const other = {
    amount: "99.00",
    accountId: "11111111-1111-4111-8111-222222222222",
    idempotencyKey: "intent-account-b",
  };
  storage.set("agent_user_id", "other");
  storage.set("agent_withdrawal_intent:other", other);
  await page.onShow();
  await tick();
  finish({ id: "accepted-a" });
  await pending;
  assert.equal(page.data.amount, "99.00");
  assert.equal(page.intent.idempotencyKey, "intent-account-b");
  assert.equal(storage.get("agent_withdrawal_intent:other"), other);
});

test("cold start waits for authenticated identity before reading a saved intent", async () => {
  const storage = new Map();
  let authenticated;
  let reads = 0;
  const ready = new Promise((resolve) => {
    authenticated = resolve;
  });
  const page = mount(
    async (path) => {
      reads++;
      return path.includes("withdrawal-eligibility")
        ? { balance: "100.00" }
        : { items: [], total: 0 };
    },
    storage,
    ready,
  );
  const shown = page.onShow();
  await tick();
  assert.equal(reads, 0);
  storage.set("agent_user_id", "new-owner");
  authenticated();
  await shown;
  await tick();
  assert.equal(page.storageKey, "agent_withdrawal_intent:new-owner");
  assert.equal(reads, 4);
});

test("recovery keeps the draft when the original request differs", async () => {
  const storage = new Map();
  let postCount = 0;
  const page = mount(async (path, options) => {
    if (options?.method === "POST") postCount++;
    return {
      id: "bbbbbbbb-1111-4111-8111-111111111111",
      userId: "qa-user",
      accountScope: "agent",
      amount: "5.00",
      accountId: "other",
      status: "rejected",
    };
  }, storage);
  page.intent = {
    amount: "10.00",
    accountId: "mine",
    idempotencyKey: "existing",
  };
  Object.assign(page.data, {
    amount: "10.00",
    accountId: "mine",
    recovering: true,
  });
  await page.submit();
  assert.equal(page.data.conflict, true);
  assert.equal(page.data.recovered.status, "rejected");
  assert.equal(storage.get(page.storageKey).amount, "10.00");
  assert.equal(postCount, 0);
});

test("matching recovery displays the rejected state and server reason", async () => {
  const storage = new Map();
  const page = mount(
    async (path) =>
      path.includes("/withdrawal-intents?")
        ? {
            id: "bbbbbbbb-1111-4111-8111-111111111111",
            userId: "qa-user",
            accountScope: "agent",
            amount: "10.00",
            accountId: "mine",
            status: "rejected",
            rejectionReason: "Review rejected",
          }
        : { items: [], total: 0 },
    storage,
  );
  page.intent = { amount: "10", accountId: "mine", idempotencyKey: "existing" };
  Object.assign(page.data, {
    amount: "10",
    accountId: "mine",
    recovering: true,
  });
  await page.submit();
  assert.equal(page.data.recovering, false);
  assert.equal(page.data.recovered.status, "rejected");
  assert.equal(page.data.recovered.rejectionReason, "Review rejected");
  assert.equal(storage.has(page.storageKey), false);
});

test("a failed draft write leaves the amount editable and sends no request", () => {
  const storage = new Map();
  storage.set = () => {
    throw new Error("Quota exceeded");
  };
  let requests = 0;
  const page = mount(() => {
    requests++;
  }, storage);
  page.data.amount = "10.00";
  page.data.accountId = "11111111-1111-4111-8111-111111111111";
  page.submit();
  assert.match(page.data.error, /本次请求尚未发送/);
  assert.equal(page.data.busy, false);
  page.onAmount({ detail: { value: "8.00" } });
  assert.equal(page.data.amount, "8.00");
  assert.equal(requests, 0);
});

test("failed history keeps the displayed page and retries the requested page independently", async () => {
  const pages = [];
  let walletDown = false;
  const page = mount(async (path) => {
    if (path.includes("withdrawal-eligibility")) {
      if (walletDown) throw new Error("offline");
      return { balance: "32.00" };
    }
    if (path.includes("payout-accounts")) return { items: [] };
    const n = Number(
      new URL(path, "https://test.local").searchParams.get("page"),
    );
    pages.push(n);
    if (pages.length === 2) throw new Error("timeout");
    return {
      items: Array.from({ length: 20 }, (_, i) => ({
        id: (n - 1) * 20 + i + 1,
      })),
      total: 45,
    };
  });
  await page.load();
  await page.next();
  assert.equal(page.data.page, 1);
  assert.equal(page.data.failedPage, 2);
  assert.equal(page.data.items[0].id, 1);
  assert.equal(page.data.wallet.balance, "32.00");
  walletDown = true;
  await page.retryLoad();
  assert.equal(page.data.page, 2);
  assert.equal(page.data.failedPage, 0);
  assert.equal(page.data.items[0].id, 21);
  assert.equal(page.data.items[19].id, 40);
  assert.equal(page.data.walletFailed, true);
  assert.equal(page.data.wallet, null);
  walletDown = false;
  await page.retryLoad();
  assert.equal(page.data.walletFailed, false);
  assert.deepEqual(pages, [1, 2, 2, 2]);
});

test("owner web shortcuts carry only an allowed destination and the selected locale", async () => {
  let page;
  const links = [];
  vm.runInNewContext(
    fs.readFileSync("admin_miniprogram/pages/dashboard/index.js", "utf8"),
    {
      require(name) {
        if (name.endsWith("/locale"))
          return {
            localizedPage(value) {
              page = value;
            },
          };
        if (name.endsWith("/config"))
          return { WEB_BASE_URL: "https://test.local" };
        return { request: async () => ({ ticket: "code&123" }) };
      },
      wx: {
        navigateTo({ url }) {
          links.push(decodeURIComponent(url.split("?url=")[1]));
        },
      },
    },
  );
  page.data.language = "en";
  for (const destination of [
    "dashboard",
    "treasury",
    "https://other.invalid/",
  ]) {
    page.web({ currentTarget: { dataset: { destination } } });
    await tick();
  }
  assert.deepEqual(
    links,
    ["dashboard", "treasury", "dashboard"].map(
      (destination) =>
        "https://test.local/login/#ticket=code%26123&destination=" +
        destination +
        "&lang=en",
    ),
  );
});

test("an owner with no current bank can submit a fresh reference and cannot duplicate a pending one", async () => {
  let posts = 0;
  const page = mount(async (path, options) => {
    if (options?.method === "POST") {
      posts++;
      assert.equal(options.data.vaultReference, "vault_newbank001");
      return { id: "new-bank", verified: false };
    }
    if (path.endsWith("/withdrawal-eligibility")) return { balance: "40.00" };
    if (path.endsWith("/payout-accounts") && posts)
      return { items: [{ id: "new-bank", provider: "bank", verified: false }] };
    return { items: [], total: 0 };
  });
  await page.onShow();
  page.inputBankReference({ detail: { value: "vault_newbank001" } });
  await page.resubmitBank();
  assert.equal(page.data.hasBank, true);
  assert.equal(page.data.accountId, "");
  page.inputBankReference({ detail: { value: "vault_newbank001" } });
  await page.resubmitBank();
  assert.equal(posts, 1);
});

test("past rejection does not enable duplicate verification after reopening", async () => {
  let posts = 0;
  const page = mount(async (path, options) => {
    if (options?.method === "POST") posts++;
    if (path.endsWith("/decisions"))
      return { items: [{ provider: "bank", reason: "previous" }] };
    if (path.endsWith("/payout-accounts"))
      return {
        items: [
          { provider: "bank", id: "a", label: "old", verified: true },
          { provider: "bank", id: "b", label: "new", verified: false },
        ],
      };
    return { items: [], total: 0 };
  });
  await page.onShow();
  assert.equal(page.data.activeBank, "old");
  assert.equal(page.data.bankAwaiting, true);
  assert.equal(page.data.pendingBank, "new");
  page.inputBankReference({ detail: { value: "vault_newbank001" } });
  await page.resubmitBank();
  assert.equal(posts, 0);
});
test("a retired draft cannot fall back to a replacement or post again", async () => {
  const storage = new Map([
    [
      "agent_withdrawal_intent:qa-user",
      {
        idempotencyKey: "intent-123456",
        amount: "10.00",
        accountId: "11111111-1111-4111-8111-222222222222",
      },
    ],
  ]);
  let posts = 0;
  const page = mount(async (path, options) => {
    if (options?.method === "POST") posts++;
    if (path.includes("withdrawal-intents"))
      throw { statusCode: 404, data: { code: "WITHDRAWAL_INTENT_NOT_FOUND" } };
    if (path.endsWith("/payout-accounts"))
      return { items: [{ id: "new111111", label: "new", verified: true }] };
    return { items: [], total: 0, balance: "100.00" };
  }, storage);
  await page.onShow();
  assert.match(page.data.accountLabel, /222222/);
  await page.submit();
  assert.equal(posts, 0);
  assert.equal(page.data.accountId, "");
  assert.equal(page.data.recovering, false);
});

test("editing survives a same-label replacement without silently selecting it", async () => {
  let id = "old";
  const sent = [];
  const page = mount(async (path, o) => {
    if (o?.method === "POST") {
      sent.push(o.data);
      return { status: "pending" };
    }
    if (path.endsWith("payout-accounts"))
      return { items: [{ id, label: "same", verified: true }] };
    return { items: [], total: 0, balance: "100.00" };
  });
  await page.onShow();
  page.onAmount({ detail: { value: "19.99" } });
  page.onHide();
  id = "replacement";
  await page.onShow();
  await page.load();
  assert.equal(page.data.amount, "19.99");
  assert.equal(page.data.accountId, "");
  await page.submit();
  assert.equal(sent.length, 0);
  page.selectAccount({ detail: { value: 0 } });
  await page.submit();
  assert.equal(sent[0].accountId, "replacement");
});
test("only explicit re-confirmation after a missing lookup can send the saved request", async () => {
  const id = "11111111-1111-4111-8111-111111111111";
  const key = "agent_withdrawal_intent:qa-user",
    draft = {
      accountId: id,
      amount: "5.00",
      idempotencyKey: "intent-draft-01",
    };
  const storage = new Map([[key, draft]]);
  let posts = 0;
  const page = mount(async (path, o) => {
    if (o?.method === "POST") {
      posts++;
      assert.deepEqual(o.data, draft);
      return {
        id: "bbbbbbbb-1111-4111-8111-111111111111",
        amount: draft.amount,
        userId: "qa-user",
        accountScope: "agent",
        status: "pending",
      };
    }
    if (path.includes("withdrawal-intents"))
      throw { statusCode: 404, data: { code: "WITHDRAWAL_INTENT_NOT_FOUND" } };
    if (path.endsWith("payout-accounts"))
      return { items: [{ id, label: "same", verified: true }] };
    return { items: [], total: 0, balance: "100.00" };
  }, storage);
  await page.onShow();
  await page.submit();
  await page.submit();
  assert.equal(posts, 0);
  assert.equal(page.data.confirmKey, draft.idempotencyKey);
  const locale = require("../services/locale");
  assert.match(
    locale.feedback(page.data.error, "en"),
    /Check the amount and account/,
  );
  await page.confirmResubmit();
  assert.equal(posts, 1);
  assert.equal(storage.has(key), false);
  storage.set(key, { idempotencyKey: "malformed" });
  await page.onShow();
  await page.submit();
  assert.equal(posts, 1);
  assert.equal(page.data.storageFailed, true);
  assert.equal(storage.get(key).idempotencyKey, "malformed");
});

test("malformed or foreign success receipts preserve the same key and never repost", async () => {
  const valid = {
    id: "bbbbbbbb-1111-4111-8111-111111111111",
    userId: "qa-user",
    accountScope: "agent",
    amount: "10.00",
    status: "pending",
  };
  for (const receipt of [
    null,
    {},
    { ...valid, userId: "else" },
    { ...valid, accountScope: "platform" },
    { ...valid, amount: "10.01" },
    { ...valid, status: "unknown" },
    { ...valid, id: "" },
    { ...valid, id: "not-a-uuid" },
  ]) {
    const storage = new Map();
    let posts = 0;
    const page = mount(async (path, options) => {
      if (options?.method === "POST") {
        posts++;
        return receipt;
      }
      if (path.includes("withdrawal-intents"))
        return { ...valid, accountId: "11111111-1111-4111-8111-111111111111" };
      return { items: [], total: 0 };
    }, storage);
    page.data.amount = "10.00";
    page.data.accountId = "11111111-1111-4111-8111-111111111111";
    await page.submit();
    assert.equal(page.data.recovering, true);
    assert.ok(storage.get(page.storageKey).idempotencyKey);
    assert.equal(page.data.amount, "10.00");
    await page.submit();
    assert.equal(posts, 1);
    assert.equal(storage.has(page.storageKey), false);
  }
});
