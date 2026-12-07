"use client";

import Link from "next/link";
import {
  ArrowDownLeft,
  ArrowUpRight,
  ChevronDown,
  ChevronRight,
  ChevronsUpDown,
  Layers3,
  Search,
  Smartphone,
  X,
} from "lucide-react";
import { useState } from "react";
import { Money } from "@/components/money";
import { demoAuditItems } from "@/lib/admin-demo-data";
import type { AuditItem } from "@/lib/admin-types";
import { displayAmount, moneyCents, sumMoney } from "@/lib/money";
import { PreviewDialog, shortDate, shortTime } from "../preview-ui";

const parts = [
  { key: "platform", label: "平台留存", tone: "platform" },
  { key: "promoterCommission", label: "出单代理", tone: "promoter" },
  { key: "mentorCommission", label: "导师奖励", tone: "mentor" },
] as const;
const PERIOD_DATE = demoAuditItems[0].createdAt.slice(0, 10);
type SplitFilter = "all" | "direct" | "team";

function SplitInspector({ order }: { order: AuditItem }) {
  const total = Number(moneyCents(order.profitAmount) ?? 0n);
  return (
    <div className="terminal-inspector-content">
      <header>
        <span className="terminal-inspector-id">{order.orderNo}</span>
        <time dateTime={order.createdAt}>
          {shortDate(order.createdAt)} · {shortTime(order.createdAt)} UTC
        </time>
      </header>
      <div className="terminal-inspector-total">
        <span>订单利润</span>
        <strong>
          <Money value={order.profitAmount} />
        </strong>
      </div>
      <div className="terminal-split-strip" aria-hidden="true">
        {parts.map(({ key, tone }) => {
          const amount = Number(moneyCents(order[key]?.amount) ?? 0n);
          return (
            amount > 0 && (
              <span
                data-tone={tone}
                style={{ width: `${total > 0 ? (amount / total) * 100 : 0}%` }}
                key={key}
              />
            )
          );
        })}
      </div>
      <dl className="terminal-inspector-parts">
        {parts.map(({ key, label, tone }) => {
          const split = order[key];
          const name = key === "platform" ? "平台" : order[key]?.recipientName;
          return (
            <div key={key}>
              <dt>
                <span data-tone={tone} className="terminal-split-dot" />
                <span>
                  {label}
                  <small>
                    {split ? `${name} · ${split.ratePercent}%` : "直推订单"}
                  </small>
                </span>
              </dt>
              <dd>{displayAmount(split?.amount)}</dd>
            </div>
          );
        })}
      </dl>
    </div>
  );
}

