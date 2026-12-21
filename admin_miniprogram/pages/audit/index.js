const { localizedPage } = require("../../services/locale");
const { fetchPages, updatedAt } = require("../../services/loaded-pages");

localizedPage(
  {
    data: {
      items: [],
      page: 0,
      totalPages: 1,
      loading: false,
      invalidRange: false,
      error: "",
      open: "",
      search: "",
      from: "",
      to: "",
      filters: {},
      appliedFrom: "",
      appliedTo: "",
      updatedAt: "",
    },
    onShow() {
      const token = wx.getStorageSync("admin_access_token");
      if (!token || (this._token && this._token !== token)) {
        this._version = (this._version || 0) + 1;
        this.setData({
          items: [],
          page: 0,
          totalPages: 1,
          open: "",
          loading: false,
          updatedAt: "",
        });
      }
      this._token = token;
      if (token) return this.load(true);
    },
    onUnload() {
      this._version = (this._version || 0) + 1;
    },
    inputSearch(event) {
      this.setData({ search: event.detail.value });
    },
    selectFrom(event) {
      this.setData({ from: event.detail.value, invalidRange: false });
    },
    selectTo(event) {
      this.setData({ to: event.detail.value, invalidRange: false });
    },
    apply() {
      const { search, from, to } = this.data;
      if (from && to && from > to) {
        this.setData({ invalidRange: true, error: "" });
        return;
      }
      const end = to ? new Date(to + "T00:00:00Z") : null;
      if (end) end.setUTCDate(end.getUTCDate() + 1);
      this.setData({
        appliedFrom: from,
        appliedTo: to,
        filters: {
          q: search.trim(),
          from,
          to: end?.toISOString().slice(0, 10),
        },
      });
      return this.reset();
    },
    clear() {
      this.setData({
        search: "",
        from: "",
        to: "",
        filters: {},
        appliedFrom: "",
        appliedTo: "",
      });
      return this.reset();
    },
    reset() {
      this.setData({ invalidRange: false });
      this._version = (this._version || 0) + 1;
      this.setData({
        items: [],
        page: 0,
        totalPages: 1,
        loading: false,
        open: "",
        updatedAt: "",
      });
      return this.load();
    },
    async load(refresh = false) {
      if (this.data.invalidRange) return;
      refresh = refresh === true;
      if (
        !refresh &&
        (this.data.loading || this.data.page >= this.data.totalPages)
      )
        return;
      const version = (this._version = (this._version || 0) + 1);
      const current = () => version === this._version;
      const first = refresh ? 1 : this.data.page + 1;
      const last = refresh ? Math.max(1, this.data.page) : first;
      this.setData({ loading: true, error: "" });
      const filter = Object.entries(this.data.filters)
        .filter(([, value]) => value)
        .map(([key, value]) => "&" + key + "=" + encodeURIComponent(value))
        .join("");
      try {
        const result = await fetchPages(
          (page) =>
            "/api/admin/commission-audit/details?sort=activity&page=" +
            page +
            "&pageSize=20" +
            filter,
          first,
          last,
          current,
          refresh ? [] : this.data.items,
        );
        if (!result || !current()) return;
        this._token = wx.getStorageSync("admin_access_token");
        this.setData({
          ...result,
          open: result.items.some((item) => item.id === this.data.open)
            ? this.data.open
            : "",
          updatedAt: updatedAt(),
        });
      } catch (error) {
        if (current()) {
          const denied = [401, 403].includes(error.statusCode);
          this.setData({
            error: error?.message || "请求未能完成，请稍后重试。",
            ...(denied ? { items: [], page: 0, open: "", updatedAt: "" } : {}),
          });
        }
      } finally {
        if (current()) this.setData({ loading: false });
      }
    },
    retry() {
      if (!this.data.error || this.data.invalidRange) return;
      return this.load(true);
    },
    onReachBottom() {
      return this.load();
    },
    onPullDownRefresh() {
      return this.load(true).finally(() => wx.stopPullDownRefresh());
    },
    toggle(event) {
      const id = event.currentTarget.dataset.id;
      this.setData({ open: this.data.open === id ? "" : id });
    },
  },
  "审计",
);
