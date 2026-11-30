import React, { createContext, useContext, useEffect, useState } from "react";
import { Globe2 } from "lucide-react";

const english = {
  中文: "English",
  切换至英文: "Switch to Chinese",
  演示数据: "Demo data",
  分润工作台: "Commission studio",
  工作台: "Workspace",
  老板管理端: "Owner console",
  老板端总览: "Owner overview",
  工作台所有者: "Workspace owner",
  大盘: "Overview",
  团队: "Team",
  审计: "Audit",
  资金总览: "Overview",
  流水审计: "Audit ledger",
  团队网络: "Team network",
  代理端预览: "Agent preview",
  代理端: "Agent",
  对照旧版: "Previous version",
  平台净收益: "Net revenue",
  "固定 30%": "Fixed 30%",
  每日净收益: "Daily net revenue",
  查看每日净收益: "Explore daily net revenue",
  统计周期: "Reporting period",
  "2026 年 11 月": "November 2026",
  "最近 7 天": "Last 7 days",
  利润池分配: "Profit allocation",
  平台留存: "Platform share",
  出单代理: "Selling agent",
  直属导师: "Direct mentor",
  平台: "Platform",
  全网成交额: "Gross sales",
  代理佣金支出: "Agent payouts",
  活跃出单代理: "Active agents",
  分润流水: "Commission activity",
  全部流水: "All transactions",
  搜索订单或代理商: "Search orders or agents",
  分润类型: "Commission type",
  全部: "All",
  两级分润: "Two-tier split",
  直推独享: "Direct only",
  "订单 / 类型": "Order / type",
  利润池: "Profit pool",
  "没有匹配的订单。": "No matching orders.",
  查看更多: "Load more",
  返回总览: "Back to overview",
  首页: "Home",
  进展: "Progress",
  明细: "Activity",
  我的: "Profile",
  钱包: "Wallet",
  账户: "Account",
  认证合伙人: "Verified partner",
  可提现佣金: "Available commission",
  显示余额: "Show balance",
  隐藏余额: "Hide balance",
  申请提现: "Withdraw",
  快捷分享: "Share",
  佣金账户: "Commission account",
  主账户: "Main account",
  人民币: "CNY",
  最近入账: "Recent earnings",
  查看全部: "View all",
  团队出单奖励: "Team reward",
  自己出单: "Own sale",
  单笔入账: "Earning details",
  订单号: "Order number",
  分润来源: "Earning source",
  结算时间: "Settled at",
  累计入账: "Lifetime earnings",
  已提现: "Withdrawn",
  冻结与待处理: "On hold",
  可提现: "Available",
  你的演示邀请码: "Your demo invitation code",
  钱包预览链接: "Wallet preview link",
  已复制: "Copied",
  复制邀请码与链接: "Copy code and link",
  "复制失败，请手动复制。": "Select and copy the link manually.",
  "演示申请已记录，本次预览中该金额已转入待处理。":
    "Demo withdrawal recorded. The amount is now on hold in this preview.",
  完成: "Done",
  "提现金额（元）": "Withdrawal amount (CNY)",
  "请输入可提现范围内的金额，最多两位小数。":
    "Enter an available amount with up to two decimal places.",
  确认模拟提现: "Confirm demo withdrawal",
  "仅在本次预览模拟。": "Simulated in this preview only.",
  关闭: "Close",
  账户导航: "Account navigation",
  老板端导航: "Owner navigation",
  语言: "Language",
  佣金明细: "Commission activity",
  按来源筛选: "Filter by source",
  直属团队: "Direct team",
  本月累计分成: "Earnings this month",
  团队贡献: "Team contributions",
  贡献佣金: "Commission earned",
  出单笔数: "Orders",
  专属推广: "Referrals",
  邀请码: "Invitation code",
  账户详情: "Account details",
  账户与设置: "Account and settings",
  暂无记录: "No activity yet",
  团队业绩: "Team performance",
  本人收益: "Own earnings",
  团队奖励: "Team rewards",
  团队成员: "Team members",
  前往明细: "View activity",
  队员: "Member",
  本人出单: "Own sales",
  订单: "Orders",
  本月: "This month",
  陈屿: "Chen Yu",
  林澈: "Lin Che",
  许棠: "Xu Tang",
  江屿: "Jiang Yu",
  周牧: "Zhou Mu",
  苏晴: "Su Qing",
  徐川: "Xu Chuan",
  合伙: "Folio",
  陈: "CY",
  林: "LC",
};
const Language = createContext(null);
export function LanguageProvider({ children }) {
  const [lang, setLang] = useState(() => {
    try {
      return localStorage.getItem("folio.language") === "en" ? "en" : "zh";
    } catch {
      return "zh";
    }
  });
  useEffect(() => {
    document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
    document.title = lang === "zh" ? "分润工作台" : "Commission studio";
    try {
      localStorage.setItem("folio.language", lang);
    } catch {}
  }, [lang]);
  const t = (key) => (lang === "zh" ? key : (english[key] ?? key));
  return (
    <Language.Provider
      value={{
        lang,
        t,
        toggle: () => setLang((prev) => (prev === "zh" ? "en" : "zh")),
      }}
    >
      {children}
    </Language.Provider>
  );
}
export const useLanguage = () => useContext(Language);
export function LanguageButton() {
  const { t, toggle } = useLanguage();
  return (
    <button
      type="button"
      className="language-button"
      onClick={toggle}
      aria-label={t("切换至英文")}
      title={t("切换至英文")}
    >
      <Globe2 size={15} />
      {t("中文")}
    </button>
  );
}
