const { localizedPage, translate } = require("../../services/locale");
const { request, logout } = require("../../services/api");
localizedPage(
  {
    data: { all: null, day: null, error: "", loading: true },
    onShow() {
      if (!wx.getStorageSync("admin_access_token")) return;
      this._visible = true;
      this.load();
    },
    onHide() {
      this._visible = false;
      this._request = (this._request || 0) + 1;
    },
    onUnload() {
      this.onHide();
    },
    load() {
      const sequence = (this._request = (this._request || 0) + 1);
      this.setData({ loading: true, error: "" });
      return Promise.allSettled([
        request("/api/admin/overview"),
        request("/api/admin/overview?period=day"),
      ]).then(([all, day]) => {
        if (sequence !== this._request || this._visible === false) return;
        const patch = { loading: false };
        if (all.status === "fulfilled") patch.all = all.value;
        if (day.status === "fulfilled") patch.day = day.value;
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
