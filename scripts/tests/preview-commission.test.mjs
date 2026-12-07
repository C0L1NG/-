import assert from "node:assert/strict";
import test from "node:test";
import {
  activity,
  agent,
  dailyPlatformNet,
  makeOrder,
  myShare,
  teamMembers,
  teamPlatformContribution,
  orders,
  postedOrders,
} from "../../design-preview/src/demo.js";

test("a refunded order credits and reverses the platform in its own event windows", () => {
  const order = orders.find((item) => item.id === "FL-1128-002");
  assert.deepEqual(dailyPlatformNet([order], 28, 2), [43380, -43380]);
  assert.deepEqual(dailyPlatformNet([order], 28, 1), [43380]);
  assert.deepEqual(dailyPlatformNet([order], 29, 1), [-43380]);
});

test("demo uses residual cents and a consistent two-level network", () => {
  const split = (cents, mentor) => {
    const { platform, direct, reward } = makeOrder(
      1,
      1,
      cents,
      "seller",
      mentor,
    );
    return [platform, direct, reward];
  };
  assert.deepEqual(split(12, "root"), [4, 6, 2]);
  assert.deepEqual(split(10000, "root"), [3000, 4900, 2100]);
  assert.deepEqual(split(10000, null), [3000, 7000, 0]);
  const parents = new Map();
  for (const order of orders) {
    if (parents.has(order.seller))
      assert.equal(order.mentor, parents.get(order.seller));
    parents.set(order.seller, order.mentor);
    assert.equal(order.profit, order.platform + order.direct + order.reward);
  }
  for (const parent of parents.values()) {
    if (parent && parents.has(parent)) assert.equal(parents.get(parent), null);
  }
  assert.equal(orders.length - postedOrders.length, 1);
});

test("agent history retains refund events and team totals include root sales", () => {
  const events = activity.filter((event) => event.id === "FL-1128-002");
  assert.deepEqual(events.map(myShare), [-101220, 101220]);
  assert.equal(new Set(events.map((event) => event.eventId)).size, 2);
  assert.deepEqual(teamMembers(null), ["林澈", "江屿", "徐川"]);
  assert.equal(teamPlatformContribution(agent, postedOrders), 2352030);
});
