import React, { useState } from "react";
import {
  ArrowDownToLine,
  Check,
  ChevronRight,
  Copy,
  ExternalLink,
  Eye,
  EyeOff,
  PanelLeft,
  ReceiptText,
  Share2,
  Users,
  Wallet,
} from "lucide-react";
import {
  agent,
  activity,
  balance,
  earned,
  frozen,
  withdrawn,
  money,
  myShare,
  orderTime,
  teamMembers,
} from "./demo";
import { Amount, Demo, Dialog, Logo } from "./shared";
import { useLanguage, LanguageButton } from "./language";
import { Tabs, agentTabs } from "./navigation";

const isTeam = (order) => order.mentor === agent;
const rate = (order) => (isTeam(order) ? 21 : order.mentor ? 49 : 70);
const teamOrders = activity.filter(isTeam);
const members = teamMembers(agent);
const teamEarnings = teamOrders.reduce(
  (total, order) => total + myShare(order),
  0,
);
const referralCode = "FOLIO-LC";
const eventTitle = (order) =>
  order.entryType === "refund"
    ? "退款冲正"
    : isTeam(order)
      ? "团队出单奖励"
      : "自己出单";
const signedShare = (order) =>
  (order.entryType === "refund" ? "−¥" : "+¥") +
  money(Math.abs(myShare(order)));

