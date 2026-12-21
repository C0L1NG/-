const { request } = require("./api");
function displayItem(item) {
  return {
    ...item,
    displayAmount: String(item.commissionAmount ?? "").replace(/^-/, ""),
  };
}
// Build a coherent window before publishing it. Older APIs only supply page numbers.
async function readPages(page, path, first, last, version) {
  for (let pass = 0; pass < 2; pass++) {
    const append = !pass && first > 1;
    const items = new Map(
      (append ? page.data.items : []).map((item) => [item.id, item]),
    );
    let cursor = append ? page._cursor : null,
      result,
      drift = false;
    for (let n = append ? first : 1; n <= last; n++) {
      result = await request(path(n, cursor));
      if (version !== page._version) return;
      cursor = result.nextCursor;
      for (const item of result.items) {
        if (items.has(item.id)) drift = true;
        items.set(item.id, displayItem(item));
      }
      if (n >= result.totalPages) {
        if (Number.isInteger(result.total) && items.size !== result.total)
          drift = true;
        break;
      }
      if (drift) break;
    }
    if (!drift) {
      page._cursor = cursor;
      page.setData({
        items: [...items.values()],
        page: result.page,
        totalPages: result.totalPages,
        total: result.total,
      });
      return;
    }
  }
  throw new Error("数据发生变化，请下拉刷新。");
}

async function load(page, path, refresh) {
  if (!refresh && (page.data.loading || page.data.page >= page.data.totalPages))
    return;
  const version = (page._version = (page._version || 0) + 1);
  const next = page.data.page + 1;
  page.setData({ loading: true, error: "" });
  try {
    await readPages(
      page,
      path,
      refresh ? 1 : next,
      refresh ? Math.max(1, page.data.page) : next,
      version,
    );
  } catch (error) {
    if (version === page._version)
      page.setData({ error: error.message || "加载失败" });
  } finally {
    if (version === page._version) page.setData({ loading: false });
  }
}
function pageLoader(page, path) {
  return load(page, path, false);
}
function refreshLoaded(page, path) {
  return load(page, path, true);
}
function reset(page) {
  page._cursor = null;
  page._version = (page._version || 0) + 1;
  page.setData({
    items: [],
    page: 0,
    totalPages: 1,
    total: 0,
    loading: false,
    error: "",
  });
}
module.exports = { pageLoader, reset, refreshLoaded };