export function TerminalAudit() {
  const [period, setPeriod] = useState<"week" | "month">("week");
  const [filter, setFilter] = useState<SplitFilter>("all");
  const [query, setQuery] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [mobileDetail, setMobileDetail] = useState(false);
  const [sort, setSort] = useState<"newest" | "profit">("newest");
  const monthOnly = period === "month";
  const orders = monthOnly
    ? demoAuditItems.filter(({ createdAt }) =>
        createdAt.startsWith(PERIOD_DATE.slice(0, 7)),
      )
    : demoAuditItems;
  const totalRevenue = sumMoney(
    orders.map((order) => order.platform?.amount ?? "0"),
  );
  const totalGmv = sumMoney(orders.map(({ totalAmount }) => totalAmount));
  const totalCommissions = sumMoney(
    orders.flatMap((order) => [
      order.promoterCommission?.amount ?? "0",
      order.mentorCommission?.amount ?? "0",
    ]),
  );
  const normalizedQuery = query.trim().toLowerCase();
  const visible = orders.filter((order) => {
    const team = Boolean(order.mentorCommission);
    const searchable =
      `${order.orderNo} ${order.promoter.displayName} ${order.mentorCommission?.recipientName ?? ""}`.toLowerCase();
    return (
      (filter === "all" || (filter === "team" ? team : !team)) &&
      searchable.includes(normalizedQuery)
    );
  });
  if (sort === "profit")
    visible.sort((a, b) => {
      const delta =
        (moneyCents(b.profitAmount) ?? 0n) - (moneyCents(a.profitAmount) ?? 0n);
      return delta === 0n ? 0 : delta > 0n ? 1 : -1;
    });
  const selected = visible.find(({ id }) => id === selectedId) ?? visible[0];

  function selectOrder(order: AuditItem) {
    setSelectedId(order.id);
    if (window.matchMedia("(max-width: 930px)").matches) setMobileDetail(true);
  }

  return (
    <div className="design-preview terminal terminal-audit">
      <header className="terminal-topbar">
        <div className="terminal-header-inner">
          <a href="#terminal-overview" className="terminal-brand">
            <span>
              <Layers3 size={20} strokeWidth={1.7} />
            </span>{" "}
            分润平台
          </a>
          <nav aria-label="工作台导航">
            <a href="#terminal-overview">资金概览</a>
            <a href="#terminal-ledger">订单审计</a>
          </nav>
          <Link
            href="/preview/terminal/wallet/"
            className="terminal-wallet-link"
          >
            <Smartphone size={16} />
            代理钱包 <ArrowUpRight size={14} />
          </Link>
        </div>
      </header>
      <main className="terminal-main">
        <header id="terminal-overview" className="terminal-title-line">
          <div>
            <h1>资金工作台</h1>
            <p>订单结算与代理分润</p>
          </div>
          <div className="terminal-period-block">
            <span>演示数据 · UTC</span>
            <label className="terminal-period">
              <select
                aria-label="统计周期"
                value={period}
                onChange={(event) =>
                  setPeriod(event.target.value as "week" | "month")
                }
              >
                <option value="week">09/27 – 10/03</option>
                <option value="month">10/01 – 10/03</option>
              </select>
              <ChevronDown size={15} />
            </label>
          </div>
        </header>
        <section className="terminal-statement" aria-label="平台资金概览">
          <div className="terminal-statement-core">
            <p>
              平台留存 <span>30%</span>
            </p>
            <strong>
              <Money value={totalRevenue} />
            </strong>
            <small>本期已结算 · CNY</small>
          </div>
          <dl className="terminal-statement-metrics">
            <div>
              <dt>全网成交额</dt>
              <dd>
                <Money value={totalGmv} />
              </dd>
            </div>
            <div>
              <dt>代理已分佣</dt>
              <dd>
                <Money value={totalCommissions} />
              </dd>
            </div>
            <div>
              <dt>已结算订单</dt>
              <dd>
                {orders.length} <small>笔</small>
              </dd>
            </div>
          </dl>
        </section>
        <section
          className="terminal-workspace"
          id="terminal-ledger"
          aria-labelledby="terminal-ledger-title"
        >
          <div className="terminal-order-list">
            <header className="terminal-ledger-header">
              <div>
                <h2 id="terminal-ledger-title">订单审计</h2>
                <p>{visible.length} 笔结算记录</p>
              </div>
              <label className="terminal-search">
                <Search size={16} />
                <input
                  value={query}
                  placeholder="订单号或代理姓名"
                  aria-label="搜索订单号或代理姓名"
                  onChange={(event) => setQuery(event.target.value)}
                />
                {query && (
                  <button
                    type="button"
                    aria-label="清空搜索"
                    onClick={() => setQuery("")}
                  >
                    <X size={15} />
                  </button>
                )}
              </label>
            </header>
            <div className="terminal-list-toolbar">
              <div
                className="terminal-filter"
                role="group"
                aria-label="分账类型"
              >
                {(
                  [
                    { value: "all", label: "全部" },
                    { value: "direct", label: "直推" },
                    { value: "team", label: "两级" },
                  ] as const
                ).map(({ value, label }) => (
                  <button
                    key={value}
                    type="button"
                    aria-pressed={filter === value}
                    onClick={() => setFilter(value)}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <button
                type="button"
                className="terminal-sort"
                onClick={() => setSort(sort === "newest" ? "profit" : "newest")}
                aria-label="切换订单排序"
              >
                <ChevronsUpDown size={14} />
                {sort === "newest" ? "最新订单" : "利润最高"}
              </button>
            </div>
            {visible.length ? (
              <ul className="terminal-orders">
                {visible.map((order) => (
                  <li key={order.id}>
                    <button
                      type="button"
                      aria-pressed={order.id === selected?.id}
                      onClick={() => selectOrder(order)}
                    >
                      <span className="terminal-order-icon">
                        <ArrowDownLeft size={17} strokeWidth={1.6} />
                      </span>
                      <span className="terminal-order-id">
                        <strong>{order.orderNo}</strong>
                        <small>
                          {order.promoter.displayName} ·{" "}
                          {shortDate(order.createdAt)}{" "}
                          {shortTime(order.createdAt)}
                        </small>
                      </span>
                      <span className="terminal-order-kind">
                        {order.mentorCommission ? "两级" : "直推"}
                      </span>
                      <span className="terminal-order-profit">
                        <strong>{displayAmount(order.profitAmount)}</strong>
                        <small>订单利润</small>
                      </span>
                      <ChevronRight
                        size={15}
                        className="terminal-order-arrow"
                      />
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="terminal-no-results">
                <Search size={24} />
                <strong>没有匹配的订单</strong>
                <button
                  type="button"
                  onClick={() => {
                    setQuery("");
                    setFilter("all");
                  }}
                >
                  重置筛选
                </button>
              </div>
            )}
          </div>
          <aside className="terminal-inspector" aria-label="分账详情">
            <div className="terminal-inspector-title">
              <h2>分账详情</h2>
              {selected && <span>已结算</span>}
            </div>
            {selected ? (
              <SplitInspector order={selected} />
            ) : (
              <p>调整筛选后选择一笔订单。</p>
            )}
          </aside>
        </section>
      </main>
      {mobileDetail && selected && (
        <PreviewDialog title="分账详情" onClose={() => setMobileDetail(false)}>
          <SplitInspector order={selected} />
        </PreviewDialog>
      )}
    </div>
  );
}
