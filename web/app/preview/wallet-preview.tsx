"use client";

import Link from "next/link";
import {
  ArrowDownLeft,
  ArrowDownToLine,
  ArrowUpRight,
  Check,
  ChevronRight,
  Copy,
  Eye,
  EyeOff,
  Layers3,
  Link2,
  ReceiptText,
  RotateCcw,
  Share2,
  UserRound,
  UsersRound,
  Wallet,
} from "lucide-react";
import { useState } from "react";
import { Money } from "@/components/money";
import { getDemoAgent } from "@/lib/demo-data";
import { displayAmount, moneyCents } from "@/lib/money";
import type { LedgerItem } from "@/lib/types";
import { PreviewDialog, shortDate, shortTime } from "./preview-ui";
import { AccountStack } from "./terminal/account-stack";

const { overview, referral, ledger, wallet } = getDemoAgent("first");
const tabs = [
  { id: "wallet", label: "钱包", icon: Wallet },
  { id: "activity", label: "明细", icon: ReceiptText },
  { id: "profile", label: "我的", icon: UserRound },
] as const;
const filters = [
  { id: "all", label: "全部" },
  { id: "OWN_ORDER", label: "自己出单" },
  { id: "DOWNLINE_REWARD", label: "团队奖励" },
] as const;
type Tab = (typeof tabs)[number]["id"];
type Filter = (typeof filters)[number]["id"];

function sourceLabel(item: LedgerItem) {
  if (item.entryType === "refund") return "退款冲正";
  return item.roleType === "PARENT" ? "团队奖励" : "自己出单";
}

