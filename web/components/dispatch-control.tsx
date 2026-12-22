"use client";
import { useState, useRef } from "react";
import { apiPost } from "@/lib/api";
import { useWorkspaceLanguage } from "@/lib/workspace-language";
type DispatchStatus = {
  snapshot?: string;
  preparedAt?: string;
  epoch: string;
  ready: boolean;
  enabled: boolean;
  firstApproved: boolean;
  revision: string | null;
};
export function DispatchControl() {
  const en = useWorkspaceLanguage().locale === "en";
  const serial = useRef(0);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState(false);
  const button =
    "rounded-full bg-[var(--console-raised)] px-4 py-2 disabled:opacity-40";
  const [gate, setGate] = useState<DispatchStatus>();
  async function dispatch(action: string) {
    if (
      action !== "status" &&
      !window.confirm(
        action === "pause"
          ? en
            ? "Pause new transfers and invalidate readiness?"
            : "暂停新转账并撤销当前验收？"
          : en
            ? "Authorize real transfers for this release?"
            : "确认授权此版本的真实自动出款？",
      )
    )
      return;
    const ticket = ++serial.current;
    setBusy(action);
    setError(false);
    try {
      const send = (action: string) =>
        apiPost<DispatchStatus>("/api/admin/dispatch", {
          action,
          epoch: gate?.epoch,
        });
      const result = await send(action);
      if (ticket !== serial.current) return;
      const verified = action === "status" ? result : await send("status");
      if (ticket !== serial.current) return;
      if (
        action === "pause" &&
        (verified.enabled || verified.ready || verified.epoch !== result.epoch)
      )
        throw Error();
      setGate(verified);
    } catch {
      if (ticket === serial.current) {
        setGate(undefined);
        setError(true);
      }
    } finally {
      if (ticket === serial.current) setBusy("");
    }
  }
  return (
    <section className="space-y-2 text-sm">
      {" "}
      <div className="flex flex-wrap gap-2">
        <button
          className={button}
          disabled={!!busy}
          onClick={() => dispatch("status")}
        >
          {en ? "Check dispatch" : "查看出款状态"}
        </button>
        <button
          className={button}
          disabled={busy === "pause"}
          onClick={() => dispatch("pause")}
        >
          {en ? "Pause transfers" : "紧急停付"}
        </button>
        {gate && (
          <span>
            {gate.revision?.slice(0, 8)} · {gate.snapshot?.slice(0, 12)} ·{" "}
            {gate.preparedAt &&
              new Date(gate.preparedAt).toLocaleString(en ? "en" : "zh")}{" "}
            ·{" "}
            {gate.enabled
              ? en
                ? "Enabled"
                : "已放行"
              : gate.ready
                ? gate.firstApproved
                  ? en
                    ? "Awaiting second approval"
                    : "待复核"
                  : en
                    ? "Awaiting approval"
                    : "待初审"
                : en
                  ? "Paused"
                  : "已暂停"}
          </span>
        )}
        {gate?.ready && !gate.enabled && (
          <button
            className={button}
            disabled={!!busy}
            onClick={() => dispatch("approve")}
          >
            {en ? "Approve dispatch" : "审批放行"}
          </button>
        )}
      </div>
      {error && (
        <p role="alert">
          {en
            ? "Dispatch status unknown. Check again or pause on host."
            : "未确认出款状态，请重新查询或在主机执行停付。"}
        </p>
      )}
    </section>
  );
}
