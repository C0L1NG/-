const { localizedPage } = require("../../services/locale");
const { syncPrivacy, togglePrivacy } = require("../../services/privacy");
const { request } = require("../../services/api");
const {
  withdrawalBlockMessages,
} = require("../../services/withdrawal-recovery");
localizedPage(
  {
    data: {
      accountOpen: false,
      loading: true,
      error: "",
      activityError: "",
      overview: null,
      wallet: null,
      items: [],
      hidden: true,
      updatedAt: "",
    },
    onShow() {
      if (getApp().globalData?.loggedOut) {
        this.setData({
          overview: null,
          wallet: null,
          items: [],
          loading: false,
          updatedAt: "",
          error: "请重新登录",
        });
        return;
      }
      syncPrivacy(this);
      this._visible = true;
      (getApp().ready || Promise.resolve())
        .then(() => this.load())
        .catch((e) => this.showLoginError(e));
    },
    onHide() {
      this._visible = false;
      this._request = (this._request || 0) + 1;
    },
    onUnload() {
      this.onHide();
    },
    load() {
      if (this._visible === false) return Promise.resolve();
      const sequence = (this._request = (this._request || 0) + 1);
      this.setData({ loading: true, error: "" });
      return Promise.allSettled([
        request("/api/agent/overview"),
        request("/api/agent/activity?page=1&pageSize=2"),
        request("/api/agent/withdrawal-eligibility"),
      ]).then(([account, activity, wallet]) => {
        if (sequence !== this._request || this._visible === false) return;
        const patch = { loading: false, activityError: "" },
          errors = [];
        this.authFailure = [account, activity, wallet].some(
          (result) =>
            result.status === "rejected" &&
            [401, 403].includes(result.reason.statusCode),
        );
        if (account.status === "fulfilled") {
          patch.overview = account.value;
          patch.updatedAt = new Date().toISOString().slice(11, 19) + " UTC";
        } else errors.push("账户概览暂时无法更新");
        if (activity.status === "fulfilled")
          patch.items = activity.value.items.map((item) => ({
            ...item,
            displayAmount: String(item.commissionAmount).replace(/^-/, ""),
          }));
        else {
          patch.activityError = "流水暂时无法更新";
          errors.push(patch.activityError);
        }
        patch.wallet =
          wallet.status === "fulfilled"
            ? {
                ...wallet.value,
                blockMessage:
                  withdrawalBlockMessages?.[wallet.value.blockReason],
                todayNetDisplay: wallet.value.todayNetEarnings?.replace(
                  /^(-?)/,
                  (_, sign) => (sign ? "−¥" : "¥"),
                ),
              }
            : null;
        if (this.authFailure)
          Object.assign(patch, {
            overview: null,
            wallet: null,
            items: [],
            updatedAt: "",
          });
        patch.error = errors.join("；");
        this.setData(patch);
      });
    },
    onPullDownRefresh() {
      return this.retry().finally(() => wx.stopPullDownRefresh());
    },
    showLoginError(error) {
      if (this._visible === false) return;
      this.setData({
        loading: false,
        error: error.message || "登录或绑定失败，请重试",
        pendingReferral: Boolean(getApp().globalData.pendingReferral),
      });
    },
    abandonReferral() {
      getApp().abandonReferral((referral) => this.retry(referral));
    },
    retry(referral) {
      return this.authFailure || getApp().globalData?.authenticated === false
        ? getApp()
            .authenticate(typeof referral === "string" ? referral : undefined)
            .then(() => {
              this.setData({ pendingReferral: false });
              return this.load();
            })
            .catch((error) => this.showLoginError(error))
        : this.load();
    },
    toggleAccount() {
      this.setData({ accountOpen: !this.data.accountOpen });
    },
    toggleBalance() {
      togglePrivacy(this);
    },
    openSettlement() {
      wx.navigateTo({ url: "/pages/withdrawals/index" });
    },
    openPoster() {
      wx.switchTab({ url: "/pages/profile/index" });
    },
    toggleEntry(event) {
      const id = event.currentTarget.dataset.id;
      this.setData({ entryId: this.data.entryId === id ? "" : id });
    },
    openLedger() {
      wx.switchTab({ url: "/pages/ledger/index" });
    },
  },
  "合伙人账户",
);
