const { localizedPage, translate } = require("../../services/locale");
const { request, logout } = require("../../services/api");
localizedPage(
  {
    data: {
      all: null,
      day: null,
      dayDate: "",
      allAt: "",
      dayAt: "",
      error: "",
      loading: true,
    },
    clearMetrics() {
      this._request = (this._request || 0) + 1;
      this.setData({
        all: null,
        day: null,
        dayDate: "",
        allAt: "",
        dayAt: "",
        loading: false,
        error: "",
      });
    },
    onShow() {
      const token = wx.getStorageSync("admin_access_token");
      if (!token || token !== this._token) this.clearMetrics();
      this._token = token;
      if (!token) return;
      this._visible = true;
      clearTimeout(this._midnight);
      this._midnight = setTimeout(
        () => this.onShow(),
        86400000 - (Date.now() % 86400000) + 100,
      );
      return this.load();
    },
    onHide() {
      clearTimeout(this._midnight);
      this._visible = false;
      this._request = (this._request || 0) + 1;
    },
    onUnload() {
      this.onHide();
    },
    load() {
      const sequence = (this._request = (this._request || 0) + 1);
      const today = new Date().toISOString().slice(0, 10);
      if (this.data.dayDate !== today)
        this.setData({ day: null, dayDate: "", dayAt: "" });
      this.setData({ loading: true, error: "" });
      return Promise.allSettled([
        request("/api/admin/overview"),
        request("/api/admin/overview?period=day"),
      ]).then(([all, day]) => {
        if (sequence !== this._request || this._visible === false) return;
        const currentToken = wx.getStorageSync("admin_access_token");
        if (
          !currentToken ||
          (this._token && currentToken !== this._token) ||
          [all, day].some(
            (row) =>
              row.status === "rejected" &&
              [401, 403].includes(row.reason?.statusCode),
          )
        ) {
          this.clearMetrics();
          if (currentToken && currentToken !== this._token) {
            this._token = currentToken;
            return this.load();
          }
          return;
        }
        const stamp = new Date().toISOString();
        if (today !== stamp.slice(0, 10)) return this.load();
        const time = stamp.slice(0, 16).replace("T", " ") + " UTC";
        const patch = { loading: false };
        if (all.status === "fulfilled")
          Object.assign(patch, { all: all.value, allAt: time });
        if (day.status === "fulfilled")
          Object.assign(patch, { day: day.value, dayDate: today, dayAt: time });
        patch.error =
          all.status === "rejected" || day.status === "rejected"
            ? "部分概览暂时无法更新，已保留上次数据"
            : "";
        this.setData(patch);
      });
    },
    web(event) {
      const destination =
        event.currentTarget.dataset.destination === "treasury"
          ? "treasury"
          : "dashboard";
      const { WEB_BASE_URL } = require("../../config");
      if (!WEB_BASE_URL)
        return wx.showToast({
          title: translate("请先配置管理网站域名"),
          icon: "none",
        });
      request("/api/auth/admin/web-ticket", { method: "POST" })
        .then((result) => {
          const url =
            WEB_BASE_URL +
            "/login/#ticket=" +
            encodeURIComponent(result.ticket) +
            "&destination=" +
            destination +
            "&lang=" +
            (this.data.language === "en" ? "en" : "zh");
          wx.navigateTo({
            url: "/pages/web/index?url=" + encodeURIComponent(url),
          });
        })
        .catch((error) => this.setData({ error: error.message }));
    },
    logout() {
      return logout().catch(() =>
        wx.showToast({
          title: translate("已本地退出，服务器未确认"),
          icon: "none",
        }),
      );
    },
  },
  "大盘",
);
