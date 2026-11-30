import React from "react";
import {
  Home,
  TrendingUp,
  ReceiptText,
  UserRound,
  BarChart3,
  Network,
  ShieldCheck,
} from "lucide-react";
import { useLanguage } from "./language";
export const agentTabs = [
  ["wallet", "首页", Home],
  ["progress", "进展", TrendingUp],
  ["ledger", "明细", ReceiptText],
  ["profile", "我的", UserRound],
];
export const ownerTabs = [
  ["admin", "大盘", BarChart3],
  ["team", "团队", Network],
  ["audit", "审计", ShieldCheck],
];
export function Tabs({ items, route, owner = false }) {
  const { t } = useLanguage();
  return (
    <nav
      className={"bottom-tabs " + (owner ? "owner-tabs" : "agent-tabs")}
      aria-label={t(owner ? "老板端导航" : "账户导航")}
    >
      {items.map(([id, label, Icon]) => (
        <a
          key={id}
          href={"#" + id}
          aria-current={route === id ? "page" : undefined}
        >
          <Icon size={19} />
          <span>{t(label)}</span>
        </a>
      ))}
    </nav>
  );
}
