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
      const session = getApp().globalData || {};
      if (session.loggedOut) {
        reset(this);
        this.setData({ error: "请重新登录" });
        return;
      }
      const shown = this._shown;
      this._shown = true;
      if (
        this._session !== session.sessionVersion ||
        (shown && !this.data.page && !this.data.loading && !this._starting)
      )
        return this.reload();
      if (shown && this.data.page && !this.data.loading) return this.refresh();
    },
    onLoad() {
      const now = new Date();
      this.setData({
        month: `${now.getUTCFullYear()}-${String(now.getUTCMonth() + 1).padStart(2, "0")}`,
      });
      return this.reload();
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
    async reload() {
      reset(this);
      this._starting = false;
      const app = getApp();
      this._session = app.globalData?.sessionVersion;
      if (app.globalData?.loggedOut) {
        this.setData({ error: "请重新登录" });
        return;
      }
      const version = this._version;
      this._starting = true;
      try {
        await app.ready;
        if (version !== this._version) return;
        this._session = app.globalData?.sessionVersion;
        this._starting = false;
        await this.loadMore();
      } catch (e) {
        if (version === this._version) this.setData({ error: e.message });
      } finally {
        if (version === this._version) this._starting = false;
      }
    },
    loadMore() {
      if (getApp().globalData?.loggedOut) return;
      return pageLoader(this, this.path());
    },
    path() {
      const { month, role } = this.data;
      const [y, m] = month.split("-").map(Number);
      const end = new Date(Date.UTC(y, m, 1)).toISOString().slice(0, 10);
      return (page, cursor) =>
        `/api/agent/activity/cursor?page=${page}&pageSize=50&cursor=${encodeURIComponent(cursor || "start")}&from=${month}-01&to=${end}${role ? "&roleType=" + role : ""}`;
    },
    refresh() {
      if (getApp().globalData?.loggedOut) return this.reload();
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
