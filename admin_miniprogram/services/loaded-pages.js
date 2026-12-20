const { request } = require("./api");

async function fetchPages(url, first, last, current, existing = []) {
  const items = new Map(existing.map((item) => [item.id, item]));
  let result;
  for (let page = first; page <= last; page++) {
    result = await request(url(page));
    if (!current()) return null;
    for (const item of result.items) items.set(item.id, item);
    if (page >= result.totalPages) break;
  }
  return {
    independentGmv: result.independentGmv ?? null,
    independentPlatformContribution:
      result.independentPlatformContribution ?? null,
    items: [...items.values()],
    page: result.page,
    totalPages: result.totalPages,
  };
}

function updatedAt() {
  return new Date().toISOString().slice(0, 16).replace("T", " ") + " UTC";
}

module.exports = { fetchPages, updatedAt };
