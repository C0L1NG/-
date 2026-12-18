"use client";
import { useId, useState } from "react";
import { ChartSpline } from "lucide-react";
import { useWorkspaceLanguage } from "@/lib/workspace-language";
import { displayAmount, moneyCents, decimalMoney } from "@/lib/money";
import { DEMO_NOW } from "@/lib/demo-data";
import { demoAuditItems } from "@/lib/admin-demo-data";
import type { LedgerItem } from "@/lib/types";

// The demo contains a complete UTC week. A paginated live response cannot stand in for it.
export function DemoTrend({
  ledger,
  hidden = false,
}: {
  ledger?: LedgerItem[];
  hidden?: boolean;
}) {
  const { t } = useWorkspaceLanguage();
  const id = useId();
  const [selected, setSelected] = useState<number | null>(null);
  const days = Array.from({ length: 7 }, (_, i) =>
    new Date(Date.parse(DEMO_NOW) - (6 - i) * 86400000)
      .toISOString()
      .slice(0, 10),
  );
  const entries = ledger
    ? ledger.map((item) => [item.settledAt, item.commissionAmount])
    : demoAuditItems.map((item) => [item.createdAt, item.platform?.amount]);
  const values = days.map((day) =>
    entries.reduce(
      (sum, [date, value]) =>
        date?.startsWith(day) ? sum + (moneyCents(value) ?? 0n) : sum,
      0n,
    ),
  );
  const total = values.reduce((a, b) => a + b, 0n);
  const min = values.reduce((a, b) => (a < b ? a : b), 0n),
    max = values.reduce((a, b) => (a > b ? a : b), 0n);
  const points = values.map((v, i) => ({
    x: 16 + 50 * i,
    y: 88 - Number(((v - min) * 7600n) / (max - min || 1n)) / 100,
  }));
  const line = points
    .map(({ x, y }, i) =>
      i
        ? `C${x - 29} ${points[i - 1].y} ${x - 21} ${y} ${x} ${y}`
        : `M${x} ${y}`,
    )
    .join(" ");
  const current = points[selected ?? 6];
  const date = (i: number) => days[i].slice(5).replace("-", "/");
  return (
    <section className="earnings-trend" aria-label={t("收益走势")}>
      <div className="trend-header">
        <h2>
          <ChartSpline size={17} />
          {t("收益走势")}
        </h2>
        <button
          type="button"
          disabled={selected === null}
          onClick={() => setSelected(null)}
        >
          {selected === null ? t("近 7 日") : date(selected) + " ×"}
        </button>
      </div>
      <strong aria-live="polite">
        {displayAmount(
          selected === null
            ? decimalMoney(total)
            : decimalMoney(values[selected]),
          hidden,
        )}
      </strong>
      <div
        className="trend-plot"
        onPointerLeave={(e) => {
          if (e.pointerType === "mouse") setSelected(null);
        }}
      >
        <svg
          aria-hidden="true"
          viewBox="0 0 332 100"
          preserveAspectRatio="none"
        >
          <defs>
            <linearGradient id={id} x2="0" y2="1">
              <stop stopColor="#18b28e" stopOpacity=".29" />
              <stop offset="1" stopColor="#18b28e" stopOpacity=".015" />
            </linearGradient>
          </defs>
          {[12, 50, 88].map((y) => (
            <path
              key={y}
              d={`M0 ${y}h332`}
              stroke="currentColor"
              opacity=".16"
              strokeDasharray="3 4"
            />
          ))}
          <path d={line + "V100H16Z"} fill={`url(#${id})`} />
          <path
            d={line}
            fill="none"
            stroke="currentColor"
            strokeWidth="2.5"
            vectorEffect="non-scaling-stroke"
          />
        </svg>
        {days.map((day, i) => (
          <button
            type="button"
            key={day}
            aria-label={
              date(i) + " · " + displayAmount(decimalMoney(values[i]), hidden)
            }
            aria-pressed={i === selected}
            onPointerEnter={(e) => {
              if (e.pointerType === "mouse") setSelected(i);
            }}
            onClick={() => setSelected(i)}
            onFocus={() => setSelected(i)}
            onKeyDown={(e) => {
              if (e.key === "Escape") setSelected(null);
            }}
          >
            {date(i)}
          </button>
        ))}
        <i
          style={{ left: (current.x / 332) * 100 + "%", top: current.y + "%" }}
        />
      </div>
    </section>
  );
}
