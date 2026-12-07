"use client";

import { useState } from "react";
import { Money } from "@/components/money";
import type { AuditItem } from "@/lib/admin-types";
import { displayAmount, moneyCents, sumMoney } from "@/lib/money";
import { shortDate } from "./preview-ui";

const allocation = [
  { key: "platform", label: "平台留存", tone: "platform" },
  { key: "promoterCommission", label: "出单代理", tone: "promoter" },
  { key: "mentorCommission", label: "导师奖励", tone: "mentor" },
] as const;

function getAllocation(orders: AuditItem[]) {
  return allocation.map(({ key, label, tone }) => ({
    label,
    tone,
    amount: sumMoney(orders.map((order) => order[key]?.amount ?? "0")) ?? "0",
  }));
}

function percent(value: string, total: number) {
  return total > 0 ? (Number(moneyCents(value) ?? 0n) / total) * 100 : 0;
}

export function PartnerSummary({
  orders,
  days,
}: {
  orders: AuditItem[];
  days: string[];
}) {
  const [focusedDate, setFocusedDate] = useState<string | null>(null);
  const series = days.map((date) => {
    const daily = orders.filter(({ createdAt }) => createdAt.startsWith(date));
    return {
      date,
      allocation: getAllocation(daily),
      profit: sumMoney(daily.map(({ profitAmount }) => profitAmount)) ?? "0",
    };
  });
  const selected =
    series.find(({ date }) => date === focusedDate) ?? series.at(-1);
  const totalProfit = sumMoney(orders.map(({ profitAmount }) => profitAmount));
  const maximum = Math.max(
    1,
    ...series.map(({ profit }) => Number(moneyCents(profit) ?? 0n)),
  );
  const overall = getAllocation(orders);
  const totalCents = Number(moneyCents(totalProfit) ?? 0n);
  const metrics = [
    {
      label: "订单成交额",
      value: sumMoney(orders.map(({ totalAmount }) => totalAmount)),
    },
    {
      label: "代理分佣",
      value: sumMoney(overall.slice(1).map(({ amount }) => amount)),
    },
    { label: "平台留存", value: overall[0].amount },
  ];

  return (
    <section className="partner-finance-summary" aria-label="资金概览">
      <dl className="partner-finance-metrics">
        {metrics.map(({ label, value }) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>
              <Money value={value} />
            </dd>
          </div>
        ))}
      </dl>
      <div className="partner-finance-panels">
        <section className="partner-finance-panel" aria-label="每日利润分配">
          <header className="partner-panel-heading">
            <div>
              <h2>每日利润分配</h2>
              <p>按订单日期统计 · UTC</p>
            </div>
            {selected && (
              <div className="partner-chart-readout" aria-live="polite">
                <span>{shortDate(selected.date)}</span>
                <strong>{displayAmount(selected.profit)}</strong>
              </div>
            )}
          </header>
          <div
            className="partner-chart"
            onMouseLeave={() => setFocusedDate(null)}
          >
            {series.map(({ date, allocation: daily, profit }) => (
              <button
                key={date}
                type="button"
                data-current={date === selected?.date}
                aria-label={`${shortDate(date)} 利润 ${displayAmount(profit)}`}
                onFocus={() => setFocusedDate(date)}
                onBlur={() => setFocusedDate(null)}
                onMouseEnter={() => setFocusedDate(date)}
                onClick={() => setFocusedDate(date)}
              >
                <span className="partner-chart-column" aria-hidden="true">
                  {daily.map(({ amount, tone }) => (
                    <span
                      key={tone}
                      data-tone={tone}
                      style={{ height: `${percent(amount, maximum) * 0.94}%` }}
                    />
                  ))}
                </span>
                <span className="partner-chart-date">{shortDate(date)}</span>
              </button>
            ))}
          </div>
        </section>
        <section
          className="partner-finance-panel partner-allocation"
          aria-labelledby="profit-allocation-title"
        >
          <header className="partner-panel-heading">
            <div>
              <h2 id="profit-allocation-title">资金去向</h2>
              <p>出单利润池合计</p>
            </div>
          </header>
          <div className="partner-allocation-total">
            <Money value={totalProfit} />
          </div>
          <div className="partner-allocation-strip" aria-hidden="true">
            {overall.map(({ amount, tone }) => (
              <span
                key={tone}
                data-tone={tone}
                style={{ flexBasis: `${percent(amount, totalCents)}%` }}
              />
            ))}
          </div>
          <dl className="partner-allocation-legend">
            {overall.map(({ label, amount, tone }) => (
              <div key={tone}>
                <dt>
                  <span data-tone={tone} />
                  {label}
                </dt>
                <dd>{displayAmount(amount)}</dd>
              </div>
            ))}
          </dl>
        </section>
      </div>
    </section>
  );
}
