"use client";
import { useWorkspaceLanguage } from "@/lib/workspace-language";
import { useState } from "react";
import {
  dateBounds,
  choiceForBounds,
  inclusiveEnd,
  type DateBounds,
  type RangeChoice,
} from "@/lib/date-range";

export function DateFilter({
  onChange,
  demo = false,
  bounds,
}: {
  onChange: (bounds: DateBounds) => void;
  demo?: boolean;
  bounds?: DateBounds;
}) {
  const { t } = useWorkspaceLanguage();
  const now = demo ? new Date("2026-10-03T12:00:00Z") : new Date();
  const [choice, setChoice] = useState<RangeChoice>(() =>
    choiceForBounds(bounds ?? {}, now),
  );
  const [start, setStart] = useState(bounds?.from ?? "");
  const [end, setEnd] = useState(bounds ? inclusiveEnd(bounds) : "");
  const [error, setError] = useState("");
  const input =
    "min-h-11 min-w-0 rounded-xl border border-[var(--agent-line,rgba(255,255,255,.08))] bg-[var(--agent-surface,#121212)] px-3 text-sm text-[var(--agent-text,#F5F5F5)] [color-scheme:var(--agent-color-scheme,dark)]";
  function choose(value: RangeChoice) {
    setChoice(value);
    setError("");
    if (value !== "custom") onChange(dateBounds(value, now));
  }
  return (
    <div className="space-y-3">
      <div
        className="flex flex-wrap gap-2"
        role="group"
        aria-label={t("筛选日期")}
      >
        {(
          [
            ["all", t("全部时间")],
            ["month", t("本月")],
            ["previous", t("上月")],
            ["custom", t("自定义")],
          ] as const
        ).map(([value, label]) => (
          <button
            key={value}
            type="button"
            aria-pressed={choice === value}
            onClick={() => choose(value)}
            className={
              "min-h-11 rounded-full px-3.5 text-xs font-semibold " +
              (choice === value
                ? "bg-[var(--action-bg)] text-[var(--action-text)]"
                : "border border-[var(--agent-line,rgba(255,255,255,.08))] text-[var(--agent-muted,#929292)]")
            }
          >
            {label}
          </button>
        ))}
      </div>
      {choice === "custom" && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            try {
              onChange(dateBounds("custom", new Date(), start, end));
              setError("");
            } catch (reason) {
              setError((reason as Error).message);
            }
          }}
          className="space-y-2"
        >
          <div className="grid grid-cols-2 gap-2">
            <label className="min-w-0 text-xs text-[var(--agent-muted,#929292)]">
              {t("开始日期")}
              <input
                aria-label={t("开始日期")}
                type="date"
                value={start}
                onChange={(e) => setStart(e.target.value)}
                className={input + " mt-1 w-full"}
              />
            </label>
            <label className="min-w-0 text-xs text-[var(--agent-muted,#929292)]">
              {t("结束日期")}
              <input
                aria-label={t("结束日期")}
                type="date"
                min={start || undefined}
                value={end}
                onChange={(e) => setEnd(e.target.value)}
                className={input + " mt-1 w-full"}
              />
            </label>
          </div>
          <button
            type="submit"
            className="min-h-11 rounded-full bg-[var(--action-bg)] px-4 text-xs font-bold text-[var(--action-text)]"
          >
            {t("应用日期 · UTC")}
          </button>
          {error && (
            <p
              role="alert"
              className="text-sm text-[var(--agent-text,#F5F5F5)]"
            >
              {t(error)}
            </p>
          )}
        </form>
      )}
      {bounds && (bounds.from || bounds.to) && (
        <p className="text-xs text-[var(--console-muted)]">
          {t("生效日期")} · {bounds.from ?? t("不限起始")} —{" "}
          {inclusiveEnd(bounds) || t("不限结束")} UTC
        </p>
      )}
    </div>
  );
}
