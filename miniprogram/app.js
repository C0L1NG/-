const { translate, feedback } = require("./services/locale");
const api = require("./services/api");
const referralStorage = "folio_pending_referral";

function rememberReferral(referral) {
  try {
    if (referral) wx.setStorageSync(referralStorage, referral);
    else wx.removeStorageSync(referralStorage);
  } catch (_) {
    // Keep the in-memory invitation if persistence is unavailable.
  }
}

function savedReferral() {
  try {
    const value = wx.getStorageSync(referralStorage);
    return typeof value === "string" ? value : "";
  } catch (_) {
    return "";
  }
}
function referralFrom(options = {}) {
  const query = options.query || {};
  let scene = "";
  try {
    scene = decodeURIComponent(query.scene || "");
  } catch (_) {
    return "";
  }
  return scene.startsWith("r=") ? scene.slice(2) : query.ref || "";
}
App({
  globalData: { pendingReferral: "", authenticated: false },
  onLaunch(options) {
    if (options?.path === "pages/checkout/index" && options.query?.ticket) {
      this.globalData.loggedOut = true;
      return;
    }
    const referral = referralFrom(options) || savedReferral();
    let manual = true;
    try {
      manual = wx.getStorageSync("folio_manual_logout") === true;
    } catch {
      /* Require manual login when storage is inaccessible. */
    }
    if (manual) {
      this.globalData.loggedOut = true;
      this.globalData.pendingReferral = referral;
      rememberReferral(referral);
      return;
    }
    this.authenticate(referral);
  },
  onShow(options) {
    const referral = referralFrom(options);
    if (this.globalData.loggedOut) {
      if (referral) {
        this.globalData.pendingReferral = referral;
        rememberReferral(referral);
      }
      return;
    }
    if (
      referral &&
      referral !== this.globalData.pendingReferral &&
      referral !== this.lastBoundReferral
    )
      this.authenticate(referral);
  },
  authenticate(referral = this.globalData.pendingReferral) {
    const wasLoggedOut = this.globalData.loggedOut;
    this.globalData.pendingReferral = referral;
    rememberReferral(referral);
    // Login and initial referral binding commit in one server transaction.
    // A warm scan queues behind any current login instead of losing its referral.
    const authEpoch = api.beginLogin ? api.beginLogin() : 0;
    const valid = () => !api.isCurrent || api.isCurrent(authEpoch);
    const previous = this.ready || Promise.resolve();
    this.ready = previous
      .catch(() => {})
      .then(() => {
        if (!valid()) throw new Error("会话已退出，请重新登录");
        return api.login(referral);
      })
      .then((result) => {
        if (!valid()) throw new Error("会话已退出，请重新登录");
        if (referral) this.lastBoundReferral = referral;
        if (this.ready === attempt) {
          this.globalData.loggedOut = false;
          this.globalData.authenticated = true;
          this.globalData.sessionVersion =
            (this.globalData.sessionVersion || 0) + 1;
          if (wasLoggedOut) wx.removeStorageSync("folio_manual_logout");
          this.clearReferral();
        }

        return result;
      });
    const attempt = this.ready;
    attempt.catch((error) => {
      if (!valid() || this.ready !== attempt) return;
      this.globalData.authenticated = false;
      wx.showToast({
        title: error.message
          ? feedback(error.message)
          : translate("登录或绑定失败，请重试"),
        icon: "none",
      });
    });
    return this.ready;
  },
  clearReferral() {
    this.globalData.pendingReferral = "";
    rememberReferral("");
  },
  abandonReferral(onLogin) {
    const referral = this.globalData.pendingReferral;
    if (!referral || this.globalData.authenticated) return;
    wx.showModal({
      title: translate("放弃此邀请？"),
      content: translate("继续登录后，本次邀请将不再自动绑定。"),
      confirmText: translate("继续登录"),
      cancelText: translate("返回"),
      success: ({ confirm }) => {
        if (confirm && referral === this.globalData.pendingReferral)
          onLogin("");
      },
    });
  },
});
