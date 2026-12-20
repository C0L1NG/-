const { localizedPage, translate } = require("../../services/locale");
const api = require("../../services/api");
localizedPage(
  {
    data: { referral: null, overview: null, error: "", loggedOut: false },
    onShow() {
      if (getApp().globalData.loggedOut) {
        this.setData({
          loggedOut: true,
          overview: null,
          referral: null,
          pendingReferral: getApp().globalData.pendingReferral || "",
        });
        return;
      }
      const revision = (this._revision = (this._revision || 0) + 1);
      (getApp().ready || Promise.resolve())
        .then(() =>
          Promise.allSettled([
            api.request("/api/agent/referral"),
            api.request("/api/agent/overview"),
          ]),
        )
        .then(([referral, overview]) => {
          if (revision !== this._revision) return;
          if (
            [referral, overview].some(
              (result) =>
                result.status === "rejected" &&
                [401, 403].includes(result.reason?.statusCode),
            )
          ) {
            this.setData({
              referral: null,
              overview: null,
              error: "请重新登录",
            });
            return;
          }
          this.setData({
            referral: referral.status === "fulfilled" ? referral.value : null,
            overview: overview.status === "fulfilled" ? overview.value : null,
            error:
              referral.status === "rejected"
                ? "邀请链接不可用"
                : overview.status === "rejected"
                  ? "账户概览暂时无法更新"
                  : "",
          });
        })
        .catch((error) => {
          if (revision === this._revision)
            this.setData({
              error: error.message,
              pendingReferral: getApp().globalData.pendingReferral || "",
            });
        });
    },
    onHide() {
      this._revision = (this._revision || 0) + 1;
    },
    onUnload() {
      this.onHide();
    },
    retry() {
      if (getApp().globalData?.authenticated === false) return this.login();
      return this.onShow();
    },
    copy() {
      if (!this.data.overview || !this.data.referral) return;
      if (this.data.overview.currentCommissionRatePercent === 49)
        return wx.showToast({
          title: translate("二级伙伴不能继续招募代理"),
          icon: "none",
        });
      wx.setClipboardData({ data: this.data.referral.referralUrl });
    },
    poster() {
      if (!this.data.overview || !this.data.referral) return;
      if (this.data.overview.currentCommissionRatePercent === 49)
        return wx.showToast({
          title: translate("二级伙伴不能继续招募代理"),
          icon: "none",
        });
      wx.navigateTo({ url: "/pages/referral/index" });
    },
    withdraw() {
      wx.navigateTo({ url: "/pages/withdrawals/index" });
    },
    webLogin() {
      api
        .request("/api/auth/web-ticket", { method: "POST" })
        .then((result) =>
          wx.setClipboardData({
            data: result.ticket,
            success: () =>
              wx.showModal({
                title: translate("网页登录码已复制"),
                content: translate(
                  "在网站登录页选择微信网页登录并粘贴。仅能使用一次，60秒内有效。",
                ),
                showCancel: false,
              }),
          }),
        )
        .catch((e) =>
          wx.showToast({
            title: translate("请求未能完成，请稍后重试。"),
            icon: "none",
          }),
        );
    },
    logout() {
      return api
        .logout()
        .then(() => {
          wx.showToast({ title: translate("已退出"), icon: "none" });
        })
        .catch(() =>
          wx.showToast({
            title: translate("已本地退出，会话撤销未确认"),
            icon: "none",
          }),
        );
    },
    abandonReferral() {
      getApp().abandonReferral((referral) => this.login(referral));
    },
    login(referral) {
      return getApp()
        .authenticate(typeof referral === "string" ? referral : undefined)
        .then(() => {
          this.setData({ loggedOut: false, pendingReferral: false });
          this.onShow();
        })
        .catch((error) =>
          this.setData({
            error: error.message,
            pendingReferral: getApp().globalData.pendingReferral || "",
          }),
        );
    },
  },
  "我的",
);
