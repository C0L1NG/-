"use client";

import Link from "next/link";
import {
  ArrowUpRight,
  CalendarDays,
  ChevronDown,
  ChevronRight,
  Layers3,
  ChartNoAxesCombined,
  ReceiptText,
  Search,
  Smartphone,
} from "lucide-react";
import { useState } from "react";
import { demoAuditItems } from "@/lib/admin-demo-data";
import type { AuditItem } from "@/lib/admin-types";
import { displayAmount, sumMoney } from "@/lib/money";
import { Money } from "@/components/money";
import { PreviewDialog, shortDate, shortTime } from "./preview-ui";
import { RevenueChart } from "./revenue-chart";
import { PartnerSummary } from "./partner-summary";

type Period = "week" | "month";
const weekDays = [
  "2026-09-27",
  "2026-09-28",
  "2026-09-29",
  "2026-09-30",
  "2026-10-01",
  "2026-10-02",
  "2026-10-03",
];
const demoMonth = demoAuditItems[0].createdAt.slice(0, 7);
const periods = {
  week: { label: "最近 7 天", description: "09/27 – 10/03", days: weekDays },
  month: {
    label: "演示本月",
    description: "10/01 – 10/03",
    days: weekDays.filter((date) => date.startsWith(demoMonth)),
  },
} satisfies Record<
  Period,
  { label: string; description: string; days: string[] }
>;