export function WalletPreview({
  appearance = "graphite",
}: {
  appearance?: "graphite" | "partner" | "terminal";
}) {
  const partner = appearance === "partner";
  const terminal = appearance === "terminal";
  const [tab, setTab] = useState<Tab>("wallet");
  const [filter, setFilter] = useState<Filter>("all");
  const [hidden, setHidden] = useState(false);
  const [action, setAction] = useState<"withdraw" | "share" | null>(null);
  const [entry, setEntry] = useState<LedgerItem | null>(null);
  const [copyState, setCopyState] = useState<"idle" | "done" | "error">("idle");
  const [amount, setAmount] = useState("");
  const [withdrawalPreviewed, setWithdrawalPreviewed] = useState(false);
  const amountCents = moneyCents(amount.trim()) ?? 0n;
  const canWithdraw =
    amountCents > 0n && amountCents <= (moneyCents(overview.balance) ?? 0n);

  function switchTab(next: Tab) {
    setTab(next);
    window.scrollTo({ top: 0, behavior: "instant" });
  }

  function openWithdrawal() {
    setAmount("");
    setWithdrawalPreviewed(false);
    setAction("withdraw");
  }

  function openShare() {
    setCopyState("idle");
    setAction("share");
  }

  async function copyReferral() {
    try {
      await navigator.clipboard.writeText(referral.referralUrl);
      setCopyState("done");
    } catch {
      setCopyState("error");
    }
  }

  function activity(items: LedgerItem[]) {
    return (
      <ul className="wallet-activity-list">
        {items.map((item) => {
          const negative = item.commissionAmount.startsWith("-");
          const Icon = negative
            ? RotateCcw
            : item.roleType === "PARENT"
              ? UsersRound
              : ArrowDownLeft;
          return (
            <li key={item.id}>
              <button type="button" onClick={() => setEntry(item)}>
                <span
                  className="wallet-entry-icon"
                  data-team={item.roleType === "PARENT"}
                >
                  <Icon size={19} strokeWidth={1.65} />
                </span>
                <span className="wallet-entry-copy">
                  <strong>{sourceLabel(item)}</strong>
                  <small>
                    {item.ratePercent}% · {shortDate(item.settledAt)}{" "}
                    {shortTime(item.settledAt)}
                  </small>
                </span>
                <span className="wallet-entry-amount" data-negative={negative}>
                  {displayAmount(item.commissionAmount, hidden, true)}
                </span>
                <ChevronRight size={14} className="wallet-entry-arrow" />
              </button>
            </li>
          );
        })}
      </ul>
    );
  }

  return (
    <div
      className={`design-preview wallet-preview${partner ? " partner-wallet" : ""}${terminal ? " terminal terminal-wallet" : ""}`}
    >
      <div className="wallet-shell">
        <header className="wallet-top">
          <button
            type="button"
            className="wallet-identity"
            onClick={() => switchTab("profile")}
            aria-label="查看我的账户"
          >
            <span className="wallet-avatar">
              {overview.displayName.slice(0, 1)}
            </span>
            <span>
              <strong>{overview.displayName}</strong>
              <small>一级合伙人</small>
            </span>
          </button>
          <span className="wallet-demo">演示账户</span>
        </header>
        <main className="wallet-main">
          {tab === "wallet" && (
            <>
              {terminal ? (
                <>
                  <h1 className="terminal-wallet-title">代理钱包</h1>
                  <AccountStack
                    amounts={{
                      balance: overview.balance,
                      earned: overview.totalEarned,
                      frozen: wallet.frozenBalance,
                    }}
                    hidden={hidden}
                    onToggleHidden={() => setHidden(!hidden)}
                  />
                  <div className="terminal-wallet-actions">
                    <button
                      type="button"
                      className="wallet-primary"
                      onClick={openWithdrawal}
                    >
                      <ArrowDownToLine size={17} />
                      申请提现
                    </button>
                    <button
                      type="button"
                      className="wallet-secondary"
                      onClick={openShare}
                    >
                      <Share2 size={17} />
                      推广邀请
                    </button>
                  </div>
                </>
              ) : (
                <>
                  <section
                    className="wallet-balance"
                    aria-labelledby="wallet-title"
                  >
                    <div className="wallet-balance-label">
                      <h1 id="wallet-title">可提现佣金</h1>
                      <button
                        type="button"
                        className="preview-icon-button"
                        onClick={() => setHidden(!hidden)}
                        aria-label={hidden ? "显示金额" : "隐藏金额"}
                        aria-pressed={hidden}
                      >
                        {hidden ? <EyeOff size={17} /> : <Eye size={17} />}
                      </button>
                    </div>
                    <div className="wallet-balance-number">
                      <Money value={overview.balance} hidden={hidden} />
                      <span>CNY</span>
                    </div>
                    <div className="wallet-actions">
                      <button
                        type="button"
                        className="wallet-primary"
                        onClick={openWithdrawal}
                      >
                        <ArrowDownToLine size={17} strokeWidth={1.8} />
                        申请提现
                      </button>
                      <button
                        type="button"
                        className="wallet-secondary"
                        onClick={
                          partner ? () => switchTab("activity") : openShare
                        }
                      >
                        {partner ? (
                          <ReceiptText size={16} />
                        ) : (
                          <Share2 size={16} />
                        )}
                        {partner ? "收益明细" : "分享邀请"}
                      </button>
                    </div>
                  </section>
                  <section
                    className="wallet-earnings"
                    aria-labelledby="wallet-earnings-title"
                  >
                    <div className="wallet-earnings-top">
                      <h2 id="wallet-earnings-title">佣金账户</h2>
                      <span className="wallet-card-symbol">
                        <Layers3
                          size={21}
                          strokeWidth={1.55}
                          aria-hidden="true"
                        />
                      </span>
                    </div>
                    <div className="wallet-earned-value">
                      <span>累计净收益</span>
                      <strong>
                        <Money value={overview.totalEarned} hidden={hidden} />
                      </strong>
                    </div>
                    <div className="wallet-earnings-bottom">
                      <span>
                        今日收益 <small>UTC</small>
                      </span>
                      <strong>
                        {displayAmount(
                          overview.todayEstimatedEarnings,
                          hidden,
                          true,
                        )}
                      </strong>
                    </div>
                  </section>
                </>
              )}
              {partner && (
                <button
                  type="button"
                  className="partner-invite"
                  onClick={openShare}
                >
                  <span className="partner-invite-icon">
                    <Link2 size={19} />
                  </span>
                  <span className="partner-invite-copy">
                    <strong>推广邀请</strong>
                    <small>{referral.referralCode}</small>
                  </span>
                  <span className="partner-invite-action">
                    分享 <ChevronRight size={15} />
                  </span>
                </button>
              )}
              <section aria-labelledby="wallet-activity-title">
                <header className="wallet-section-heading">
                  <h2 id="wallet-activity-title">最近入账</h2>
                  <button type="button" onClick={() => switchTab("activity")}>
                    全部明细 <ChevronRight size={15} />
                  </button>
                </header>
                {activity(ledger.slice(0, 2))}
              </section>
            </>
          )}
          {tab === "activity" && (
            <section>
              <header className="wallet-page-heading">
                <h1>交易明细</h1>
                <p>分润与退款记录 · UTC</p>
              </header>
              <div className="wallet-filters" aria-label="分润类型">
                {filters.map(({ id, label }) => (
                  <button
                    type="button"
                    key={id}
                    aria-pressed={filter === id}
                    onClick={() => setFilter(id)}
                  >
                    {label}
                  </button>
                ))}
              </div>
              {activity(
                ledger.filter(
                  (item) => filter === "all" || item.earningType === filter,
                ),
              )}
            </section>
          )}
          {tab === "profile" && (
            <section>
              <header className="wallet-page-heading">
                <h1>我的账户</h1>
                <p>代理资料与邀请</p>
              </header>
              <dl className="preview-detail-list wallet-profile-details">
                <div>
                  <dt>直属代理</dt>
                  <dd>{overview.directAgentCount} 人</dd>
                </div>
                <div>
                  <dt>自己出单分润</dt>
                  <dd>{overview.currentCommissionRatePercent}%</dd>
                </div>
                <div>
                  <dt>冻结余额</dt>
                  <dd>{displayAmount(wallet.frozenBalance, hidden)}</dd>
                </div>
                <div>
                  <dt>邀请码</dt>
                  <dd>{referral.referralCode}</dd>
                </div>
              </dl>
              <button
                type="button"
                className="wallet-primary wallet-full"
                onClick={openShare}
              >
                <Share2 size={17} />
                分享邀请
              </button>
              <Link
                href={
                  terminal
                    ? "/preview/terminal/audit/"
                    : partner
                      ? "/preview/partner/audit/"
                      : "/preview/audit/"
                }
                className="wallet-preview-link"
              >
                查看老板端审计样板 <ArrowUpRight size={16} />
              </Link>
            </section>
          )}
        </main>
        <nav className="wallet-tabs" aria-label="代理商导航">
          {tabs.map(({ id, label, icon: Icon }) => (
            <button
              type="button"
              key={id}
              aria-current={tab === id ? "page" : undefined}
              onClick={() => switchTab(id)}
            >
              <Icon size={22} strokeWidth={1.7} />
              {label}
            </button>
          ))}
        </nav>
      </div>
      {entry && (
        <PreviewDialog
          title={sourceLabel(entry)}
          onClose={() => setEntry(null)}
        >
          <p className="preview-dialog-meta">{entry.orderNo}</p>
          <div className="preview-dialog-total">
            <span>入账金额</span>
            <strong>
              {displayAmount(entry.commissionAmount, hidden, true)}
            </strong>
          </div>
          <dl className="preview-detail-list">
            <div>
              <dt>订单利润</dt>
              <dd>{displayAmount(entry.orderProfitAmount, hidden)}</dd>
            </div>
            <div>
              <dt>分润比例</dt>
              <dd>{entry.ratePercent}%</dd>
            </div>
            <div>
              <dt>记账时间 · UTC</dt>
              <dd>
                {shortDate(entry.settledAt)} {shortTime(entry.settledAt)}
              </dd>
            </div>
          </dl>
        </PreviewDialog>
      )}
      {action === "share" && (
        <PreviewDialog title="分享邀请" onClose={() => setAction(null)}>
          <p className="preview-dialog-meta">演示邀请码</p>
          <strong className="wallet-invite-code">
            {referral.referralCode}
          </strong>
          <label className="wallet-input-label">
            专属邀请链接
            <input
              className="wallet-field"
              readOnly
              value={referral.referralUrl}
              onFocus={(event) => event.target.select()}
            />
          </label>
          <button
            type="button"
            className="wallet-primary wallet-full"
            onClick={copyReferral}
          >
            {copyState === "done" ? <Check size={17} /> : <Copy size={17} />}
            {copyState === "done" ? "已复制" : "复制链接"}
          </button>
          <p className="preview-dialog-meta" role="status">
            {copyState === "error"
              ? "无法访问剪贴板，可长按链接复制。"
              : copyState === "done"
                ? "邀请链接已复制。"
                : ""}
          </p>
        </PreviewDialog>
      )}
      {action === "withdraw" && (
        <PreviewDialog title="申请提现" onClose={() => setAction(null)}>
          <p className="preview-dialog-meta">
            演示可提现额度 {displayAmount(overview.balance, hidden)}
          </p>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              if (canWithdraw) setWithdrawalPreviewed(true);
            }}
          >
            <label className="wallet-input-label">
              提现金额（CNY）
              <input
                className="wallet-field"
                inputMode="decimal"
                placeholder="0.00"
                value={amount}
                onChange={(event) => {
                  setAmount(event.target.value);
                  setWithdrawalPreviewed(false);
                }}
              />
            </label>
            <button
              type="submit"
              className="wallet-primary wallet-full"
              disabled={!canWithdraw}
            >
              预览提现申请
            </button>
            {withdrawalPreviewed && (
              <p className="preview-dialog-meta" role="status">
                已预览 {displayAmount(amount.trim(), hidden)} 的演示申请。
              </p>
            )}
          </form>
        </PreviewDialog>
      )}
    </div>
  );
}
