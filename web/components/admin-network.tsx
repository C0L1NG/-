"use client";
import { useWorkspaceLanguage } from "@/lib/workspace-language";

import { useEffect, useState } from "react";
import { ChevronDown, Search, UsersRound } from "lucide-react";
import { Sheet } from "./agent-ui";
import { adminGet } from "@/lib/admin-api";
import type {
  NetworkDetailNode,
  NetworkDetailPage,
  NetworkNode,
} from "@/lib/api-contract.generated";
import { demoNetworkNodes } from "@/lib/admin-demo-data";
import { formatMoney } from "@/lib/money";

const card =
  "rounded-[19px] shadow-[var(--panel-shadow)] border border-[var(--console-line)] bg-[var(--console-surface)]";
const control =
  "rounded-full border border-[var(--console-line)] px-4 py-2 text-sm text-[var(--console-text)] disabled:opacity-30";
type SelectedNode = NetworkNode &
  Partial<Pick<NetworkDetailNode, "walletAvailable">>;

function Children({
  node,
  period,
  demo,
  refreshKey,
  onSelect,
}: {
  node: NetworkNode;
  period: string;
  demo: boolean;
  refreshKey: number;
  onSelect: (node: SelectedNode) => void;
}) {
  const { t } = useWorkspaceLanguage();
  const [page, setPage] = useState(1);
  const [data, setData] = useState<NetworkDetailPage | null>(null);
  const [loading, setLoading] = useState(!demo);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (demo) return;
    const controller = new AbortController();
    setLoading(true);
    setError("");
    adminGet<NetworkDetailPage>(
      `/api/admin/team-network/details?period=${period}&parentId=${node.id}&page=${page}&pageSize=20`,
      controller.signal,
    )
      .then((result) => {
        if (!controller.signal.aborted) {
          setData(result);
          if (page > Math.max(1, result.totalPages))
            setPage(Math.max(1, result.totalPages));
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setError("二级团队暂时不可用");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [node.id, period, page, demo, retry, refreshKey]);
  const items = demo
    ? node.children.map((child) => ({
        ...child,
        teamGmv: child.ownGmv,
        teamPlatformContribution: child.platformContribution,
      }))
    : (data?.items ?? []);
  return (
    <div className="border-t border-[var(--console-line)] px-5 py-5">
      <p className="mb-4 text-xs text-[var(--console-muted)]">
        {t("直属二级 · 21% 奖励仅流向该导师")}
      </p>
      {error && (
        <button className={control} onClick={() => setRetry((x) => x + 1)}>
          {t(error)} {t("· 重试")}
        </button>
      )}
      {loading && !data ? (
        <p className="text-sm text-[var(--console-muted)]">
          {t("正在加载团队…")}
        </p>
      ) : (
        <div className="ml-3 space-y-2 border-l border-[var(--console-line)] pl-4">
          {items.map((child) => (
            <div
              key={child.id}
              className="flex flex-wrap items-center gap-3 rounded-lg bg-[var(--console-bg)] p-4"
            >
              <span className="flex h-9 w-9 items-center justify-center rounded-full bg-[var(--console-raised)] text-xs">
                {child.displayName.slice(0, 2)}
              </span>
              <button
                type="button"
                className="min-h-11 min-w-0 flex-1 text-left hover:underline"
                onClick={() => onSelect(child)}
              >
                <strong className="block text-sm">
                  {child.displayName === "未命名代理"
                    ? t("未命名代理")
                    : child.displayName}
                </strong>
                <span className="mt-1 block text-xs text-[var(--console-muted)]">
                  {child.ownOrderCount} {t("笔 · GMV ¥")}
                  {formatMoney(child.ownGmv)}
                </span>
              </button>
              <span className="text-right text-xs text-[var(--console-muted)]">
                {t("导师奖励")}
                <strong className="mt-1 block font-mono text-sm text-[var(--positive)]">
                  ¥{formatMoney(child.mentorPaidUp)}
                </strong>
              </span>
            </div>
          ))}
          {!items.length && (
            <p className="text-sm text-[var(--console-muted)]">
              {t("暂无直属成员")}
            </p>
          )}
        </div>
      )}
      {!demo && ((data?.totalPages ?? 0) > 1 || page > 1) && (
        <div className="mt-4 flex items-center justify-end gap-3">
          <button
            className={control}
            disabled={loading || page === 1}
            onClick={() => setPage((x) => x - 1)}
          >
            {t("上一页")}
          </button>
          <span className="font-mono text-xs">
            {page}/{data?.totalPages}
          </span>
          <button
            className={control}
            disabled={loading || page >= (data?.totalPages ?? 1)}
            onClick={() => setPage((x) => x + 1)}
          >
            {t("下一页")}
          </button>
        </div>
      )}
    </div>
  );
}

export function AdminNetwork({
  demo = false,
  period = "month",
  mobile = false,
  refreshKey = 0,
}: {
  demo?: boolean;
  period?: "all" | "month";
  mobile?: boolean;
  refreshKey?: number;
}) {
  const { t } = useWorkspaceLanguage();
  const [data, setData] = useState<NetworkDetailPage | null>(null);
  const [page, setPage] = useState(1),
    [query, setQuery] = useState(""),
    [search, setSearch] = useState("");
  const [open, setOpen] = useState<string | null>(null),
    [selected, setSelected] = useState<SelectedNode | null>(null);
  const [loading, setLoading] = useState(!demo),
    [error, setError] = useState(""),
    [retry, setRetry] = useState(0);
  useEffect(() => {
    const timer = setTimeout(() => {
      setSearch(query.trim());
      setPage(1);
    }, 250);
    return () => clearTimeout(timer);
  }, [query]);
  useEffect(() => {
    setPage(1);
    setOpen(null);
    setSelected(null);
  }, [period]);
  useEffect(() => {
    if (demo) return;
    const controller = new AbortController();
    setLoading(true);
    setError("");
    const params = new URLSearchParams({
      period,
      page: String(page),
      pageSize: "20",
      q: search,
    });
    adminGet<NetworkDetailPage>(
      "/api/admin/team-network/details?" + params,
      controller.signal,
    )
      .then((result) => {
        if (!controller.signal.aborted) {
          setData(result);
          if (page > Math.max(1, result.totalPages))
            setPage(Math.max(1, result.totalPages));
          setSelected((previous) =>
            previous
              ? (result.items.find((item) => item.id === previous.id) ??
                previous)
              : null,
          );
        }
      })
      .catch(() => {
        if (!controller.signal.aborted)
          setError("团队网络暂时不可用，请检查登录或重试");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [demo, period, page, search, retry, refreshKey]);
  const nodes = demo
    ? demoNetworkNodes(period).filter(
        (x) =>
          !search ||
          x.displayName.includes(search) ||
          (x.referralCode ?? "").includes(search),
      )
    : (data?.items ?? []);
  return (
    <section className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="mt-2 text-xl font-semibold">{t("代理网络")}</h2>
          <p className="mt-2 text-sm text-[var(--console-muted)]">
            {period === "month" ? t("本月 · UTC") : t("全周期")}{" "}
            {t("· 按平台贡献排序")}
            <br />
            {t("团队业绩按出单时归属统计，退款冲减原团队。")}
          </p>
        </div>
        <label className="flex items-center gap-2 rounded-2xl min-h-11 border border-[var(--console-line)] bg-[var(--console-surface)] px-4 py-2 max-sm:w-full">
          <Search size={16} className="text-[var(--console-muted)]" />
          <input
            aria-label={t("搜索一级代理")}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t("昵称或邀请码")}
            maxLength={80}
            className="w-40 max-sm:flex-1 bg-transparent text-sm outline-none"
          />
        </label>
      </div>
      {!demo &&
        !query.trim() &&
        !search &&
        !loading &&
        !error &&
        data?.independentGmv != null &&
        (data.independentGmv !== "0.00" ||
          data.independentPlatformContribution !== "0.00") && (
          <div className={card + " p-4 text-sm"}>
            <strong>{t("绑定前独立业绩")}</strong>
            <p className="mt-1 font-mono">
              GMV ¥{formatMoney(data.independentGmv)} · {t("平台贡献")} ¥
              {formatMoney(data.independentPlatformContribution)}
            </p>
            <p className="mt-1 text-xs text-[var(--console-muted)]">
              {t("按订单创建时归属统计，独立业绩不计入现有导师团队。")}
            </p>
          </div>
        )}
      {error && (
        <div
          role="alert"
          className={card + " p-6 text-sm text-[var(--console-muted)]"}
        >
          {t(error)}
          <button
            className={control + " ml-4"}
            onClick={() => setRetry((x) => x + 1)}
          >
            {t("重试")}
          </button>
          <a href="/login/" className="ml-4 text-[var(--positive)]">
            {t("登录")}
          </a>
        </div>
      )}
      {loading && !data ? (
        <div
          className={
            card + " animate-pulse p-12 text-sm text-[var(--console-muted)]"
          }
        >
          {t("正在加载…")}
        </div>
      ) : (
        <div
          className={
            mobile
              ? "space-y-3"
              : "grid items-start gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(270px,1fr)]"
          }
        >
          <div className="space-y-3">
            {nodes.map((node, index) => (
              <article key={node.id} className={card}>
                <div className="p-5">
                  <div className="flex items-center gap-3">
                    <span className="flex h-11 w-11 items-center justify-center rounded-2xl bg-[var(--console-soft)] font-bold text-[var(--positive)]">
                      {node.displayName.slice(0, 2)}
                    </span>
                    <button
                      onClick={() => setSelected(node)}
                      aria-label={t("查看 {name} 的代理详情").replace(
                        "{name}",
                        () => node.displayName,
                      )}
                      className="min-w-0 flex-1 text-left"
                    >
                      <strong className="block truncate">
                        {node.displayName === "未命名代理"
                          ? t("未命名代理")
                          : node.displayName}
                      </strong>
                      <span className="mt-1 block font-mono text-xs text-[var(--console-muted)]">
                        {node.referralCode}
                      </span>
                    </button>
                    <span className="font-mono text-xs text-[var(--positive)]">
                      #{(page - 1) * 20 + index + 1}
                    </span>
                    <button
                      aria-expanded={open === node.id}
                      aria-label={t(
                        open === node.id
                          ? t("收起 {name} 的直属团队")
                          : t("展开 {name} 的直属团队"),
                      ).replace("{name}", () => node.displayName)}
                      disabled={!node.teamSize}
                      onClick={() =>
                        setOpen((x) => (x === node.id ? null : node.id))
                      }
                      className={control + " p-2"}
                    >
                      <ChevronDown
                        size={18}
                        className={open === node.id ? "rotate-180" : ""}
                      />
                    </button>
                  </div>
                  <div className="mt-4 grid grid-cols-[1.35fr_1.16fr_.73fr] gap-2 border-t border-[var(--console-line)] pt-4 text-xs text-[var(--console-muted)]">
                    <span>
                      {t("团队 GMV")}
                      <strong className="mt-2 block break-all font-sans tabular-nums tracking-tight text-sm text-[var(--console-text)]">
                        ¥{formatMoney(node.teamGmv)}
                      </strong>
                    </span>
                    <span>
                      {t("平台贡献")}
                      <strong className="mt-2 block break-all font-sans tabular-nums tracking-tight text-sm text-[var(--positive)]">
                        ¥{formatMoney(node.teamPlatformContribution)}
                      </strong>
                    </span>
                    <span>
                      {t("直属团队")}
                      <strong className="mt-2 block font-sans tabular-nums text-sm text-[var(--console-text)]">
                        {node.teamSize} {t("人")}
                      </strong>
                    </span>
                  </div>
                </div>
                {open === node.id && (
                  <Children
                    node={node}
                    period={period}
                    demo={demo}
                    refreshKey={refreshKey}
                    onSelect={setSelected}
                  />
                )}
              </article>
            ))}
            {!nodes.length && (
              <p className={card + " p-8 text-sm text-[var(--console-muted)]"}>
                {t("没有符合条件的一级代理")}
              </p>
            )}
          </div>
          {!mobile && (
            <aside className={card + " sticky top-28 p-6"}>
              <UsersRound className="text-[var(--positive)]" />
              <h3 className="mt-4 font-bold">
                {selected?.displayName === "未命名代理"
                  ? t("未命名代理")
                  : (selected?.displayName ?? t("代理透视"))}
              </h3>
              {selected ? (
                <>
                  <p className="mt-6 text-sm text-[var(--console-muted)]">
                    {t("钱包可用余额")}
                  </p>
                  <p className="mt-2 break-all font-mono text-3xl">
                    {selected.walletAvailable === false
                      ? t("钱包未建立")
                      : "¥" + formatMoney(selected.balance)}
                  </p>
                  <p className="mt-6 text-sm text-[var(--console-muted)]">
                    {t("历史净收益")}
                  </p>
                  <p className="mt-2 font-mono">
                    {selected.walletAvailable === false
                      ? "—"
                      : "¥" + formatMoney(selected.totalEarned)}
                  </p>
                  <p className="mt-6 text-sm text-[var(--console-muted)]">
                    {t("直属团队")} {selected.teamSize} {t("人 · 自身 GMV ¥")}
                    {formatMoney(selected.ownGmv)}
                  </p>
                </>
              ) : (
                <p className="mt-4 text-sm text-[var(--console-muted)]">
                  {t("点击代理昵称查看钱包与团队规模。")}
                </p>
              )}
            </aside>
          )}
        </div>
      )}
      {mobile && selected && (
        <Sheet
          title={selected.displayName + t(" · 代理详情")}
          onClose={() => setSelected(null)}
        >
          <dl className="space-y-5 text-sm">
            <div>
              <dt className="text-[var(--console-muted)]">
                {t("钱包可用余额")}
              </dt>
              <dd className="mt-2 break-all font-mono text-2xl">
                {selected.walletAvailable === false
                  ? t("钱包未建立")
                  : "¥" + formatMoney(selected.balance)}
              </dd>
            </div>
            <div>
              <dt className="text-[var(--console-muted)]">{t("历史净收益")}</dt>
              <dd className="mt-2 break-all font-mono">
                {selected.walletAvailable === false
                  ? "—"
                  : "¥" + formatMoney(selected.totalEarned)}
              </dd>
            </div>
            <div>
              <dt className="text-[var(--console-muted)]">{t("直属成员")}</dt>
              <dd className="mt-2 font-mono">
                {selected.teamSize} {t("人")}
              </dd>
            </div>
            <div>
              <dt className="text-[var(--console-muted)]">
                {t("团队 GMV ·")} {period === "month" ? t("本月") : t("全周期")}
              </dt>
              <dd className="mt-2 break-all font-mono">
                ¥{formatMoney(selected.teamGmv)}
              </dd>
            </div>
          </dl>
        </Sheet>
      )}
      {!demo && ((data?.totalPages ?? 0) > 1 || page > 1) && (
        <div className="flex items-center justify-between">
          <span className="text-xs text-[var(--console-muted)]">
            {t("共 {total} 位一级代理 · 第 {page} 页")
              .replace("{total}", String(data?.total ?? 0))
              .replace("{page}", String(page))}
          </span>
          <div className="flex gap-2">
            <button
              className={control}
              disabled={loading || page === 1}
              onClick={() => setPage((x) => x - 1)}
            >
              {t("上一页")}
            </button>
            <button
              className={control}
              disabled={loading || page >= (data?.totalPages ?? 1)}
              onClick={() => setPage((x) => x + 1)}
            >
              {t("下一页")}
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
