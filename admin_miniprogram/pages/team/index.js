const { localizedPage } = require("../../services/locale");
const { fetchPages, updatedAt } = require("../../services/loaded-pages");

const rootPage = (page) =>
  `/api/admin/team-network/snapshot?period=month&page=${page}&pageSize=20`;
const childrenState = {
  open: "",
  children: [],
  childRankVersion: null,
  childPage: 0,
  childTotalPages: 1,
  childLoading: false,
  childError: "",
};

localizedPage(
  {
    data: {
      ...childrenState,
      items: [],
      page: 0,
      totalPages: 1,
      loading: false,
      error: "",
      updatedAt: "",
    },
    onShow() {
      const token = wx.getStorageSync("admin_access_token");
      if (!token || (this._token && this._token !== token)) this.reset();
      this._token = token;
      if (token) return this.refresh();
    },
    onUnload() {
      this._rootVersion = (this._rootVersion || 0) + 1;
      this._childVersion = (this._childVersion || 0) + 1;
    },
    reset() {
      this.onUnload();
      this.setData({
        ...childrenState,
        rankVersion: null,
        independentGmv: null,
        independentPlatformContribution: null,
        items: [],
        page: 0,
        totalPages: 1,
        loading: false,
        updatedAt: "",
      });
    },
    async refresh() {
      await this.load(true);
      if (this.data.open) return this.children(true);
    },
    async load(refresh = false) {
      refresh = refresh === true;
      if (
        !refresh &&
        (this.data.loading || this.data.page >= this.data.totalPages)
      )
        return;
      const version = (this._rootVersion = (this._rootVersion || 0) + 1);
      const current = () => version === this._rootVersion;
      const first = refresh ? 1 : this.data.page + 1;
      this.setData({ loading: true, error: "" });
      try {
        const result = await fetchPages(
          rootPage,
          first,
          refresh ? Math.max(1, this.data.page) : first,
          current,
          refresh ? [] : this.data.items,
          refresh ? null : this.data.rankVersion,
        );
        if (!result || !current()) return;
        this._token = wx.getStorageSync("admin_access_token");
        if (
          this.data.open &&
          !result.items.some((item) => item.id === this.data.open)
        ) {
          this._childVersion = (this._childVersion || 0) + 1;
          this.setData(childrenState);
        }
        this.setData({ ...result, updatedAt: updatedAt() });
      } catch (error) {
        if (current()) {
          if ([401, 403].includes(error.statusCode)) this.reset();
          this.setData({ error: error.message });
        }
      } finally {
        if (current()) this.setData({ loading: false });
      }
    },
    onReachBottom() {
      return this.load();
    },
    onPullDownRefresh() {
      return this.refresh().finally(() => wx.stopPullDownRefresh());
    },
    toggle(e) {
      const id = e.currentTarget.dataset.id;
      this._childVersion = (this._childVersion || 0) + 1;
      if (this.data.open === id) return this.setData(childrenState);
      this.setData({ ...childrenState, open: id });
      return this.children();
    },
    retryChildren() {
      return this.children(this._retryRefresh);
    },
    async children(refresh = false) {
      refresh = refresh === true;
      const id = this.data.open;
      if (
        !id ||
        (!refresh &&
          (this.data.childLoading ||
            this.data.childPage >= this.data.childTotalPages))
      )
        return;
      const version = (this._childVersion = (this._childVersion || 0) + 1);
      const current = () =>
        version === this._childVersion && this.data.open === id;
      const first = refresh ? 1 : this.data.childPage + 1;
      this.setData({ childLoading: true, childError: "" });
      try {
        const result = await fetchPages(
          (page) => rootPage(page) + "&parentId=" + encodeURIComponent(id),
          first,
          refresh ? Math.max(1, this.data.childPage) : first,
          current,
          refresh ? [] : this.data.children,
          refresh ? null : this.data.childRankVersion,
        );
        if (!result || !current()) return;
        this._token = wx.getStorageSync("admin_access_token");
        this.setData({
          childRankVersion: result.rankVersion,
          children: result.items,
          childPage: result.page,
          childTotalPages: result.totalPages,
        });
      } catch (error) {
        if (current()) {
          if ([401, 403].includes(error.statusCode)) this.reset();
          else {
            this._retryRefresh = refresh;
            this.setData({ childError: error.message });
          }
        }
      } finally {
        if (current()) this.setData({ childLoading: false });
      }
    },
  },
  "团队",
);
