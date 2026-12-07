const { localizedPage } = require("../../services/locale");
const { syncPrivacy } = require("../../services/privacy");
const { pageLoader, reset, refreshLoaded } = require("../../services/pager");
localizedPage(
  {
    data: {
      hidden: true,
      items: [],
      month: "",
      role: "",
      page: 0,
      totalPages: 1,
      total: 0,
      loading: false,
      error: "",
    },
    onShow() {
      syncPrivacy(this);
      if (this._shown && this.data.page > 0) return this.refresh();
      this._shown = true;
    },
    onLoad() {
      const now = new Date();
      this.setData({
        month: `${now.getUTCFullYear()}-${String(now.getUTCMonth() + 1).padStart(2, "0")}`,
      });
      this.reload();
    },
    onUnload() {
      this._version = (this._version || 0) + 1;
    },
    onMonth(e) {
      this.setData({ month: e.detail.value });
      this.reload();
    },
    onFilter(e) {
      this.setData({ role: e.currentTarget.dataset.role });
      this.reload();
    },
    reload() {
      reset(this);
      return (getApp().ready || Promise.resolve())
        .then(() => this.loadMore())
        .catch((e) => this.setData({ error: e.message }));
    },
    loadMore() {
      return pageLoader(this, this.path());
    },
    path() {
      const { month, role } = this.data;
      const [y, m] = month.split("-").map(Number);
      const end = new Date(Date.UTC(y, m, 1)).toISOString().slice(0, 10);
      return (page) =>
        `/api/agent/activity?page=${page}&pageSize=50&from=${month}-01&to=${end}${role ? "&roleType=" + role : ""}`;
    },
    refresh() {
      const { month, role } = this.data;
      const path = this.path();
      return (getApp().ready || Promise.resolve())
        .then(() => {
          if (this.data.month === month && this.data.role === role)
            return refreshLoaded(this, path);
        })
        .catch((error) => this.setData({ error: error.message }));
    },
    retry() {
      return this.refresh();
    },
    onReachBottom() {
      this.loadMore();
    },
    onPullDownRefresh() {
      this.refresh().finally(() => wx.stopPullDownRefresh());
    },
  },
  "分润明细",
);
