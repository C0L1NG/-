// Generated from design/mini-program-locale.js.
const english = require("./locale-copy");
const preference = "folio_language";
const statuses = {
  pending: "待审核",
  processing: "处理中",
  paid: "已付款",
  rejected: "已驳回",
  PENDING: "待结算",
  PROCESSING: "处理中",
  SETTLED: "已结算",
  REVERSED: "已冲正",
};
const feedbackKeys = ["error", "activityError", "childError"];

function language() {
  return wx.getStorageSync(preference) === "en" ? "en" : "zh";
}

function translate(text, locale = language()) {
  return locale === "en" ? english[text] || text : text;
}

function feedback(text, locale = language()) {
  if (!text) return "";
  if (english[text]) return translate(text, locale);
  return translate("请求未能完成，请稍后重试。", locale);
}

function localizedPage(definition, title) {
  const agentTabs = ["首页", "进展", "明细", "我的"];
  const ownerTabs = ["大盘", "团队", "审计"];
  const agentPages = [
    "pages/home/index",
    "pages/progress/index",
    "pages/ledger/index",
    "pages/profile/index",
  ];
  const ownerPages = [
    "pages/dashboard/index",
    "pages/team/index",
    "pages/audit/index",
  ];
  const tabs = require("./locale-tabs");
  const { onLoad, onShow, onLanguageChange } = definition;
  function sync(page) {
    const locale = language();
    const copy = Object.fromEntries(
      Object.keys(english).map((text) => [text, translate(text, locale)]),
    );
    copy.languageButton = locale === "en" ? "中文" : "English";
    const status = Object.fromEntries(
      Object.entries(statuses).map(([key, text]) => [key, copy[text]]),
    );
    const translated = Object.fromEntries(
      Object.entries(page._feedback || {}).map(([key, text]) => [
        key,
        feedback(text, locale),
      ]),
    );
    page._localizedSetData({ copy, status, language: locale, ...translated });
    wx.setNavigationBarTitle({ title: copy[title] });
    const paths = tabs === "agent" ? agentPages : ownerPages;
    if (paths.includes(page.route)) {
      (tabs === "agent" ? agentTabs : ownerTabs).forEach((text, index) =>
        wx.setTabBarItem({ index, text: copy[text] }),
      );
    }
  }
  Page({
    ...definition,
    onLoad(...args) {
      this._feedback = {};
      this._localizedSetData = this.setData.bind(this);
      this.setData = (patch, callback) => {
        const translated = { ...patch };
        for (const key of feedbackKeys) {
          if (Object.prototype.hasOwnProperty.call(patch, key)) {
            this._feedback[key] = patch[key];
            translated[key] = feedback(patch[key], language());
          }
        }
        this._localizedSetData(translated, callback);
      };
      sync(this);
      return onLoad?.apply(this, args);
    },
    onShow(...args) {
      if (language() !== this.data.language) {
        sync(this);
        if (onLanguageChange) return onLanguageChange.call(this);
      }
      return onShow?.apply(this, args);
    },
    toggleLanguage() {
      wx.setStorageSync(preference, language() === "en" ? "zh" : "en");
      sync(this);
      onLanguageChange?.call(this);
    },
  });
}
module.exports = { localizedPage, translate, feedback };
