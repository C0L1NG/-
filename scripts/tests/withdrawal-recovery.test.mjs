import assert from "node:assert/strict";
import test from "node:test";
import { matchesWithdrawal } from "../../design/withdrawal-recovery.cjs";
import {
  lookupWithdrawalIntent,
  readWithdrawalIntent,
} from "../../web/lib/withdrawal-intent.ts";

const draft = {
  amount: "0010.0",
  accountId: "22222222-2222-4222-8222-222222222222",
  idempotencyKey: "intent-0001",
};

test("a legacy tab draft preserves its original request ID when moved to durable storage", () => {
  const key = "withdrawal-intent:agent:qa-owner";
  const session = new Map([[key, JSON.stringify(draft)]]);
  const local = new Map();
  const storage = (values) => ({
    getItem: (name) => values.get(name) ?? null,
    setItem: (name, value) => values.set(name, value),
    removeItem: (name) => values.delete(name),
  });
  globalThis.window = {
    sessionStorage: storage(session),
    localStorage: storage(local),
  };
  try {
    assert.deepEqual(readWithdrawalIntent(key), draft);
    assert.equal(session.has(key), false);
    assert.deepEqual(readWithdrawalIntent(key), draft);
    assert.equal(
      readWithdrawalIntent("withdrawal-intent:agent:another-owner"),
      null,
    );
  } finally {
    delete globalThis.window;
  }
});

test("financial recovery accepts equivalent cents and refuses different payees or amounts", () => {
  assert.ok(matchesWithdrawal(draft, { ...draft, amount: "10.00" }));
  assert.ok(!matchesWithdrawal(draft, { ...draft, amount: "5.00" }));
  assert.ok(!matchesWithdrawal(draft, { ...draft, accountId: "other" }));
});

test("only the withdrawal-specific 404 allows retrying the saved request", async (t) => {
  for (const scope of ["agent", "admin"]) {
    const mock = t.mock.method(globalThis, "fetch", async (url) => {
      assert.equal(url, `/api/${scope}/withdrawal-intents/intent-0001`);
      return new Response("<html>Not found</html>", { status: 404 });
    });
    await assert.rejects(lookupWithdrawalIntent(scope, draft));
    mock.mock.mockImplementation(async () =>
      Response.json({ code: "WITHDRAWAL_INTENT_NOT_FOUND" }, { status: 404 }),
    );
    assert.equal(await lookupWithdrawalIntent(scope, draft), null);
    for (const status of ["pending", "processing", "paid", "rejected"]) {
      mock.mock.mockImplementation(async () =>
        Response.json({
          id: "W1",
          accountId: draft.accountId,
          amount: "10.00",
          status,
        }),
      );
      assert.equal((await lookupWithdrawalIntent(scope, draft)).status, status);
    }
    mock.mock.restore();
  }
});
