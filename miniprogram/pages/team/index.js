const { localizedPage } = require("../../services/locale");
const { syncPrivacy } = require("../../services/privacy");
const { pageLoader, refreshLoaded } = require("../../services/pager");
const teamPath = (page) => `/api/agent/team?page=${page}&pageSize=50`;
localizedPage(
  {
    data: {
      hidden: true,
      items: [],
      page: 0,
      totalPages: 1,
      total: 0,
      loading: false,
      error: "",
    },
    onShow() {
      syncPrivacy(this);
      return this.reload();
    },
    reload() {
      return (getApp().ready || Promise.resolve())
        .then(() => refreshLoaded(this, teamPath))
        .catch((e) => this.setData({ error: e.message }));
    },
    loadMore() {
      return pageLoader(this, teamPath);
    },
    onUnload() {
      this._version = (this._version || 0) + 1;
    },
    onReachBottom() {
      this.loadMore();
    },
    onPullDownRefresh() {
      this.reload().finally(() => wx.stopPullDownRefresh());
    },
  },
  "团队",
);
