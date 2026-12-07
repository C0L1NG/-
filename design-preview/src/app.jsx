import React, { useEffect, useId, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  ArrowLeft,
  ArrowUpRight,
  CalendarDays,
  ChevronDown,
  ChevronRight,
  CircleDollarSign,
  ExternalLink,
  Grid2X2,
  Layers3,
  Network,
  PanelLeft,
  ReceiptText,
  Search,
  Smartphone,
  Users,
  Wallet,
} from "lucide-react";
import {
  orders,
  postedOrders,
  dailyPlatformNet,
  sum,
  money,
  orderTime,
  teamMembers,
  teamPlatformContribution,
} from "./demo.js";
import { LanguageProvider, LanguageButton, useLanguage } from "./language";
import { Tabs, agentTabs, ownerTabs } from "./navigation";
import { AgentPortal } from "./wallet";
import "./style.css";
const oldSite =
  "https://agent-commission-showcase.perky-cocoa-2053.chatgpt.site/";
const chartColor = ["var(--blue)", "var(--violet)", "var(--amber)"];
const roles = ["平台留存", "出单代理", "直属导师"];
const keys = ["platform", "direct", "reward"];
import { Logo, Demo, Amount } from "./shared";
function Trend({ values }) {
  const { t } = useLanguage();
  const [active, setActive] = useState(null), id = useId();
  const days = values.length;
  const min = Math.floor(Math.min(0, ...values) / 100000) * 100000;
  const max = Math.max(100000, Math.ceil(Math.max(...values) / 100000) * 100000);
  const y = (value) => 135 - ((value - min) * 120) / (max - min);
  const zero = y(0);
  const points = values.map((v, i) => [
    (i * 600) / (days - 1),
    y(v),
  ]);
  const line = points.map((p) => p.join(",")).join(" "),
    selected = active === null ? days - 1 : Math.min(active, days - 1);
  return (
    <div className="chart">
      <div className="chart-caption">
        <span>
          <i className="dot" />
          {t("每日净收益")}
        </span>
        <span>
          11/{String(31 - days + selected).padStart(2, "0")}　¥
          {money(values[selected])}
        </span>
      </div>
      <div
        className="plot"
        role="slider"
        aria-label={t("查看每日净收益")}
        aria-valuemin={31 - days}
        aria-valuemax={30}
        aria-valuenow={31 - days + selected}
        aria-valuetext={
          "11/" + (31 - days + selected) + " · ¥" + money(values[selected])
        }
        tabIndex={0}
        onKeyDown={(e) => {
          if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) {
            e.preventDefault();
            setActive(
              e.key === "Home"
                ? 0
                : e.key === "End"
                  ? days - 1
                  : Math.max(
                      0,
                      Math.min(
                        days - 1,
                        selected + (e.key === "ArrowRight" ? 1 : -1),
                      ),
                    ),
            );
          }
        }}
        onPointerMove={(e) => {
          const box = e.currentTarget.getBoundingClientRect();
          setActive(
            Math.max(
              0,
              Math.min(
                days - 1,
                Math.round(((e.clientX - box.left) / box.width) * (days - 1)),
              ),
            ),
          );
        }}
        onPointerLeave={() => setActive(null)}
      >
        <svg
          viewBox="0 0 600 145"
          preserveAspectRatio="none"
          aria-hidden="true"
        >
          <defs>
            <linearGradient id={id} x1="0" x2="0" y1="0" y2="1">
              <stop stopColor="var(--teal)" stopOpacity=".21" />
              <stop offset="1" stopColor="var(--teal)" stopOpacity="0" />
            </linearGradient>
          </defs>
          {[15, 55, 95, 135].map((y) => (
            <line
              key={y}
              x1="0"
              x2="600"
              y1={y}
              y2={y}
              stroke="var(--line)"
              strokeDasharray="3 6"
            />
          ))}
          <polygon
            points={`0,${zero} ${line} 600,${zero}`}
            fill={"url(#" + id + ")"}
          />
          <polyline
            points={line}
            fill="none"
            stroke="var(--teal)"
            strokeLinejoin="round"
            strokeWidth="2.4"
            vectorEffect="non-scaling-stroke"
          />
          <line
            x1={points[selected][0]}
            x2={points[selected][0]}
            y1={points[selected][1]}
            y2="140"
            stroke="var(--soft)"
            strokeDasharray="3 4"
          />
        </svg>
        <i
          className="cursor"
          style={{
            left: (selected / (days - 1)) * 100 + "%",
            top: (points[selected][1] / 145) * 100 + "%",
          }}
        />
      </div>
      <div className="axis">
        {[0, 0.33, 0.67, 1].map((f) => (
          <span key={f}>
            11/{String(31 - days + Math.round((days - 1) * f)).padStart(2, "0")}
          </span>
        ))}
      </div>
    </div>
  );
}
function Allocation({ rows }) {
  const { t } = useLanguage();
  const total = sum(rows, "profit");
  const amounts = keys.map((key) => sum(rows, key));
  const p = amounts.map((amount) => (total ? (100 * amount) / total : 0));
  return (
    <section className="panel allocation">
      <h2>{t("利润池分配")}</h2>
      <div
        className="ring"
        style={{
          background:
            "conic-gradient(from -90deg," +
            chartColor[0] +
            " 0 " +
            p[0] +
            "%," +
            chartColor[1] +
            " " +
            p[0] +
            "% " +
            (p[0] + p[1]) +
            "%," +
            chartColor[2] +
            " 0 100%)",
        }}
      >
        <div>
          <span>{t("可分配利润")}</span>
          <b>¥{money(total)}</b>
        </div>
      </div>
      <div className="legend">
        {roles.map((role, i) => (
          <div key={role}>
            <span>
              <i style={{ background: chartColor[i] }} />
              {t(role)}
            </span>
            <b>
              ¥{money(amounts[i])} <span>{p[i].toFixed(1)}%</span>
            </b>
          </div>
        ))}
      </div>
    </section>
  );
}
function Split({ order: o }) {
  const { t } = useLanguage();
  return (
    <div className="split">
      {roles.slice(0, o.mentor ? 3 : 2).map((name, i) => (
        <div key={name}>
          <span>
            <i style={{ background: chartColor[i] }} />
            {t(name)} · {[30, o.mentor ? 49 : 70, 21][i]}%
          </span>
          <b>¥{money(o[keys[i]])}</b>
          {o.reversed && (
            <small>
              {t("退款冲正")} −¥{money(o[keys[i]])} · {t("净额")} ¥0.00
            </small>
          )}
          <small>{t(["平台", o.seller, o.mentor][i])}</small>
        </div>
      ))}
    </div>
  );
}
function Ledger({ rows, full = false }) {
  const { t } = useLanguage();
  const [expanded, setExpanded] = useState(null),
    [filter, setFilter] = useState("全部"),
    [query, setQuery] = useState(""),
    [limit, setLimit] = useState(12);
  const data = rows.filter(
    (o) =>
      (filter === "全部" || (filter === "两级分润" ? !!o.mentor : !o.mentor)) &&
      [o.id, o.seller, o.mentor]
        .filter(Boolean)
        .flatMap((value) => [value, t(value)])
        .join(" ")
        .toLowerCase()
        .includes(query.toLowerCase()),
  );
  return (
    <section className="panel ledger">
      <div className="section-head">
        <div>
          <h2>{t("分润流水")}</h2>
        </div>
        {!full && (
          <a className="soft-link" href="#audit">
            {t("全部流水")} <ChevronRight size={15} />
          </a>
        )}
      </div>
      {full && (
        <div className="tools">
          <label>
            <Search size={16} />
            <input
              aria-label={t("搜索订单或代理商")}
              placeholder={t("搜索订单或代理商")}
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setLimit(12);
              }}
            />
          </label>
          <select
            aria-label={t("分润类型")}
            value={filter}
            onChange={(e) => {
              setFilter(e.target.value);
              setLimit(12);
            }}
          >
            {["全部", "两级分润", "直推独享"].map((x) => (
              <option key={x} value={x}>
                {t(x)}
              </option>
            ))}
          </select>
        </div>
      )}
      <div className="row-head">
        <span>{t("订单 / 类型")}</span>
        <span>{t("出单代理")}</span>
        <span>{t("利润池")}</span>
        <span>{t("平台留存")}</span>
        <span />
      </div>
      {data.slice(0, full ? limit : 4).map((o) => (
        <React.Fragment key={o.id}>
          <button
            className="ledger-row"
            aria-expanded={expanded === o.id}
            onClick={() => setExpanded(expanded === o.id ? null : o.id)}
          >
            <span className="order-cell">
              <span className={"sicon " + (o.mentor ? "violet" : "mint")}>
                {o.mentor ? <Network /> : <ReceiptText />}
              </span>
              <span>
                <b>{o.id}</b>
                <small>
                  {t(
                    o.reversed ? "已冲正" : o.mentor ? "两级分润" : "直推独享",
                  )}{" "}
                  · {orderTime(o)}
                </small>
              </span>
            </span>
            <span>{t(o.seller)}</span>
            <span>¥{money(o.profit)}</span>
            <b className="positive">
              {o.reversed ? "¥0.00" : "+¥" + money(o.platform)}
            </b>
            <ChevronDown
              size={16}
              className={expanded === o.id ? "turned" : ""}
            />
          </button>
          {expanded === o.id && <Split order={o} />}
        </React.Fragment>
      ))}
      {!data.length && <p className="muted">{t("没有匹配的订单。")}</p>}
      {full && data.length > limit && (
        <button className="sub-button" onClick={() => setLimit(limit + 20)}>
          {t("查看更多")}
        </button>
      )}
    </section>
  );
}
function Admin({ route }) {
  const { t, lang } = useLanguage();
  const audit = route === "audit",
    team = route === "team",
    heading = team ? "团队网络" : audit ? "流水审计" : "资金总览";
  const [days, setDays] = useState(30);
  const rows = orders.filter((o) => o.day > 30 - days),
    posted = postedOrders.filter((o) => o.day > 30 - days),
    trend = dailyPlatformNet(orders, 31 - days, days),
    net = trend.reduce((total, value) => total + value, 0),
    agents = new Set(rows.map((o) => o.seller)).size;
  return (
    <div className="shell">
      <aside>
        <Logo />
        <div className="workspace">
          <span className="ws-icon">
            <Layers3 size={17} />
          </span>
          <div>
            <b>{t("分润工作台")}</b>
            <small>{t("老板管理端")}</small>
          </div>
        </div>
        <nav>
          <a href="#admin" className={route === "admin" ? "selected" : ""}>
            <Grid2X2 />
            {t("资金总览")}
          </a>
          <a href="#team" className={team ? "selected" : ""}>
            <Network />
            {t("团队网络")}
          </a>
          <a href="#audit" className={audit ? "selected" : ""}>
            <ReceiptText />
            {t("流水审计")}
          </a>
        </nav>
        <div className="side-bottom">
          <a href="#wallet">
            <Smartphone />
            {t("代理端预览")}
            <ArrowUpRight size={14} />
          </a>
          <a href={oldSite + "admin/pc/"} target="_blank" rel="noreferrer">
            <ExternalLink />
            {t("对照旧版")}
          </a>
          <div className="user">
            <span className="avatar">{t("陈")}</span>
            <div>
              <b>{t("陈屿")}</b>
              <small>{t("工作台所有者")}</small>
            </div>
          </div>
        </div>
      </aside>
      <main>
        <header className="top">
          <span>
            <PanelLeft size={17} /> {t("工作台")} <i>/</i> <b>{t(heading)}</b>
          </span>
          <div>
            <LanguageButton />
            <Demo />
            <a className="mobile-switch" href="#wallet">
              <Smartphone size={16} />
              {t("代理端")}
            </a>
          </div>
        </header>
        <div className="content">
          <div className="heading">
            <div>
              <h1>{t(heading)}</h1>
            </div>
            <div className="period">
              <CalendarDays size={16} />
              <select
                aria-label={t("统计周期")}
                value={days}
                onChange={(e) => setDays(Number(e.target.value))}
              >
                <option value="30">{t("2026 年 11 月")}</option>
                <option value="7">{t("最近 7 天")}</option>
              </select>
              <ChevronDown size={13} />
            </div>
          </div>
          {route === "admin" && (
            <>
              <div className="hero-grid">
                <section className="panel hero">
                  <div className="hero-label">
                    <span className="mini-icon">
                      <Activity size={17} />
                    </span>
                    {t("平台净收益")}
                    <span className="rate">{t("固定 30%")}</span>
                  </div>
                  <Amount cents={net} />
                  <Trend key={days} values={trend} />
                </section>
                <Allocation rows={posted} />
              </div>
              <div className="stats">
                {[
                  [
                    CircleDollarSign,
                    "全网成交额",
                    "¥" + money(sum(posted, "gmv")),
                  ],
                  [
                    Wallet,
                    "代理佣金支出",
                    "¥" + money(sum(posted, "direct") + sum(posted, "reward")),
                  ],
                  [
                    Users,
                    "活跃出单代理",
                    lang === "zh" ? agents + " 人" : String(agents),
                  ],
                ].map(([Icon, title, value]) => (
                  <div className="stat" key={title}>
                    <span className="stat-label">
                      <Icon size={16} />
                      {t(title)}
                    </span>
                    <strong>{value}</strong>
                  </div>
                ))}
              </div>
            </>
          )}
          {team ? (
            <OwnerTeam rows={posted} />
          ) : (
            <Ledger key={String(audit) + days} full={audit} rows={rows} />
          )}
          {audit && (
            <a className="soft-link back" href="#admin">
              <ArrowLeft size={15} />
              {t("返回总览")}
            </a>
          )}
        </div>
      </main>
      <Tabs owner route={route} items={ownerTabs} />
    </div>
  );
}
function OwnerTeam({ rows }) {
  const { t } = useLanguage();
  const mentors = teamMembers(null).sort(
    (a, b) =>
      teamPlatformContribution(b, rows) - teamPlatformContribution(a, rows),
  );
  return (
    <section className="panel team-panel">
      <h2>{t("团队业绩")}</h2>
      {mentors.map((name) => {
        const team = rows.filter((o) => o.mentor === name);
        const members = teamMembers(name);
        return (
          <details key={name}>
            <summary>
              <span>
                <b>{t(name)}</b>
                <small>
                  {t("团队成员")} · {members.length}
                </small>
              </span>
              <span>
                {t("平台留存")}
                <b>¥{money(teamPlatformContribution(name, rows))}</b>
              </span>
              <ChevronDown size={16} />
            </summary>
            {!members.length && <p className="muted">{t("还没有直属伙伴")}</p>}
            {members.map((n) => (
              <div className="member" key={n}>
                <span>{t(n)}</span>
                <small>
                  {t("订单")} · {team.filter((o) => o.seller === n).length}
                </small>
              </div>
            ))}
          </details>
        );
      })}
    </section>
  );
}
function readRoute() {
  const id = location.hash.slice(1);
  return [...agentTabs, ...ownerTabs].some(([route]) => route === id)
    ? id
    : matchMedia("(max-width:600px)").matches
      ? "wallet"
      : "admin";
}
function App() {
  const [page, setPage] = useState(readRoute);
  useEffect(() => {
    const change = () => {
      setPage(readRoute());
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  return agentTabs.some(([id]) => id === page) ? (
    <AgentPortal route={page} />
  ) : (
    <Admin route={page} />
  );
}
createRoot(document.getElementById("root")).render(
  <LanguageProvider>
    <App />
  </LanguageProvider>,
);
