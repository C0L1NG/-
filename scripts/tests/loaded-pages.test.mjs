import test from "node:test";
import assert from "node:assert/strict";
import { loadVisiblePages } from "../../web/lib/loaded-pages.ts";

test("refresh includes new head records and updated refunds across all visible pages", async () => {
  const pages = [
    [
      { id: "new", amount: "21.00" },
      { id: "old", amount: "-49.00" },
    ],
    [{ id: "tail", amount: "70.00" }],
  ];
  const calls = [];
  const result = await loadVisiblePages(2, async (page) => {
    calls.push(page);
    return { items: pages[page - 1], totalPages: 2, total: 3 };
  });
  assert.deepEqual(calls, [1, 2]);
  assert.deepEqual(result.items, pages.flat());
});
test("shrinking results stop at current last page; a failed page never returns partial success", async () => {
  const calls = [];
  const result = await loadVisiblePages(3, async (page) => {
    calls.push(page);
    return { items: [], totalPages: 0 };
  });
  assert.deepEqual(calls, [1]);
  assert.deepEqual(result.items, []);
  await assert.rejects(
    loadVisiblePages(2, async (page) => {
      if (page === 2) throw new Error("offline");
      return { items: [{ id: "1" }], totalPages: 2 };
    }),
    /offline/,
  );
});
