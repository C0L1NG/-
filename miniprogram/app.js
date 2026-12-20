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
    this.authenticate(referralFrom(options) || savedReferral());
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
    this.globalData.loggedOut = false;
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
          this.globalData.authenticated = true;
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
