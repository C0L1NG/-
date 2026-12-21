const { request } = require("./api");

async function fetchPages(
  url,
  first,
  last,
  current,
  existing = [],
  version = null,
) {
  for (let pass = 0; pass < 2; pass++) {
    const items = new Map(
      (pass ? [] : existing).map((item) => [item.id, item]),
    );
    let rank = pass ? null : version,
      result,
      drift = false;
    for (let page = pass ? 1 : first; page <= last; page++) {
      result = await request(url(page));
      if (!current()) return null;
      if (rank && rank !== result.rankVersion) {
        drift = true;
        break;
      }
      rank = result.rankVersion ?? null;
      for (const item of result.items) {
        if (items.has(item.id)) drift = true;
        items.set(item.id, item);
      }
      if (page >= result.totalPages) {
        if (Number.isInteger(result.total) && items.size !== result.total)
          drift = true;
        break;
      }
      if (drift) break;
    }
    if (!drift)
      return {
        independentGmv: result.independentGmv ?? null,
        independentPlatformContribution:
          result.independentPlatformContribution ?? null,
        rankVersion: rank,
        items: [...items.values()],
        page: result.page,
        totalPages: result.totalPages,
        total: result.total ?? items.size,
      };
  }
  throw new Error("数据发生变化，请下拉刷新。");
}
function updatedAt() {
  return new Date().toISOString().slice(0, 16).replace("T", " ") + " UTC";
}

module.exports = { fetchPages, updatedAt };
