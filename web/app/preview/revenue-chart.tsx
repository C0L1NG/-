"use client";

import { useEffect, useRef, useState } from "react";
import { displayAmount, moneyCents } from "@/lib/money";
import { shortDate } from "./preview-ui";

const axisMoney = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 1 });

export function RevenueChart({
  days,
}: {
  days: { date: string; amount: string }[];
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [hovered, setHovered] = useState<string | null>(null);
  const active = days.some(({ date }) => date === hovered)
    ? hovered
    : days.at(-1)?.date;
  const values = days.map(({ amount }) => Number(moneyCents(amount) ?? 0n));
  const peak = Math.max(1, ...values);
  const step = 10 ** Math.floor(Math.log10(peak));
  const ceiling = Math.ceil(peak / step) * step;
  const valuesKey = values.join(",");

  useEffect(() => {
    const element = canvas.current;
    const ctx = element?.getContext("2d");
    if (!element || !ctx) return;
    const series = valuesKey.split(",").map(Number);

    function draw() {
      if (!element || !ctx) return;
      const { width, height } = element.getBoundingClientRect();
      if (!width || !height) return;
      const ratio = window.devicePixelRatio || 1;
      element.width = Math.round(width * ratio);
      element.height = Math.round(height * ratio);
      ctx.scale(ratio, ratio);
      const inset = width / (2 * series.length);
      const bottom = height - 7;
      const plotHeight = bottom - 9;
      const points = series.map((value, index) => ({
        x: inset + (index * width) / series.length,
        y: bottom - (value / ceiling) * plotHeight,
      }));
      const first = points[0];
      const last = points[points.length - 1];

      ctx.beginPath();
      for (const y of [9, bottom - plotHeight / 2, bottom]) {
        ctx.moveTo(0, y + 0.5);
        ctx.lineTo(width, y + 0.5);
      }
      ctx.strokeStyle = "rgba(211, 231, 218, 0.13)";
      ctx.lineWidth = 1;
      ctx.stroke();

      ctx.beginPath();
      ctx.moveTo(first.x, first.y);
      for (const point of points.slice(1)) ctx.lineTo(point.x, point.y);
      ctx.lineTo(last.x, bottom);
      ctx.lineTo(first.x, bottom);
      ctx.closePath();
      const fill = ctx.createLinearGradient(0, 0, 0, bottom);
      fill.addColorStop(0, "rgba(192, 232, 170, 0.16)");
      fill.addColorStop(1, "rgba(192, 232, 170, 0.015)");
      ctx.fillStyle = fill;
      ctx.fill();

      ctx.beginPath();
      ctx.moveTo(first.x, first.y);
      for (const point of points.slice(1)) ctx.lineTo(point.x, point.y);
      ctx.strokeStyle = "#b9dbaa";
      ctx.lineWidth = 1.5;
      ctx.lineJoin = "round";
      ctx.stroke();
    }

    draw();
    const observer = new ResizeObserver(draw);
    observer.observe(element);
    return () => observer.disconnect();
  }, [valuesKey, ceiling]);

  const activeDay = days.find(({ date }) => date === active);
  return (
    <div
      className="revenue-chart"
      role="group"
      aria-label="每日平台净收益，UTC"
    >
      <header>
        <span>每日净收益</span>
        {activeDay && (
          <span className="revenue-chart-readout">
            <span>{shortDate(activeDay.date)}</span>{" "}
            {displayAmount(activeDay.amount)}
          </span>
        )}
      </header>
      <div className="revenue-chart-layout">
        <div className="revenue-chart-axis" aria-hidden="true">
          {[ceiling, ceiling / 2, 0].map((value) => (
            <span key={value}>
              {value ? `${axisMoney.format(value / 1_000_000)} 万` : "0"}
            </span>
          ))}
        </div>
        <div className="revenue-chart-area">
          <canvas ref={canvas} aria-hidden="true" />
          <div
            className="revenue-chart-days"
            onMouseLeave={() => setHovered(null)}
          >
            {days.map(({ date, amount }, index) => (
              <button
                key={date}
                type="button"
                aria-label={`${shortDate(date)} 平台净收益 ${displayAmount(amount)}`}
                data-active={date === active}
                onFocus={() => setHovered(date)}
                onBlur={() => setHovered(null)}
                onMouseEnter={() => setHovered(date)}
                onClick={() => setHovered(date)}
              >
                <span
                  className="revenue-chart-marker"
                  aria-hidden="true"
                  style={{
                    bottom: `calc(7px + (100% - 16px) * ${values[index] / ceiling})`,
                  }}
                />
                <span>{shortDate(date)}</span>
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