function Feed({ rows, open, hidden }) {
  const { t } = useLanguage();
  return rows.map((order) => (
    <button
      key={order.eventId}
      className="feed-row"
      onClick={() => open(order)}
    >
      <span className={"sicon " + (isTeam(order) ? "violet" : "mint")}>
        {isTeam(order) ? <Users /> : <ReceiptText />}
      </span>
      <span>
        <b>{t(eventTitle(order))}</b>
        <small>
          {rate(order)}% · {orderTime(order)}
        </small>
      </span>
      <strong className={order.entryType === "refund" ? "negative" : ""}>
        {hidden ? "••••••" : signedShare(order)}
      </strong>
    </button>
  ));
}
function Progress() {
  const { t } = useLanguage();
  return (
    <section className="agent-page">
      <h1>{t("进展")}</h1>
      <div className="progress-metric">
        <span>{t("本月累计分成")}</span>
        <Amount cents={earned} />
        <div className="contrib-bar">
          <i style={{ width: (100 * teamEarnings) / earned + "%" }} />
        </div>
        <div className="metric-pair">
          <span>
            {t("本人收益")}
            <b>¥{money(earned - teamEarnings)}</b>
          </span>
          <span>
            {t("团队奖励")}
            <b>¥{money(teamEarnings)}</b>
          </span>
        </div>
      </div>
      <div className="section-head">
        <h2>{t("直属团队")}</h2>
        <span>{members.length}</span>
      </div>
      {members.map((name) => {
        const rows = teamOrders.filter((o) => o.seller === name);
        return (
          <div className="member" key={name}>
            <span>
              <b>{t(name)}</b>
              <small>
                {t("出单笔数")} ·{" "}
                {
                  rows.filter((order) => order.entryType === "commission")
                    .length
                }
              </small>
            </span>
            <span>
              {t("贡献佣金")}
              <b>
                ¥
                {money(
                  rows.reduce((total, order) => total + myShare(order), 0),
                )}
              </b>
            </span>
          </div>
        );
      })}
    </section>
  );
}
function AgentLedger({ open, hidden }) {
  const { t } = useLanguage(),
    [filter, setFilter] = useState("全部"),
    [limit, setLimit] = useState(15);
  const rows = activity.filter(
    (o) =>
      filter === "全部" || (filter === "团队奖励" ? isTeam(o) : !isTeam(o)),
  );
  return (
    <section className="agent-page">
      <h1>{t("佣金明细")}</h1>
      <div role="group" aria-label={t("按来源筛选")} className="filters">
        {["全部", "本人出单", "团队奖励"].map((label) => (
          <button
            key={label}
            aria-pressed={filter === label}
            onClick={() => {
              setFilter(label);
              setLimit(15);
            }}
          >
            {t(label)}
          </button>
        ))}
      </div>
      <Feed rows={rows.slice(0, limit)} open={open} hidden={hidden} />
      {rows.length > limit && (
        <button className="sub-button" onClick={() => setLimit(limit + 15)}>
          {t("查看更多")}
        </button>
      )}
    </section>
  );
}
function Referral() {
  const { t } = useLanguage(),
    [notice, setNotice] = useState("");
  const link = location.href.split("#")[0] + "#wallet";
  async function copy() {
    try {
      await navigator.clipboard.writeText(referralCode + " " + link);
      setNotice("已复制");
    } catch {
      setNotice("复制失败，请手动复制。");
    }
  }
  return (
    <>
      <p className="muted">{t("你的演示邀请码")}</p>
      <p className="invite">{referralCode}</p>
      <label className="share-field">
        {t("钱包预览链接")}
        <input value={link} readOnly onFocus={(e) => e.target.select()} />
      </label>
      <button className="primary wide" onClick={copy}>
        {notice === "已复制" ? <Check /> : <Copy />}
        {t(notice === "已复制" ? notice : "复制邀请码与链接")}
      </button>
      {notice && (
        <p className="muted" role="status">
          {t(notice)}
        </p>
      )}
    </>
  );
}
function Withdrawal({ available, onConfirm, close }) {
  const { t } = useLanguage(),
    [input, setInput] = useState(""),
    [confirmed, setConfirmed] = useState(false);
  const cents = Math.round(Number(input) * 100),
    valid =
      /^\d+(\.\d{1,2})?$/.test(input) &&
      Number.isSafeInteger(cents) &&
      cents > 0 &&
      cents <= available;
  return confirmed ? (
    <>
      <p className="modal-balance">¥{money(cents)}</p>
      <p className="muted">
        {t("演示申请已记录，本次预览中该金额已转入待处理。")}
      </p>
      <button className="primary wide" onClick={close}>
        {t("完成")}
      </button>
    </>
  ) : (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (valid) {
          onConfirm(cents);
          setConfirmed(true);
        }
      }}
    >
      <p className="muted">
        {t("可提现")} ¥{money(available)} · {t("仅在本次预览模拟。")}
      </p>
      <label className="share-field">
        {t("提现金额（元）")}
        <input
          autoComplete="off"
          inputMode="decimal"
          placeholder="0.00"
          value={input}
          onChange={(e) => setInput(e.target.value)}
        />
      </label>
      {input && !valid && (
        <p role="alert">{t("请输入可提现范围内的金额，最多两位小数。")}</p>
      )}
      <button className="primary wide" disabled={!valid}>
        {t("确认模拟提现")}
      </button>
    </form>
  );
}
function Profile({ show }) {
  const { t } = useLanguage();
  return (
    <section className="agent-page">
      <h1>{t("我的")}</h1>
      <div className="profile-box">
        <h2 className="referral-heading">
          <Share2 size={20} />
          {t("专属推广")}
        </h2>
        <Referral />
      </div>
      <button className="settings-row" onClick={() => show("佣金账户")}>
        <Wallet size={18} />
        {t("账户详情")}
        <ChevronRight size={16} />
      </button>
      <a className="settings-row" href="#admin">
        <PanelLeft size={18} />
        {t("老板端总览")}
        <ChevronRight size={16} />
      </a>
      <a
        className="settings-row"
        href="https://agent-commission-showcase.perky-cocoa-2053.chatgpt.site/agent/"
        target="_blank"
        rel="noreferrer"
      >
        <ExternalLink size={18} />
        {t("对照旧版")}
        <ChevronRight size={16} />
      </a>
    </section>
  );
}
export function AgentPortal({ route }) {
  const { t } = useLanguage(),
    [hidden, hide] = useState(false),
    [sheet, setSheet] = useState(null),
    [spent, spend] = useState(0);
  const available = balance - spent,
    modal = sheet?.route === route ? sheet : null;
  const show = (title, order = null) => setSheet({ route, title, order });
  const close = () => setSheet(null),
    open = (o) => show(o.entryType === "refund" ? "退款冲正" : "单笔入账", o);
  React.useEffect(() => setSheet(null), [route]);
  return (
    <div className="wallet-stage">
      <main className="wallet-shell">
        <header className="wallet-header">
          <span className="person">
            <span className="avatar agent">{t("林")}</span>
            <span>
              <b>{t(agent)}</b>
              <small>{t("认证合伙人")}</small>
            </span>
          </span>
          <div className="header-actions">
            <Demo />
            <LanguageButton />
          </div>
        </header>
        {route === "wallet" && (
          <>
            <section className="wallet-hero">
              <div className="available-label">
                {t("可提现佣金")}
                <button
                  className="icon"
                  onClick={() => hide(!hidden)}
                  aria-label={t(hidden ? "显示余额" : "隐藏余额")}
                >
                  {hidden ? <EyeOff size={17} /> : <Eye size={17} />}
                </button>
              </div>
              {hidden ? (
                <strong className="masked">••••••</strong>
              ) : (
                <Amount cents={available} />
              )}
              <div className="wallet-actions">
                <button className="primary" onClick={() => show("申请提现")}>
                  <ArrowDownToLine />
                  {t("申请提现")}
                </button>
                <button className="secondary" onClick={() => show("快捷分享")}>
                  <Share2 />
                  {t("快捷分享")}
                </button>
              </div>
            </section>
            <button className="account-card" onClick={() => show("佣金账户")}>
              <div className="art" aria-hidden="true">
                {[1, 2, 3, 4, 5, 6].map((i) => (
                  <i key={i} />
                ))}
              </div>
              <div className="card-top">
                <Logo />
                <span>{t("人民币")}</span>
              </div>
              <div className="card-balances">
                <span>
                  {t("冻结与待处理")}{" "}
                  <b>{hidden ? "••••" : "¥" + money(frozen + spent)}</b>
                </span>
                <span>
                  {t("最近变动")}{" "}
                  <b>{hidden ? "••••" : signedShare(activity[0])}</b>
                </span>
              </div>
              <div className="card-foot">
                <span>
                  <small>{t("佣金账户")}</small>
                  <b>
                    {t(agent)} <em> / </em> {t("主账户")}
                  </b>
                </span>
                <span className="round">
                  <ChevronRight size={18} />
                </span>
              </div>
            </button>
            <section className="wallet-activity">
              <div className="section-head">
                <h2>{t("最近入账")}</h2>
                <a className="soft-link" href="#ledger">
                  {t("查看全部")}
                  <ChevronRight size={14} />
                </a>
              </div>
              <Feed rows={activity.slice(0, 2)} open={open} hidden={hidden} />
            </section>
          </>
        )}
        {route === "progress" && <Progress />}
        {route === "ledger" && <AgentLedger open={open} hidden={hidden} />}{" "}
        {route === "profile" && <Profile show={show} />}
        <Tabs items={agentTabs} route={route} />
        {modal && (
          <Dialog title={t(modal.title)} close={close}>
            {modal.order && (
              <>
                <p
                  className={
                    modal.order.entryType === "refund"
                      ? "modal-balance negative"
                      : "modal-balance positive"
                  }
                >
                  {hidden ? "••••••" : signedShare(modal.order)}
                </p>
                <dl>
                  <dt>{t("订单号")}</dt>
                  <dd>{modal.order.id}</dd>
                  <dt>{t("分润来源")}</dt>
                  <dd>
                    {t(isTeam(modal.order) ? "团队奖励" : "本人出单")} ·{" "}
                    {rate(modal.order)}%
                  </dd>
                  <dt>{t("结算时间")}</dt>
                  <dd>{orderTime(modal.order)}</dd>
                </dl>
              </>
            )}
            {modal.title === "佣金账户" && (
              <dl>
                {[
                  ["累计入账", earned],
                  ["已提现", withdrawn],
                  ["冻结与待处理", frozen + spent],
                  ["可提现", available],
                ].map(([label, value]) => (
                  <React.Fragment key={label}>
                    <dt>{t(label)}</dt>
                    <dd>{hidden ? "••••••" : "¥" + money(value)}</dd>
                  </React.Fragment>
                ))}
              </dl>
            )}
            {modal.title === "快捷分享" && <Referral />}
            {modal.title === "申请提现" && (
              <Withdrawal
                available={available}
                onConfirm={(cents) => spend((prev) => prev + cents)}
                close={close}
              />
            )}
          </Dialog>
        )}
      </main>
    </div>
  );
}
