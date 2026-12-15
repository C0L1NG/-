"use client";

import { useWorkspaceLanguage } from "@/lib/workspace-language";
import {
  ArrowRight,
  Check,
  Copy,
  CreditCard,
  LogOut,
  Moon,
  QrCode,
  Share2,
  ShieldCheck,
  Sun,
  Wallet,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { agentGet } from "@/lib/api";
import type { MiniProgramCode } from "@/lib/types";
import type { PayoutAccountPage } from "@/lib/api-contract.generated";
import { useAgent } from "./agent-context";
import { PayoutBinding } from "./withdrawal-panel";
import { PageHeading, Sheet, panel } from "./agent-ui";

type Dialog = "poster" | "bank" | "wechat" | "logout" | null;

export function AgentProfile() {
  const { t } = useWorkspaceLanguage();
  const {
    demo,
    overview,
    referral,
    theme,
    setTheme,
    notify,
    demoLevel,
    setDemoLevel,
    demoData,
    revision,
    refresh,
  } = useAgent();
  const [dialog, setDialog] = useState<Dialog>(null);
  const [code, setCode] = useState<MiniProgramCode | null>(null);
  const [codeLoading, setCodeLoading] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const [accounts, setAccounts] = useState<PayoutAccountPage | null>(null);
  const [accountError, setAccountError] = useState(false);
  const codeRequest = useRef<AbortController | null>(null);
  const canRecruit = overview?.currentCommissionRatePercent === 70;
  useEffect(() => {
    setCode(null);
    return () => codeRequest.current?.abort();
  }, [demoLevel]);
  useEffect(() => {
    if (demo) return;
    const controller = new AbortController();
    setAccountError(false);
    agentGet<PayoutAccountPage>("/api/agent/payout-accounts", controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) setAccounts(result);
      })
      .catch(() => {
        if (!controller.signal.aborted) setAccountError(true);
      });
    return () => controller.abort();
  }, [demo, revision]);
  const accountItems = demo ? demoData.accounts : accounts?.items;
  const accountStatus = (provider: "bank" | "wechat") => {
    const items = accountItems?.filter((x) => x.provider === provider);
    const item = items?.find((x) => !x.verified) ?? items?.[0];
    return accountError
      ? "读取失败"
      : !accountItems
        ? "读取中…"
        : item
          ? item.verified
            ? "已验证"
            : items?.some((x) => x.verified)
              ? "已验证 · 变更待核验"
              : "待核验"
          : provider === "bank"
            ? "需付款服务开通"
            : "未关联";
  };
  function closeDialog() {
    codeRequest.current?.abort();
    setCodeLoading(false);
    setDialog(null);
  }

  async function copyInvite() {
    if (!canRecruit) return notify("二级伙伴不能继续招募代理");
    if (!referral?.referralUrl) return notify("邀请链接正在加载");
    try {
      await navigator.clipboard.writeText(referral.referralUrl);
      notify("专属邀请链接已复制");
    } catch {
      notify("复制失败，请长按链接手动复制");
    }
  }
  async function shareInvite() {
    if (!canRecruit) return notify("二级伙伴不能继续招募代理");
    if (!referral?.referralUrl) return notify("邀请链接正在加载");
    if (navigator.share) {
      try {
        await navigator.share({
          title: t("加入我的团队"),
          text: t("通过我的专属邀请链接加入"),
          url: referral.referralUrl,
        });
        return;
      } catch (reason) {
        if (reason instanceof DOMException && reason.name === "AbortError")
          return;
      }
    }
    await copyInvite();
  }
  async function openPoster() {
    if (!canRecruit) return notify("二级伙伴不能继续招募代理");
    setDialog("poster");
    if (demo || code) return;
    const controller = new AbortController();
    codeRequest.current?.abort();
    codeRequest.current = controller;
    setCodeLoading(true);
    try {
      setCode(
        await agentGet<MiniProgramCode>(
          "/api/agent/mini-program-code",
          controller.signal,
        ),
      );
    } catch {
      if (!controller.signal.aborted) notify("太阳码暂时无法生成，请稍后重试");
    } finally {
      setCodeLoading(false);
    }
  }
  async function logout() {
    if (demo) {
      setDialog(null);
      notify("演示模式无需退出登录");
      return;
    }
    setLoggingOut(true);
    try {
      const response = await fetch("/api/agent/logout", {
        method: "POST",
        credentials: "same-origin",
      });
      if (!response.ok) throw new Error("logout failed");
      window.location.replace("/login/");
    } catch {
      setLoggingOut(false);
      notify("退出失败，请重试");
    }
  }

  return (
    <>
      <PageHeading
        title={t("我的")}
        subtitle={t("管理你的专属推广、收款方式与账户偏好。")}
      />
      {demo && (
        <div className={panel + " mb-5 p-4"}>
          <p className="mb-3 text-xs text-[var(--agent-muted)]">
            {t("切换演示身份 · 虚构账户")}
          </p>
          <div className="grid grid-cols-2 gap-2">
            {(
              [
                ["first", t("一级伙伴")],
                ["second", t("二级伙伴")],
              ] as const
            ).map(([value, label]) => (
              <button
                key={value}
                type="button"
                aria-pressed={demoLevel === value}
                onClick={() => setDemoLevel(value)}
                className={
                  "min-h-11 rounded-full text-sm font-semibold " +
                  (demoLevel === value
                    ? "bg-[var(--action-bg)] text-[var(--action-text)]"
                    : "bg-[var(--agent-soft)] text-[var(--agent-muted)]")
                }
              >
                {t(label)}
              </button>
            ))}
          </div>
        </div>
      )}
      <div className={panel + " flex items-center gap-4 p-5"}>
        <span className="flex h-14 w-14 items-center justify-center overflow-hidden rounded-full border border-white/[0.1] bg-[var(--agent-soft)] text-[15px] font-extrabold text-[var(--agent-accent-text)]">
          {overview?.avatarUrl ? (
            <img
              src={overview.avatarUrl}
              alt=""
              className="h-full w-full object-cover"
            />
          ) : (
            (overview?.displayName || "代理").slice(0, 2)
          )}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[17px] font-extrabold">
            {overview?.displayName || "代理伙伴"}
          </span>
          <span className="mt-1 block text-[11px] text-[var(--agent-muted)]">
            {overview?.currentCommissionRatePercent === 49
              ? t("Lv.2 认证合伙人")
              : t("Lv.1 认证合伙人")}
          </span>
        </span>
        <ShieldCheck
          size={21}
          strokeWidth={1.5}
          className="text-[var(--agent-accent-text)]"
        />
      </div>

      <section
        id="invite"
        className="mt-7 scroll-mt-7 rounded-[28px] border border-transparent bg-[var(--agent-surface)] p-6"
      >
        <div className="flex items-center justify-between">
          <p className="text-[10px] font-bold uppercase tracking-[0.18em] text-[var(--agent-accent-text)]">
            Your invitation
          </p>
          <span className="flex h-9 w-9 items-center justify-center rounded-full border border-white/[0.08] bg-white/[0.06] text-[var(--agent-accent-text)]">
            <QrCode size={18} />
          </span>
        </div>
        <h2 className="mt-5 text-[23px] font-extrabold leading-tight tracking-[-0.05em]">
          {t("直属代理邀请")}
        </h2>
        <p className="mt-2 text-[13px] leading-6 text-[var(--agent-muted)]">
          {canRecruit
            ? t("邀请链接用于发展直属二级伙伴，获得他们出单利润的 21% 奖励。")
            : t("你是二级伙伴，享有自身出单利润的 49%，不再发展下一层代理。")}
          <span className="mt-2 block">
            {t("当前邀请码用于代理入驻，客户购买推广入口尚未开通。")}
          </span>
        </p>
        <div className="mt-6 rounded-lg border border-[var(--agent-line)] bg-black/10 px-4 py-3.5">
          <p className="text-xs text-[var(--agent-muted)]">
            {t("我的专属邀请码")}
          </p>
          <p className="mt-1.5 font-mono text-[18px] font-bold tracking-[0.08em] text-[var(--agent-accent-text)]">
            {referral?.referralCode ?? "加载中…"}
          </p>
        </div>
        {canRecruit && (
          <input
            aria-label={t("专属代理邀请链接")}
            readOnly
            value={referral?.referralUrl ?? ""}
            onFocus={(event) => event.currentTarget.select()}
            className="mt-3 min-h-11 w-full rounded-xl bg-transparent font-mono text-xs text-[var(--agent-muted)]"
          />
        )}
        <div className="mt-6 grid grid-cols-2 gap-2.5">
          <button
            type="button"
            onClick={copyInvite}
            disabled={!referral || !canRecruit}
            className="flex h-11 items-center justify-center gap-1.5 rounded-full bg-[var(--action-bg)] text-[13px] font-semibold text-[var(--action-text)] disabled:opacity-50"
          >
            <Copy size={14} />
            {t("复制链接")}
          </button>
          <button
            type="button"
            onClick={shareInvite}
            disabled={!referral || !canRecruit}
            className="flex h-11 items-center justify-center gap-1.5 rounded-full border border-[var(--agent-line)] bg-white/[0.06] text-[13px] font-semibold text-[var(--agent-text)] disabled:opacity-50"
          >
            <Share2 size={14} />
            {t("分享邀请")}
          </button>
        </div>
        <button
          type="button"
          onClick={openPoster}
          disabled={!canRecruit || !referral}
          className="mt-2.5 flex h-11 w-full items-center justify-center gap-2 rounded-full border border-[var(--agent-line)] text-[13px] font-bold text-[var(--agent-text)] disabled:opacity-40"
        >
          <QrCode size={15} />
          {t("生成微信太阳码海报")} <ArrowRight size={14} />
        </button>
      </section>

      <section className="mt-9">
        <h2 className="mb-3 text-[16px] font-extrabold tracking-[-0.04em]">
          {t("收款方式")}
        </h2>
        <div className={panel + " overflow-hidden"}>
          <button
            type="button"
            onClick={() => setDialog("bank")}
            className="flex w-full items-center gap-3 px-5 py-4 text-left"
          >
            <span className="flex h-9 w-9 items-center justify-center rounded-full border border-white/[0.05] bg-white/[0.06] text-[var(--agent-muted)]">
              <CreditCard size={17} />
            </span>
            <span className="flex-1 text-[13px] font-semibold">
              {t("提现银行卡绑定")}
            </span>
            <span className="text-xs text-[var(--agent-muted)]">
              {accountStatus("bank")}
            </span>
            <ArrowRight size={14} className="text-[var(--agent-muted)]" />
          </button>
          <button
            type="button"
            onClick={() => setDialog("wechat")}
            className="flex w-full items-center gap-3 border-t border-[var(--agent-line)] px-5 py-4 text-left"
          >
            <span className="flex h-9 w-9 items-center justify-center rounded-full border border-white/[0.05] bg-white/[0.06] text-[var(--agent-muted)]">
              <Wallet size={17} />
            </span>
            <span className="flex-1 text-[13px] font-semibold">
              {t("微信零钱绑定")}
            </span>
            <span className="text-xs text-[var(--agent-muted)]">
              {accountStatus("wechat")}
            </span>
            <ArrowRight size={14} className="text-[var(--agent-muted)]" />
          </button>
        </div>
      </section>

      <Link
        href="/agent/withdrawals/"
        className={
          panel +
          " mt-5 flex min-h-14 items-center justify-between px-5 text-sm font-semibold"
        }
      >
        <span>{t("我的提现记录")}</span>
        <ArrowRight size={16} />
      </Link>

      <section className="mt-9">
        <h2 className="mb-3 text-[16px] font-extrabold tracking-[-0.04em]">
          {t("偏好与安全")}
        </h2>
        <div className={panel + " p-5"}>
          <div className="flex items-center gap-2 text-[12px] font-semibold">
            <Moon size={17} className="text-[var(--agent-accent-text)]" />
            {t("系统主题")}
          </div>
          <div
            role="group"
            aria-label={t("选择系统主题")}
            className="mt-4 grid grid-cols-2 gap-2 rounded-full bg-[var(--agent-soft)] p-1"
          >
            <button
              type="button"
              onClick={() => setTheme("dark")}
              aria-pressed={theme === "dark"}
              className={
                "flex h-9 items-center justify-center gap-1.5 rounded-full text-[13px] font-semibold " +
                (theme === "dark"
                  ? "bg-[var(--action-bg)] text-[var(--action-text)]"
                  : "text-[var(--agent-muted)]")
              }
            >
              <Moon size={13} />
              {t("深色")} {theme === "dark" && <Check size={12} />}
            </button>
            <button
              type="button"
              onClick={() => setTheme("light")}
              aria-pressed={theme === "light"}
              className={
                "flex h-9 items-center justify-center gap-1.5 rounded-full text-[13px] font-semibold " +
                (theme === "light"
                  ? "bg-[var(--action-bg)] text-[var(--action-text)]"
                  : "text-[var(--agent-muted)]")
              }
            >
              <Sun size={13} />
              {t("浅色")} {theme === "light" && <Check size={12} />}
            </button>
          </div>
        </div>
        <button
          type="button"
          onClick={() => setDialog("logout")}
          className={
            panel +
            " mt-2.5 flex w-full items-center gap-3 px-5 py-4 text-left text-[12px] font-semibold"
          }
        >
          <LogOut
            size={17}
            strokeWidth={1.7}
            className="text-[var(--agent-muted)]"
          />
          {t("安全退出登录")}{" "}
          <ArrowRight size={14} className="ml-auto text-[var(--agent-muted)]" />
        </button>
      </section>
      <p className="mt-10 text-center text-xs text-[var(--agent-muted)]">
        {t("平台统一结算 · 仅查看本人及直属团队")}
      </p>

      {dialog === "poster" && (
        <Sheet title={t("微信太阳码海报")} onClose={closeDialog}>
          <div className="rounded-[25px] border border-[var(--agent-line)] bg-[var(--agent-surface)] p-6 text-center">
            <div className="mx-auto flex h-44 w-44 items-center justify-center overflow-hidden rounded-xl bg-white p-3">
              {code?.imageDataUrl ? (
                <img
                  src={code.imageDataUrl}
                  alt={t("微信小程序太阳码")}
                  className="h-full w-full object-contain"
                />
              ) : (
                <div className="flex flex-col items-center gap-2 text-[#888888]">
                  <QrCode size={54} strokeWidth={1.2} />
                  <span className="text-[10px] font-semibold">
                    {codeLoading
                      ? t("正在生成…")
                      : demo
                        ? t("演示模式无真实太阳码")
                        : t("暂时无法生成")}
                  </span>
                </div>
              )}
            </div>
            <p className="mt-5 font-mono text-[13px] font-bold tracking-wider text-[var(--agent-accent-text)]">
              {referral?.referralCode ?? "—"}
            </p>
            <p className="mt-2 text-xs text-[var(--agent-muted)]">
              {demo
                ? t("公开演示不可用于扫码绑定")
                : t("扫码进入小程序并绑定直属关系")}
            </p>
          </div>
          {code?.imageDataUrl && (
            <a
              href={code.imageDataUrl}
              download="agent-wechat-code.png"
              className="mt-4 flex h-12 items-center justify-center rounded-full bg-[var(--action-bg)] text-[12px] font-extrabold text-[var(--action-text)]"
            >
              {t("保存太阳码")}
            </a>
          )}
        </Sheet>
      )}
      {(dialog === "bank" || dialog === "wechat") && (
        <Sheet
          title={dialog === "bank" ? t("提现银行卡") : t("微信零钱")}
          onClose={() => setDialog(null)}
        >
          <PayoutBinding
            provider={dialog === "bank" ? "bank" : "wechat"}
            demo={demo}
            onComplete={refresh}
          />
        </Sheet>
      )}
      {dialog === "logout" && (
        <Sheet title={t("确认退出登录")} onClose={() => setDialog(null)}>
          <p className="text-[13px] leading-6 text-[var(--agent-muted)]">
            {t("退出后需要重新通过微信授权登录才能查看账户数据。")}
          </p>
          <button
            type="button"
            onClick={logout}
            disabled={loggingOut}
            className="mt-5 h-12 w-full rounded-full bg-[var(--action-bg)] text-[12px] font-extrabold text-[var(--action-text)] disabled:opacity-60"
          >
            {loggingOut ? t("正在退出…") : t("确认退出")}
          </button>
        </Sheet>
      )}
    </>
  );
}