export function AuditPreview({
  appearance = "graphite",
}: {
  appearance?: "graphite" | "partner";
}) {
  const partner = appearance === "partner";
  const [period, setPeriod] = useState<Period>("week");
  const [query, setQuery] = useState("");
  const [split, setSplit] = useState("all");
  const [selected, setSelected] = useState<AuditItem | null>(null);
  const range = periods[period];
  const orders = demoAuditItems.filter((item) =>
    range.days.includes(item.createdAt.slice(0, 10)),
  );
  const metrics = [
    {
      label: "全网成交额",
      value: sumMoney(orders.map((item) => item.totalAmount)),
    },
    {
      label: "代理已分佣",
      value: sumMoney(
        orders.flatMap((item) => [
          item.promoterCommission?.amount ?? "0",
          item.mentorCommission?.amount ?? "0",
        ]),
      ),
    },
    {
      label: "已结算订单",
      value: String(orders.length),
      count: true,
    },
  ];
  const chart = range.days.map((date) => ({
    date,
    amount:
      sumMoney(
        orders
          .filter((item) => item.createdAt.startsWith(date))
          .map((item) => item.platform?.amount ?? "0"),
      ) ?? "0",
  }));
  const visible = orders.filter((item) => {
    const text =
      `${item.orderNo} ${item.promoter.displayName} ${item.mentorCommission?.recipientName ?? ""}`.toLowerCase();
    return (
      text.includes(query.trim().toLowerCase()) &&
      (split === "all" || Boolean(item.mentorCommission) === (split === "team"))
    );
  });

  return (
    <div
      className={`design-preview audit-preview${partner ? " partner-audit" : ""}`}
    >
      <header className="audit-topbar">
        <div className="audit-topbar-inner">
          <a href="#audit-overview" className="audit-brand">
            <span>
              <Layers3 size={17} strokeWidth={1.8} />
            </span>
            <b>分润平台</b>
          </a>
          <nav aria-label="审计导航">
            <a href="#audit-overview">
              {partner && <ChartNoAxesCombined size={16} />}资金概览
            </a>
            <a href="#audit-records">
              {partner && <ReceiptText size={16} />}订单流水
            </a>
          </nav>
          <div className="audit-topbar-right">
            <Link
              className="audit-switch"
              href={partner ? "/preview/partner/wallet/" : "/preview/wallet/"}
            >
              <Smartphone size={15} /> <span>代理钱包</span>{" "}
              <ArrowUpRight size={13} />
            </Link>
            {partner && (
              <Link className="partner-theme-link" href="/preview/audit/">
                暗色样板
              </Link>
            )}
            <span className="audit-demo">演示数据</span>
            <span className="audit-avatar" aria-label="管理员">
              管
            </span>
          </div>
        </div>
      </header>
      <main className="audit-main">
        <div className="audit-content">
          <header id="audit-overview" className="audit-page-title">
            <div>
              <h1>{partner ? "返佣总览" : "分润审计"}</h1>
              <p>
                平台留存与代理分佣 <span>·</span> 人民币
              </p>
            </div>
            <label className="preview-select">
              <CalendarDays size={16} />
              <select
                aria-label="统计周期"
                value={period}
                onChange={(event) => setPeriod(event.target.value as Period)}
              >
                <option value="week">最近 7 天</option>
                <option value="month">演示本月</option>
              </select>
              <ChevronDown size={14} />
            </label>
          </header>
          {partner ? (
            <PartnerSummary orders={orders} days={range.days} />
          ) : (
            <section className="audit-summary" aria-label="资金概览">
              <div className="audit-hero">
                <div className="audit-hero-copy">
                  <p>平台净收益</p>
                  <div className="audit-hero-amount">
                    <Money value={sumMoney(chart.map((day) => day.amount))} />
                  </div>
                  <div className="audit-hero-note">
                    <span>30% 平台留存</span>
                    <span>{range.description} · UTC</span>
                  </div>
                </div>
                <RevenueChart days={chart} />
              </div>
              <dl className="audit-metrics">
                {metrics.map(({ label, value, count }) => (
                  <div key={label}>
                    <dt>{label}</dt>
                    <dd>
                      {count ? (
                        <>
                          {value}
                          <small> 笔</small>
                        </>
                      ) : (
                        <Money value={value} />
                      )}
                    </dd>
                  </div>
                ))}
              </dl>
            </section>
          )}
          <section id="audit-records" className="audit-records">
            <header className="audit-records-heading">
              <div>
                <h2>订单流水</h2>
                <p>
                  {range.description} <span>·</span> UTC <span>·</span>{" "}
                  {visible.length} 笔
                </p>
              </div>
              <div className="audit-controls">
                <label className="audit-search">
                  <Search size={16} />
                  <input
                    value={query}
                    onChange={(event) => setQuery(event.target.value)}
                    placeholder="搜索订单号或姓名"
                    aria-label="搜索订单号或姓名"
                  />
                </label>
                <label className="preview-select">
                  <select
                    aria-label="分账类型"
                    value={split}
                    onChange={(event) => setSplit(event.target.value)}
                  >
                    <option value="all">全部订单</option>
                    <option value="direct">直推分账</option>
                    <option value="team">两级分账</option>
                  </select>
                  <ChevronDown size={14} />
                </label>
              </div>
            </header>
            <div className="audit-table-scroll">
              <table>
                <thead>
                  <tr>
                    <th scope="col">订单 / 时间</th>
                    <th scope="col">出单代理</th>
                    <th scope="col">订单利润</th>
                    <th scope="col">平台留存</th>
                    {partner && <th scope="col">分账方式</th>}
                    <th scope="col">结算状态</th>
                  </tr>
                </thead>
                <tbody>
                  {visible.map((item) => (
                    <tr key={item.id}>
                      <td>
                        <button
                          type="button"
                          className="audit-order-button"
                          onClick={() => setSelected(item)}
                          aria-label={`查看 ${item.orderNo} 分账`}
                        >
                          <span>
                            <b>{item.orderNo}</b>
                            <small>
                              {shortDate(item.createdAt)} ·{" "}
                              {shortTime(item.createdAt)}
                            </small>
                          </span>
                          <ChevronRight size={14} className="audit-row-arrow" />
                        </button>
                      </td>
                      <td>{item.promoter.displayName}</td>
                      <td className="audit-number">
                        {displayAmount(item.profitAmount)}
                      </td>
                      <td className="audit-number audit-income">
                        {displayAmount(item.platform?.amount)}
                      </td>
                      {partner && (
                        <td className="partner-split-kind">
                          {item.mentorCommission ? "两级分账" : "直推分账"}
                        </td>
                      )}
                      <td>
                        <span className="audit-status">
                          <span />
                          已结算
                        </span>
                      </td>
                    </tr>
                  ))}
                  {!visible.length && (
                    <tr>
                      <td className="audit-empty" colSpan={partner ? 6 : 5}>
                        没有匹配的订单
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      </main>
      {selected && (
        <PreviewDialog
          title="订单分账"
          placement={partner ? "end" : "center"}
          onClose={() => setSelected(null)}
        >
          <p className="preview-dialog-meta audit-number">
            {selected.orderNo} · {shortDate(selected.createdAt)}{" "}
            {shortTime(selected.createdAt)} UTC
          </p>
          <div className="preview-dialog-total">
            <span>订单利润</span>
            <strong>{displayAmount(selected.profitAmount)}</strong>
          </div>
          <dl className="preview-detail-list">
            {[
              { label: "平台留存", split: selected.platform, name: "平台" },
              {
                label: "出单代理",
                split: selected.promoterCommission,
                name: selected.promoterCommission?.recipientName,
              },
              {
                label: "导师奖励",
                split: selected.mentorCommission,
                name: selected.mentorCommission?.recipientName,
              },
            ].map(({ label, split, name }) => (
              <div key={label}>
                <dt>
                  {label}
                  <small>
                    {split ? `${name} · ${split.ratePercent}%` : "直推订单"}
                  </small>
                </dt>
                <dd>{split ? displayAmount(split.amount) : "—"}</dd>
              </div>
            ))}
          </dl>
        </PreviewDialog>
      )}
    </div>
  );
}
