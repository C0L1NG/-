"""Real React/browser regression with controlled API faults; no real accounts or transfers."""

import argparse
import asyncio
import json
import os
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
from playwright.async_api import async_playwright, expect

ROOT = Path(__file__).resolve().parents[2]


def fixtures(node):
    source = """import { getDemoAgent } from './web/lib/demo-data.ts';
import { demoAdminOverview, demoAuditItems } from './web/lib/admin-demo-data.ts';
console.log(JSON.stringify({agent:getDemoAgent('first'),overview:demoAdminOverview,audit:demoAuditItems}));"""
    return json.loads(
        subprocess.check_output(
            [node, "--import", "tsx", "--input-type=module", "-e", source], cwd=ROOT, text=True
        )
    )


async def run(browser_name, output):
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node is required")
    data = fixtures(node)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile(mode="w+") as logs:
        server = subprocess.Popen(
            [
                node,
                str(ROOT / "web/node_modules/next/dist/bin/next"),
                "start",
                "-H",
                "127.0.0.1",
                "-p",
                str(port),
            ],
            cwd=ROOT / "web",
            stdout=logs,
            stderr=logs,
            env={**os.environ, "WEB_ORIGIN": base},
        )
        try:
            async with httpx.AsyncClient() as client:
                for _ in range(100):
                    try:
                        if (await client.get(base)).status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                    if server.poll() is not None:
                        raise RuntimeError("Next server exited")
                    await asyncio.sleep(0.1)
                else:
                    raise RuntimeError("Next startup timed out")
            state = {
                "referral_failure": True,
                "overview_failure": True,
                "mobile_overview_status": 200,
                "audit_queries": [],
                "changed": False,
                "withdrawals": [],
                "posts": 0,
                "intents": {},
                "activity_pages": [],
                "withdrawal_reads": 0,
                "review_status": "processing",
            }
            records = [
                {
                    **data["agent"]["ledger"][0],
                    "id": f"record-{i}",
                    "orderNo": f"QA-{i:04d}",
                    "commissionAmount": "10.00",
                }
                for i in range(1, 17)
            ]
            account_id = "11111111-1111-4111-8111-111111111111"
            state["owner"] = account_id
            release_post = asyncio.Event()
            release_post.set()
            started_post = asyncio.Event()
            wallet = {**data["agent"]["wallet"], "balance": "1000.00", "debtBalance": "0.00"}

            async def route_api(route):
                request = route.request
                url = urlsplit(request.url)
                path, params = url.path, parse_qs(url.query)
                value, status = {}, 200
                if path == "/api/agent/activity" and params.get("roleType"):
                    return await route.fulfill(status=503, json={"code": "ERROR"})
                if path == "/api/auth/web/exchange":
                    value = {"role": state["exchange_role"]}
                elif path == "/api/agent/overview":
                    value = data["agent"]["overview"]
                elif path == "/api/agent/referral":
                    value, status = (
                        ({"code": "TEST_FAILURE"}, 500)
                        if state["referral_failure"]
                        else (data["agent"]["referral"], 200)
                    )
                elif path == "/api/agent/activity":
                    page = int(params.get("page", ["1"])[0])
                    state["activity_pages"].append(page)
                    size = int(params.get("pageSize", ["8"])[0])
                    items = [dict(item) for item in records[(page - 1) * size : page * size]]
                    if state["changed"]:
                        for item in items:
                            if item["id"] == "record-9":
                                item["commissionAmount"] = "60.00"
                    value = {
                        "items": items,
                        "page": page,
                        "pageSize": size,
                        "total": 16,
                        "totalPages": (16 + size - 1) // size,
                    }
                elif path == "/api/agent/activity-summary":
                    value = {
                        "netEarnings": "160.00",
                        "ownEarnings": "160.00",
                        "teamEarnings": "0.00",
                    }
                elif path == "/api/admin/overview":
                    if state["overview_failure"]:
                        value, status = {"code": "TEST_FAILURE"}, 500
                    else:
                        status = state["mobile_overview_status"]
                        value = data["overview"] if status == 200 else {"code": "TEST_FAILURE"}
                elif path in {"/api/admin/commission-audit", "/api/admin/commission-audit/details"}:
                    state["audit_queries"].append(params)
                    page = int(params.get("page", ["1"])[0])
                    value = {
                        "items": data["audit"],
                        "page": page,
                        "pageSize": 8,
                        "total": 16,
                        "totalPages": 2,
                    }
                elif path == "/api/admin/team-network/details":
                    child = "parentId" in params
                    value = {
                        "items": [
                            {
                                "id": "child" if child else "mentor",
                                "displayName": "验收二级代理" if child else "验收一级代理",
                                "walletAvailable": True,
                                "balance": "345.67" if child else "901.23",
                                "totalEarned": "500.00",
                                "referralCode": None,
                                "teamGmv": "1000.00",
                                "teamPlatformContribution": "44.00",
                                "ownOrderCount": 1,
                                "ownGmv": "55.00",
                                "mentorPaidUp": "21.00",
                                "teamSize": 0 if child else 1,
                            }
                        ],
                        "page": 1,
                        "pageSize": 20,
                        "total": 1,
                        "totalPages": 1,
                    }
                elif path.endswith("/payout-accounts/pending"):
                    n = int(params.get("page", ["1"])[0])
                    total = state.get("pending_total", 21)
                    value = {
                        "items": [
                            {
                                "id": account_id,
                                "userId": "test-owner",
                                "label": "测试账户",
                                "provider": "bank",
                                "accountReference": "vault_testowner",
                                "verified": False,
                            }
                        ]
                        if (n == 1 or total == 21)
                        else [],
                        "total": total,
                        "page": n,
                        "pageSize": 20,
                    }
                elif path.endswith("/payout-accounts"):
                    value = {
                        "items": [
                            {
                                "id": state.get("bank", account_id),
                                "provider": "bank",
                                "verified": True,
                                "label": "测试收款账户",
                            }
                        ]
                    }
                elif path.endswith("/destination"):
                    assert request.post_data_json == {"expectedVersion": 1}
                    if state.get("blocked"):
                        status, value = 409, {"code": "PAYOUT_SUSPENDED"}
                    else:
                        value = {
                            "withdrawalId": account_id,
                            "version": 1,
                            "accountReference": "vault_demo_1234",
                        }
                elif path.startswith("/api/admin/withdrawals/") and path.endswith(
                    "/payout-review-details"
                ):
                    value = {
                        "ownerName": "验收收款人",
                        "accountLabel": "验收账户",
                        "accountReference": "••••1234",
                        "payoutBlocked": state.get("blocked", False),
                        "provider": "bank",
                        "amount": "10.00",
                        "frozenBalance": "10.00",
                        "debtBalance": "0.00",
                        "history": [],
                        "version": 0 if state["review_status"] == "paid" else 1,
                        "legacyRecord": state["review_status"] == "paid",
                        "movementMismatch": state.get("mismatch", False),
                        "channelEvidence": state.get("evidence", []),
                        "historyMismatch": False,
                        "payoutReference": "legacy-paid-0001"
                        if state["review_status"] == "paid"
                        else None,
                        "failureReference": None,
                        "rejectionReason": None,
                        "withdrawalId": account_id,
                        "status": state["review_status"],
                        "canReview": state["review_status"] in ("pending", "processing"),
                        "canTakeOver": state["review_status"] == "handoff",
                    }
                elif path.endswith("/evidence") and request.method == "POST":
                    state["evidence"] = [
                        {
                            **request.post_data_json,
                            "actorId": account_id,
                            "createdAt": "2026-12-01T10:00:00Z",
                        }
                    ]
                    value = {"id": account_id}
                elif path == "/api/admin/payment-events":
                    value = {
                        "items": [
                            {
                                "id": account_id,
                                "eventId": "incoming-refund",
                                "provider": "test",
                                "eventType": "refunded",
                                "orderId": "notified-order",
                                "createdAt": "2026-12-01T10:00:00Z",
                                "status": "processed" if state.get("resolved") else "failed",
                                "lastError": None
                                if state.get("resolved")
                                else (
                                    "MULTIPLE_REFUND_CONFLICT"
                                    if state.get("multi")
                                    else "REFUND_ORDER_CONFLICT"
                                ),
                                "attempts": 1,
                            }
                        ],
                        "page": 1,
                        "pageSize": 20,
                        "total": 1,
                    }
                elif path.endswith("/acknowledge"):
                    state["claimed"] = True
                    value = {"status": "acknowledged"}
                elif path.endswith("/resolution"):
                    value = {
                        "owningOrderId": "other-order",
                        "transactionId": "refund-123",
                        "caseId": "a" * 64,
                        "canResolve": bool(state.get("claimed")),
                        "canClaim": not state.get("claimed"),
                        "elapsedMinutes": 1,
                    }
                    if state.get("multi"):
                        value.update(
                            version="b" * 64,
                            refunds=[
                                {
                                    "id": account_id,
                                    "reference": "provider:refund-one",
                                    "amount": "10.00",
                                },
                                {
                                    "id": "other",
                                    "reference": "provider:refund-two",
                                    "amount": "10.00",
                                },
                            ],
                        )
                elif path.endswith("/resolve") and request.method == "POST":
                    state["resolved"] = request.post_data_json
                    value = {"owningOrderId": "other-order"}
                elif path.endswith("/withdrawal-eligibility"):
                    value = {**wallet, "blockReason": None, "todayNetEarnings": "23.45"}
                elif path.endswith("/wallet"):
                    value = wallet
                elif path == "/api/admin/withdrawals" and request.method == "POST":
                    body = request.post_data_json
                    if body["idempotencyKey"] == "active-draft-12345":
                        state["reposts"].append(body)
                        await route.fulfill(
                            status=201,
                            json={
                                "id": account_id,
                                "amount": body["amount"],
                                "status": "pending",
                                "userId": state["owner"],
                                "accountScope": "platform",
                            },
                        )
                        return
                    if state.get("empty_receipt"):
                        state["empty_key"] = body["idempotencyKey"]
                        state["intents"][state["empty_key"]] = {
                            "id": account_id,
                            "amount": body["amount"],
                            "accountId": body["accountId"],
                            "userId": state["owner"],
                            "accountScope": "platform",
                            "status": "pending",
                        }
                        await route.fulfill(status=200, json={})
                        return
                    state["posts"] += 1
                    item = {
                        "id": "22222222-2222-4222-8222-222222222222",
                        "amount": body["amount"],
                        "status": "pending",
                        "userId": state["owner"],
                        "accountScope": "platform",
                        "createdAt": "2026-10-29T02:00:00Z",
                        "payoutReference": None,
                    }
                    state["intents"][body["idempotencyKey"]] = dict(
                        item, accountId=body["accountId"]
                    )
                    started_post.set()
                    await release_post.wait()
                    await route.abort("failed")  # Accepted by simulated server; response lost.
                    return
                elif path == "/api/admin/withdrawals":
                    state["withdrawal_reads"] += 1
                    value = {
                        "items": state["withdrawals"]
                        if params.get("page") != ["2"] or state.get("total") == 21
                        else [],
                        "total": state.get("total", len(state["withdrawals"])),
                        "page": 1,
                        "pageSize": 20,
                    }
                elif path == "/api/admin/withdrawal-intents":
                    value = state["intents"].get(params.get("key", [""])[0])
                    if not value:
                        value, status = {"code": "WITHDRAWAL_INTENT_NOT_FOUND"}, 404
                elif path == "/api/admin/system-health":
                    value = {"workers": [], "unresolvedCases": 0, "exhaustedPaymentEvents": 0}
                elif path == "/api/admin/reconciliation-cases":
                    value = {"items": [], "total": 0, "page": 1, "pageSize": 10}
                elif path == "/api/admin/operations-summary":
                    value = {
                        "pendingWithdrawals": len(state["withdrawals"]),
                        "processingWithdrawals": 0,
                        "failedPaymentEvents": 0,
                        "pendingPaymentEvents": 0,
                        "unverifiedAccounts": 0,
                    }
                elif path == "/api/agent/team":
                    value = {"items": [], "total": 0, "page": 1, "pageSize": 20, "totalPages": 0}
                else:
                    value, status = {"code": "UNMOCKED_API", "path": path}, 404
                await route.fulfill(
                    status=status,
                    json=value,
                    headers={"X-Account-ID": state["owner"]}
                    if path.endswith(("/wallet", "/withdrawal-eligibility"))
                    else {},
                )

            results = {}
            async with async_playwright() as driver:
                browser = await driver.chromium.launch(
                    channel="chrome" if browser_name == "chrome" else None
                )
                context = await browser.new_context(viewport={"width": 375, "height": 812})
                # This suite inspects exact amounts; privacy persistence has its own regression.
                await context.add_init_script("localStorage.setItem('agent-hide-amounts', 'false')")
                await context.route("**/api/**", route_api)
                page = await context.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                await page.clock.install()
                await page.goto(base + "/agent/ledger/")
                await expect(page.get_by_role("heading", name="分润明细")).to_be_visible()
                await expect(page.get_by_text("推广信息暂时不可用", exact=False)).to_be_visible()
                await page.get_by_role("button", name="加载更早记录").click()
                await page.get_by_text("#0009", exact=True).click()
                dialog = page.get_by_role("dialog")
                await expect(dialog).to_be_visible()
                state["changed"] = True
                await page.clock.fast_forward(61_000)
                await expect(dialog).to_be_visible()
                await expect(dialog).to_contain_text("60.00")
                assert state["activity_pages"][-1] == 2
                results["agent_referral_failure_isolated"] = True
                results["background_refresh_keeps_page_and_detail"] = True
                await page.get_by_role("button", name="关闭", exact=True).click()
                await page.get_by_role("button", name="团队奖励 21%").click()
                await expect(
                    page.get_by_text("分润明细暂时不可用", exact=False).first
                ).to_be_visible()
                await expect(page.get_by_text("— 笔分润记录")).to_be_visible()
                await expect(page.get_by_role("button", name="加载更早记录")).to_have_count(0)
                results["failed_query_drops_totals"] = True

                await page.set_viewport_size({"width": 1440, "height": 1000})
                await page.goto(base + "/admin/pc/?view=treasury")
                await expect(page.get_by_role("heading", name="资金执行与提现审核")).to_be_visible()
                initial_reads = state["withdrawal_reads"]
                await page.get_by_role("button", name="刷新当前页面").first.click()
                for _ in range(50):
                    if state["withdrawal_reads"] > initial_reads:
                        break
                    await asyncio.sleep(0.05)
                assert state["withdrawal_reads"] > initial_reads
                results["admin_overview_failure_does_not_block_treasury"] = True
                results["global_refresh_updates_withdrawal_list"] = True
                await page.goto(base + "/admin/pc/?view=audit&page=2&period=month")
                await expect(page.get_by_role("heading", name="订单分账记录")).to_be_visible()
                assert parse_qs(urlsplit(page.url).query).get("page") == ["2"]
                results["task_url_restores_workspace_page_and_period"] = True
                await page.goto(base + "/admin/pc/?view=audit&from=2026-09-01&to=2026-10-01")
                await expect(
                    page.get_by_role("button", name="自定义", exact=True)
                ).to_have_attribute("aria-pressed", "true")
                await expect(page.get_by_label("开始日期")).to_have_value("2026-09-01")
                await expect(page.get_by_label("结束日期")).to_have_value("2026-09-30")
                results["audit_restores_inclusive_date_controls"] = True

                state["withdrawals"] = [
                    {
                        "id": account_id,
                        "amount": "10.00",
                        "status": "pending",
                        "userName": "验收收款人",
                        "accountScope": "agent",
                        "createdAt": "2026-12-01T00:00:00Z",
                    }
                ]
                state["total"] = 21
                await page.set_viewport_size({"width": 1440, "height": 900})
                await page.goto(
                    base
                    + "/admin/pc/?view=treasury&fundsTab=review&fundsPage=2&fundsStatus=pending"
                )
                await expect(
                    page.locator("#funds").get_by_text("2 / 2", exact=True)
                ).to_be_visible()
                state["total"] = 20
                await page.get_by_role("button", name="刷新当前页面", exact=True).first.click()
                await expect(
                    page.locator("#funds").get_by_text("1 / 1", exact=True)
                ).to_be_visible()
                await expect(page.locator("#funds").get_by_text("查看付款账户")).to_be_visible()
                assert "fundsPage" not in page.url and "fundsStatus=pending" in page.url
                await page.screenshot(path=str(output / "admin-after.png"), full_page=True)
                del state["total"]
                results["withdrawal_queue_shrink_keeps_filter"] = True
                state["review_status"] = "pending"
                await page.get_by_role("button", name="查看付款账户", exact=True).click()
                review = page.get_by_role("dialog")
                await expect(review.get_by_text("领取并进入付款处理")).to_be_enabled()
                state["review_status"] = "processing"
                await page.clock.fast_forward(65000)
                await expect(review.get_by_text("请选择操作")).to_be_disabled()
                await expect(review.get_by_text("领取并进入付款处理")).to_have_count(0)
                await review.get_by_role("button", name="确认成功", exact=True).click()
                await expect(review.get_by_label("渠道成功流水号")).to_have_value("")
                results["stale_review_invalidated"] = True
                await page.goto(base + "/admin/pc/?view=treasury&fundsTab=withdraw")
                amount = page.get_by_label("提现金额", exact=True)
                await expect(amount).to_be_in_viewport()
                key = "withdrawal-intent:admin:" + account_id
                retired = "22222222-2222-4222-8222-222222222222"
                await page.evaluate(
                    "([key,id])=>localStorage.setItem(key,JSON.stringify({amount:'5.00',accountId:id,idempotencyKey:'recovered-test-001'}))",
                    [key, retired],
                )
                await page.reload()
                await expect(amount).to_have_value("5.00")
                account = page.locator("#funds select").first
                async with page.expect_response(
                    lambda r: r.url.endswith("/api/admin/payout-accounts")
                ):
                    await page.get_by_role("button", name="刷新当前页面", exact=True).first.click()
                await expect(account).to_be_disabled()
                await expect(account).to_have_value(retired)
                await expect(account.locator("option:checked")).to_contain_text("222222")
                await expect(page.locator("#funds form .font-mono").first).to_have_css(
                    "color", "rgb(23, 23, 23)"
                )
                await page.screenshot(path=str(output / "admin-draft.png"), full_page=True)
                await page.get_by_role("button", name="核对上次申请结果", exact=True).click()
                await expect(account).to_be_enabled()
                await expect(account).to_have_value("")
                assert state["posts"] == 0
                results["retired_draft_lookup_only"] = True
                await page.reload()
                await expect(account).to_have_value(account_id)
                await amount.fill("19.99")
                state["bank"] = "44444444-4444-4444-8444-444444444444"
                refresh = page.get_by_role("button", name="刷新当前页面", exact=True).first
                await refresh.click()
                await expect(account).to_have_value("")
                await expect(amount).to_have_value("19.99")
                await expect(
                    page.get_by_role("button", name="提交提现申请", exact=True)
                ).to_be_disabled()
                results["unsent_money_never_switches_accounts"] = True
                state["bank"] = account_id
                state["reposts"] = []
                await page.evaluate(
                    "([key,id])=>localStorage.setItem(key,JSON.stringify({amount:'5.00',accountId:id,idempotencyKey:'active-draft-12345'}))",
                    [key, account_id],
                )
                await page.reload()
                await expect(amount).to_have_value("5.00")
                await page.get_by_role("button", name="核对上次申请结果", exact=True).click()
                resend = page.get_by_role("button", name="确认重新提交", exact=True)
                await expect(resend).to_be_visible()
                assert not state["reposts"] and not state["posts"]
                await resend.click()
                await expect(amount).to_have_value("")
                assert len(state["reposts"]) == 1 and state["reposts"][0]["accountId"] == account_id
                results["resubmit_requires_explicit_confirmation"] = True
                state["empty_receipt"] = True
                await amount.fill("7.55")
                await page.get_by_role("button", name="提交提现申请", exact=True).click()
                verify = page.get_by_role("button", name="核对上次申请结果", exact=True)
                await expect(verify).to_be_enabled()
                await expect(amount).to_have_value("7.55")
                assert (
                    await page.evaluate(
                        "k=>JSON.parse(localStorage.getItem(k)).idempotencyKey", key
                    )
                    == state["empty_key"]
                )
                state["empty_receipt"] = False
                await verify.click()
                await expect(amount).to_have_value("")
                assert not state["posts"]
                results["empty_receipt_requires_lookup"] = True
                results["treasury_amount_visible_and_legible"] = True
                for width, route in [
                    (390, "/admin/mobile/treasury/"),
                    (1440, "/admin/pc/?view=treasury"),
                ]:
                    await page.set_viewport_size({"width": width, "height": 900})
                    await page.goto(base + route)
                    await page.get_by_role("button", name="查看付款账户", exact=True).click()
                    payout = page.get_by_role("dialog", name="核对付款账户")
                    owner = payout.get_by_text("验收收款人", exact=True)
                    await expect(owner).to_be_visible()
                    await expect(payout.get_by_text("••••1234")).to_be_visible()
                    ratio = await owner.evaluate(r"""element => {
                        function luminance(color) {
                            return color.match(/\d+/g).slice(0, 3).map(Number)
                                .map(x => x / 255)
                                .map(x => x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4)
                                .reduce((value, x, i) => value + x * [0.2126, 0.7152, 0.0722][i], 0);
                        }
                        const foreground = luminance(getComputedStyle(element).color);
                        const surface = luminance(getComputedStyle(element.parentElement).backgroundColor);
                        return (Math.max(foreground, surface) + 0.05) / (Math.min(foreground, surface) + 0.05);
                    }""")
                    assert ratio >= 4.5, (width, ratio)
                    await page.evaluate(
                        "Object.defineProperty(navigator,'clipboard',{value:{writeText:async v=>{window.copied=v}}})"
                    )
                    copy = payout.get_by_role("button", name="复制完整付款账户")
                    await expect(copy).to_be_enabled()
                    if width == 390:
                        await copy.click()
                        await expect(payout.get_by_text("已复制付款账户")).to_be_visible()
                        assert await page.evaluate("window.copied") == "vault_demo_1234"
                    else:
                        state["blocked"] = True
                        await copy.click()
                        await expect(copy).to_have_count(0)
                        assert not await page.evaluate("Boolean(window.copied)")
                        state["blocked"] = False
                    results["live_destination_check_" + str(width)] = True
                    await expect(payout.get_by_label("渠道成功流水号")).to_be_visible()
                    await payout.get_by_role("button", name="驳回 / 确认失败").click()
                    await expect(payout.get_by_label("已核对的渠道失败凭据")).to_be_visible()
                results["stale_list_uses_current_payout_state"] = True
                state["mismatch"] = True
                await page.reload()
                await page.get_by_role("button", name="查看付款账户", exact=True).click()
                await expect(payout.get_by_text("单笔冻结与申请不符", exact=False)).to_be_visible()
                await expect(payout.get_by_label("渠道成功流水号")).to_have_count(0)
                await payout.get_by_label("渠道核查凭据").fill("receipt-one")
                await payout.get_by_label("核查说明").fill("Manual evidence")
                await payout.get_by_role("checkbox").check()
                await payout.get_by_role("button", name="保存渠道凭据").click()
                await expect(payout.get_by_text("Manual evidence", exact=False)).to_be_visible()
                assert state["posts"] == 0
                results["inconsistent_hold_only_accepts_evidence"] = True
                state["mismatch"] = False
                state["evidence"] = []
                state["review_status"] = "paid"
                await page.reload()
                await page.get_by_role("button", name="查看付款账户", exact=True).click()
                receipt = page.get_by_role("dialog", name="提现回单")
                await expect(receipt.get_by_text("已付款", exact=True)).to_be_visible()
                await expect(receipt.get_by_role("button", name="复制完整付款账户")).to_have_count(
                    0
                )
                await expect(receipt.locator("form")).to_have_count(0)
                await expect(receipt.get_by_text("历史记录 · 无完整操作历史")).to_be_visible()
                await expect(receipt.get_by_text("legacy-paid-0001", exact=False)).to_be_visible()
                results["paid_details_are_read_only"] = True
                await page.goto(base + "/admin/pc/?view=treasury&fundsTab=events")
                await page.get_by_role("button", name="退款归属冲突 · 核对渠道记录").click()
                await expect(page.get_by_text("other-order", exact=False)).to_be_visible()
                await expect(page.get_by_role("button", name="修复后重试")).to_have_count(0)
                await page.get_by_role("button", name="领取核对").click()
                await page.get_by_label("渠道核查凭据").fill("lookup-reference")
                await page.get_by_label("核查说明").fill("channel checked")
                async with page.expect_response(lambda r: r.url.endswith("/resolution")):
                    await refresh.click()
                await expect(page.get_by_label("核查说明")).to_have_value("channel checked")
                await expect(page.get_by_label("渠道核查凭据")).to_have_value("lookup-reference")
                results["background_refresh_keeps_evidence"] = True
                await page.get_by_role("checkbox").check()
                await page.get_by_role("button", name="确认误报并归档").click()
                await expect(page.get_by_role("button", name="查询误报处置记录")).to_be_visible()
                assert state["resolved"]["channelReference"] == "lookup-reference"
                results["refund_conflict_uses_separate_resolution"] = True
                state.update(multi=True, resolved=None)
                await page.reload()
                await page.get_by_role("button", name="同单多笔退款 · 核对渠道记录").click()
                await page.get_by_label("核实后选择唯一有效退款").select_option(account_id)
                await page.get_by_label("渠道核查凭据").fill("provider-verified")
                await page.get_by_label("核查说明").fill("single refund")
                await page.get_by_role("checkbox").check()
                await page.get_by_role("button", name="确认并重新处理订单").click()
                await expect(page.get_by_role("button", name="查询误报处置记录")).to_be_visible()
                assert state["resolved"]["validRefund"] == account_id
                assert state["resolved"]["expectedVersion"] == "b" * 64
                results["multi_refund_evidence_version"] = True
                await page.goto(base + "/admin/pc/?view=treasury&fundsTab=account")
                await page.get_by_role("button", name="下一页", exact=True).last.click()
                previous = page.get_by_role("button", name="上一页", exact=True).last
                await expect(previous).to_be_enabled()
                state["pending_total"] = 20
                await refresh.click()
                await expect(previous).to_be_disabled()
                await expect(page.get_by_text("没有待核验账户", exact=True)).to_have_count(0)
                results["pending_queue_returns_to_valid_page"] = True
                state["withdrawals"] = []
                results["payout_owner_contrast_across_desktop_and_mobile"] = True

                await page.goto(base + "/admin/mobile/audit/")
                await page.get_by_role("button", name="自定义", exact=True).click()
                await page.get_by_label("开始日期").fill("2026-12-01")
                await page.get_by_role("button", name="应用日期 · UTC").click()
                for _ in range(50):
                    if state["audit_queries"][-1].get("from") == ["2026-12-01"]:
                        break
                    await asyncio.sleep(0.05)
                latest = state["audit_queries"][-1]
                assert latest["from"] == ["2026-12-01"] and "to" not in latest
                results["mobile_audit_omits_unselected_date"] = True

                state["overview_failure"] = False
                await page.goto(base + "/admin/mobile/")
                overview = page.get_by_role("region", name="平台净收益池")
                await expect(overview).to_be_visible()
                state["mobile_overview_status"] = 401
                await page.get_by_role("button", name="刷新当前页面").first.click()
                denial = page.get_by_text("管理会话已失效，请重新登录。", exact=True)
                await expect(denial).to_be_visible()
                await expect(overview).to_have_count(0)
                state["mobile_overview_status"] = 503
                async with page.expect_response(
                    lambda response: "/api/admin/overview" in response.url
                    and response.status == 503
                ):
                    await denial.click()
                await expect(denial).to_be_visible()
                await expect(overview).to_have_count(0)
                state["mobile_overview_status"] = 200
                await denial.click()
                await expect(overview).to_be_visible()
                state["overview_failure"] = True
                results["revoked_admin_cache_stays_hidden_during_outage"] = True

                for width, route in [
                    (390, "/admin/mobile/team/"),
                    (1440, "/admin/pc/?view=network"),
                ]:
                    await page.set_viewport_size({"width": width, "height": 900})
                    await page.goto(base + route)
                    await page.get_by_role("button", name="展开 验收一级代理 的直属团队").click()
                    child = page.get_by_role("button", name="验收二级代理", exact=False)
                    await child.focus()
                    await child.press("Enter")
                    detail = page.get_by_role("dialog" if width == 390 else "complementary").filter(
                        has_text="验收二级代理"
                    )
                    await expect(detail.get_by_text("¥345.67", exact=True)).to_be_visible()
                    if width == 390:
                        await page.get_by_role("button", name="关闭").click()
                        await expect(child).to_be_focused()
                results["visible_second_level_wallet_and_focus_on_both_viewports"] = True

                await page.goto(base + "/admin/pc/?view=treasury&fundsTab=withdraw")
                delayed = asyncio.Event()
                calls = []

                async def dispatch_route(route):
                    calls.append(route.request.post_data_json["action"])
                    old = len(calls) == 1
                    if old:
                        await delayed.wait()
                    await route.fulfill(
                        json=dict(epoch="old" if old else "new", ready=old, enabled=old)
                    )

                await page.route("**/api/admin/dispatch", dispatch_route)
                await page.get_by_role("button", name="查看出款状态").click()
                await expect(page.get_by_role("button", name="查看出款状态")).to_be_disabled()
                page.once("dialog", lambda dialog: dialog.accept())
                await page.get_by_role("button", name="紧急停付").click()
                await expect(page.get_by_text("已暂停", exact=False).first).to_be_visible()
                delayed.set()
                await page.wait_for_load_state("networkidle")
                assert calls == ["status", "pause", "status"], calls
                await expect(page.get_by_text("已放行", exact=False)).to_have_count(0)
                await page.unroute("**/api/admin/dispatch", dispatch_route)
                results["pause_supersedes_slow_dispatch_status"] = True
                amount = page.get_by_label("提现金额", exact=True)
                await amount.fill("12.30")
                await page.evaluate("""() => {
                    window.originalWrite = Storage.prototype.setItem;
                    Storage.prototype.setItem = function(key, value) {
                      if (this === localStorage && key.startsWith('withdrawal-intent:')) throw new Error('quota');
                      return window.originalWrite.call(this, key, value);
                    };
                }""")
                await page.get_by_role("button", name="提交提现申请", exact=True).click()
                await expect(page.get_by_text("本次请求尚未发送", exact=False)).to_be_visible()
                assert state["posts"] == 0
                await page.evaluate("() => { Storage.prototype.setItem = window.originalWrite; }")
                results["storage_write_failure_prevents_withdrawal"] = True
                await page.get_by_role("button", name="提交提现申请", exact=True).click()
                await expect(
                    page.get_by_role("button", name="核对上次申请结果", exact=True)
                ).to_be_visible()
                await expect(amount).to_have_attribute("readonly", "")
                state["owner"] = "33333333-3333-4333-8333-333333333333"
                await page.reload()
                await expect(page.get_by_label("提现金额", exact=True)).to_have_value("")
                await expect(page.get_by_text("申请结果", exact=False)).to_have_count(0)
                state["owner"] = account_id
                await page.close()
                page = await context.new_page()
                page.on("pageerror", lambda error: errors.append(str(error)))
                await page.goto(base + "/admin/pc/?view=treasury&fundsTab=withdraw")
                await expect(page.get_by_text("申请结果", exact=False)).to_be_visible()
                results["account_switch_does_not_reuse_previous_intent"] = True
                assert state["posts"] == 1
                results["unknown_withdrawal_recovers_after_tab_close_without_duplicate"] = True

                second_tab = await context.new_page()
                treasury = base + "/admin/pc/?view=treasury&fundsTab=withdraw"
                await second_tab.goto(treasury)
                request_button = page.get_by_role("button", name="提交提现申请", exact=True)
                await page.get_by_label("提现金额", exact=True).fill("10.00")
                await second_tab.get_by_label("提现金额", exact=True).fill("10.00")
                release_post.clear()
                started_post.clear()
                try:
                    await request_button.click()
                    await asyncio.wait_for(started_post.wait(), timeout=5)
                    await second_tab.get_by_role("button", name="提交提现申请", exact=True).click()
                    await expect(
                        second_tab.get_by_role("alert").filter(has_text="另一个页面正在核对提现")
                    ).to_be_visible()
                    assert state["posts"] == 2
                finally:
                    release_post.set()
                await expect(
                    page.get_by_role("button", name="核对上次申请结果", exact=True)
                ).to_be_visible()
                await page.get_by_role("button", name="核对上次申请结果", exact=True).click()
                await expect(page.get_by_text("申请结果", exact=False)).to_be_visible()
                await second_tab.close()
                assert state["posts"] == 2
                results["parallel_tabs_do_not_duplicate_withdrawals"] = True

                await page.add_init_script("""(() => {
                    if (!localStorage.getItem('qa-block-intent-read')) return;
                    const original = Storage.prototype.getItem;
                    Storage.prototype.getItem = function(key) {
                      if (this === localStorage && key.startsWith('withdrawal-intent:') && localStorage.getItem('qa-block-intent-read'))
                        throw new Error('storage unavailable');
                      return original.call(this, key);
                    };
                })()""")
                await page.evaluate("localStorage.setItem('qa-block-intent-read', '1')")
                await page.reload()
                await expect(page.get_by_text("无法读取上次提现申请", exact=False)).to_be_visible()
                submit = page.get_by_role("button", name="提交提现申请", exact=True)
                await expect(submit).to_be_disabled()
                await page.evaluate("localStorage.removeItem('qa-block-intent-read')")
                await page.get_by_role("button", name="重新读取账户").click()
                await expect(submit).to_be_enabled()
                assert state["posts"] == 2
                results["storage_read_failure_blocks_until_recovered"] = True
                state["overview_failure"] = False
                state["referral_failure"] = False
                await page.set_viewport_size({"width": 1440, "height": 900})
                await page.goto(base + "/admin/pc/?view=overview")
                await page.get_by_text("平台可用余额", exact=False).first.wait_for()
                first = page.locator(".console-audit tbody tr").first
                await expect(first).to_be_in_viewport(ratio=1)
                await page.screenshot(path=str(output / "admin-1440.png"))
                results["admin_first_row_visible"] = True
                for width, height in ((375, 667), (430, 932)):
                    await page.set_viewport_size({"width": width, "height": height})
                    await page.goto(base + "/agent/")
                    await expect(page.get_by_text("今日净入账 · UTC")).to_be_visible()
                    rows = page.locator(".partner-ledger-row")
                    await expect(rows).to_have_count(2)
                    await page.evaluate("document.fonts.ready")
                    for lang in ("zh", "en"):
                        if lang == "en":
                            await page.get_by_role("button", name="English", exact=True).click()
                        await expect(page.locator("html")).to_have_attribute(
                            "lang", "zh-CN" if lang == "zh" else lang
                        )
                        for _ in range(2):
                            assert await page.evaluate(
                                "document.documentElement.scrollWidth <= innerWidth"
                            )
                            bottom = await rows.last.evaluate(
                                "el => el.getBoundingClientRect().bottom"
                            )
                            top = await page.locator(".partner-nav").evaluate(
                                "el => el.getBoundingClientRect().top"
                            )
                            assert bottom <= top, (width, lang, bottom, top)
                            await page.locator(".partner-eye").click()
                        await page.screenshot(path=str(output / f"agent-{width}-{lang}.png"))
                        details = page.locator(".partner-account")
                        await expect(details.locator(".account-estimate")).to_be_hidden()
                        await details.locator("summary").click()
                        await expect(details.locator(".account-estimate")).to_be_visible()
                        await details.locator("summary").click()
                        await page.evaluate("window.scrollTo(0,0)")
                    if width == 375:
                        await page.get_by_role("button", name="中文", exact=True).click()
                        await expect(page.locator("html")).to_have_attribute("lang", "zh-CN")
                results["two_rows_above_navigation_and_account_details"] = True
                await expect(page.locator(".partner-level")).to_contain_text("Level 1 partner")
                agent_nav = page.get_by_role("navigation", name="Partner navigation")
                await expect(agent_nav.get_by_role("link")).to_have_count(4)
                await agent_nav.get_by_role("link", name="Activity", exact=True).click()
                await expect(
                    page.get_by_role("heading", name="Commission activity")
                ).to_be_visible()
                await page.reload()
                await expect(page.locator("html")).to_have_attribute("lang", "en")
                await page.goto(base + "/admin/mobile/")
                await expect(page.get_by_role("navigation").get_by_role("link")).to_have_count(3)
                results["english_preferences_and_both_bottom_navs"] = True
                for role, destination, target in (
                    ("admin", "treasury", "/admin/mobile/treasury/"),
                    ("admin", "dashboard", "/admin/mobile/"),
                    ("admin", "unknown", "/admin/pc/"),
                    ("agent", "treasury", "/agent/"),
                ):
                    state["exchange_role"] = role
                    await page.goto(
                        base + "/login/#ticket=test-code&lang=en&destination=" + destination
                    )
                    await expect(page.locator("form input")).to_have_value("test-code")
                    await page.locator("form button:not([type])").click()
                    await page.wait_for_url(
                        lambda url: urlsplit(url).path.rstrip("/") == target.rstrip("/"),
                        timeout=5000,
                    )
                    await expect(page.locator("html")).to_have_attribute("lang", "en")
                results["ticket_destination_by_role"] = True
                assert not errors, errors
                results["mobile_375_430_no_horizontal_overflow"] = True
                results["javascript_page_errors"] = errors
                await browser.close()
            (output / "ui-verification.json").write_text(
                json.dumps(results, ensure_ascii=False, indent=2) + "\n"
            )
            print(json.dumps(results, ensure_ascii=False))
        finally:
            server.terminate()
            try:
                await asyncio.to_thread(server.wait, 10)
            except subprocess.TimeoutExpired:
                server.kill()
                await asyncio.to_thread(server.wait)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", choices=["chrome", "chromium"], default="chromium")
    parser.add_argument(
        "--output", type=Path, default=ROOT / "docs/implementation/evidence/hardening-2026-10-29"
    )
    args = parser.parse_args()
    asyncio.run(run(args.browser, args.output))
