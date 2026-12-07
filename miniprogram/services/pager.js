const { request } = require("./api");
function displayItem(item) {
  return {
    ...item,
    displayAmount: String(item.commissionAmount ?? "").replace(/^-/, ""),
  };
}
// Versioned requests prevent an old month/filter response overwriting a new selection.
function pageLoader(page, path) {
  const version = page._version || 0;
  if (page.data.loading || page.data.page >= page.data.totalPages)
    return Promise.resolve();
  const next = page.data.page + 1;
  page.setData({ loading: true, error: "" });
  return request(path(next))
    .then((result) => {
      if ((page._version || 0) !== version) return;
      const seen = new Set(page.data.items.map((item) => item.id));
      page.setData({
        items: [
          ...page.data.items,
          ...result.items.filter((item) => !seen.has(item.id)).map(displayItem),
        ],
        page: result.page,
        totalPages: result.totalPages,
        total: result.total,
      });
    })
    .catch((error) => {
      if ((page._version || 0) === version)
        page.setData({ error: error.message || "加载失败" });
    })
    .finally(() => {
      if ((page._version || 0) === version) page.setData({ loading: false });
    });
}
function reset(page) {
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

async function refreshLoaded(page, path) {
  const version = (page._version = (page._version || 0) + 1);
  const loaded = Math.max(1, page.data.page);
  page.setData({ loading: true, error: "" });
  try {
    const items = new Map();
    let result;
    for (let index = 1; index <= loaded; index++) {
      result = await request(path(index));
      if (version !== page._version) return;
      for (const item of result.items) items.set(item.id, displayItem(item));
      if (index >= result.totalPages) break;
    }
    page.setData({
      items: [...items.values()],
      page: result.page,
      totalPages: result.totalPages,
      total: result.total,
    });
  } catch (error) {
    if (version === page._version)
      page.setData({ error: error.message || "加载失败" });
  } finally {
    if (version === page._version) page.setData({ loading: false });
  }
}

module.exports = { pageLoader, reset, refreshLoaded };
