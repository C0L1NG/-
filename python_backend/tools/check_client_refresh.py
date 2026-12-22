"""Built React regression: refresh visible ledger pages and persist amount privacy.

All API data is synthetic. Starts and cleans up its own local production server.
"""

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


async def verify(base, data):
    state = {"changed": False, "calls": []}
    records = [
        {
            **data["agent"]["ledger"][0],
            "id": f"record-{i}",
            "orderNo": f"QA-{i:04d}",
            "commissionAmount": "10.00",
        }
        for i in range(1, 17)
    ]
    audits = [
        {**data["audit"][0], "id": f"audit-{i}", "orderNo": f"AUDIT-{i:04d}"} for i in range(1, 13)
    ]

    async def api(route):
        url = urlsplit(route.request.url)
        query = parse_qs(url.query)
        if url.path == "/api/agent/overview":
            value = data["agent"]["overview"]
        elif url.path.endswith("/referral"):
            value = data["agent"]["referral"]
        elif url.path.endswith("/activity-summary"):
            value = {"netEarnings": "170.00", "ownEarnings": "170.00", "teamEarnings": "0.00"}
        elif url.path.endswith(("/activity", "/commission-audit", "/commission-audit/details")):
            agent = url.path.endswith("/activity")
            page = int(query.get("page", ["1"])[0])
            size = int(query.get("pageSize", ["8"])[0])
            state["calls"].append(["agent" if agent else "admin", page])
            values = records if agent else audits
            if not agent and query.get("q"):
                await asyncio.sleep(0.45)
                values = []
            if state["changed"] and values:
                updated = (
                    dict(values[0], settlementStatus="REVERSED")
                    if agent
                    else dict(values[0], settlementStatus="REVERSED")
                )
                values = [
                    dict(values[0], id="new", orderNo="QA-NEW" if agent else "AUDIT-NEW"),
                    updated,
                    *values[1:],
                ]
            value = {
                "items": values[(page - 1) * size : page * size],
                "page": page,
                "pageSize": size,
                "total": len(values),
                "totalPages": (len(values) + size - 1) // size,
            }
        else:
            value = {"items": [], "page": 1, "total": 0, "totalPages": 0}
        await route.fulfill(json=value)

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel=os.getenv("BROWSER_CHANNEL"), headless=True)
        page = await browser.new_page(viewport={"width": 375, "height": 812})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.route("**/api/**", api)
        await page.goto(base + "/agent/ledger/")
        await expect(page.locator(".partner-ledger-row")).to_have_count(8)
        await page.get_by_role("button", name="加载更早记录").click()
        await expect(page.locator(".partner-ledger-row")).to_have_count(16)
        state["changed"] = True
        await page.get_by_role("button", name="刷新当前页面").click()
        await expect(page.locator(".partner-ledger-row").filter(has_text="#NEW")).to_have_count(1)
        await expect(page.locator(".partner-ledger-row")).to_have_count(16)
        await expect(page.get_by_text("17 笔分润记录")).to_be_visible()
        state["changed"] = False
        await page.goto(base + "/agent/")
        await page.get_by_role("button", name="显示金额", exact=True).click()
        await expect(page.get_by_role("button", name="隐藏金额", exact=True)).to_be_visible()
        await page.reload()
        await expect(page.get_by_role("button", name="隐藏金额", exact=True)).to_be_visible()
        await page.get_by_role("button", name="隐藏金额", exact=True).click()
        await page.reload()
        await expect(page.get_by_role("button", name="显示金额", exact=True)).to_be_visible()
        await expect(page.locator(".partner-ledger-row")).to_have_count(2)
        await page.locator(".partner-ledger-row").first.click()
        dialog = page.get_by_role("dialog")
        await expect(dialog).to_contain_text("实际入账")
        state["changed"] = True
        await page.evaluate("window.dispatchEvent(new Event('focus'))")
        await expect(dialog).to_contain_text("原入账金额（已冲正）")
        state["changed"] = False
        await page.clock.install()
        await page.goto(base + "/admin/mobile/audit/")
        await expect(page.get_by_role("button", name="展开 AUDIT-0001 资金分账")).to_be_visible()
        await page.get_by_role("button", name="查看更多订单").click()
        await expect(page.get_by_role("button", name="展开 AUDIT-0012 资金分账")).to_be_visible()
        await page.get_by_role("button", name="展开 AUDIT-0001 资金分账").click()
        original = page.get_by_role("button", name="收起 AUDIT-0001 资金分账")
        await expect(original).to_be_visible()
        # A semantically unchanged search must not reset pagination or expansion after debounce.
        await page.get_by_role("textbox").fill(" ")
        await page.clock.fast_forward(350)
        await expect(original).to_be_visible()
        await expect(page.get_by_role("button", name="展开 AUDIT-0012 资金分账")).to_be_visible()
        state["changed"] = True
        await page.get_by_role("button", name="刷新当前页面").click()
        await expect(page.get_by_role("button", name="展开 AUDIT-NEW 资金分账")).to_be_visible()
        await expect(original).to_be_visible()
        await expect(original).to_contain_text("已冲正")
        await page.get_by_role("textbox").fill("NO-MATCH")
        await expect(original).to_have_count(0)
        await expect(page.get_by_text("13 笔", exact=True)).to_have_count(0)
        await expect(page.get_by_text("暂无订单流水。")).to_be_visible()
        restricted = await browser.new_page(viewport={"width": 430, "height": 932})
        restricted.on("pageerror", lambda error: errors.append(str(error)))
        await restricted.add_init_script(
            "Storage.prototype.getItem = Storage.prototype.setItem = () => { throw new Error('Storage unavailable'); };"
        )
        await restricted.route("**/api/**", api)
        await restricted.goto(base + "/agent/")
        await expect(restricted.get_by_role("button", name="显示金额", exact=True)).to_be_visible()
        await restricted.get_by_role("button", name="显示金额", exact=True).click()
        await expect(restricted.get_by_role("button", name="隐藏金额", exact=True)).to_be_visible()
        await restricted.reload()
        await expect(restricted.get_by_role("button", name="显示金额", exact=True)).to_be_visible()
        assert not errors, errors
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        print(
            json.dumps(
                {
                    "homeReversalRefreshed": True,
                    "searchClearsPreviousAudit": True,
                    "visiblePagesRefreshed": True,
                    "expandedAuditUpdated": True,
                    "privacySurvivesReload": True,
                    "storageUnavailableDefaultsHidden": True,
                    "pageErrors": errors,
                    "requests": state["calls"],
                }
            )
        )
        await browser.close()


async def main():
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node must be on PATH")
    data = json.loads(
        subprocess.check_output(
            [
                node,
                "--import",
                "tsx",
                "--input-type=module",
                "-e",
                "import {getDemoAgent} from './web/lib/demo-data.ts'; import {demoAuditItems} from './web/lib/admin-demo-data.ts'; console.log(JSON.stringify({agent:getDemoAgent('first'),audit:demoAuditItems}));",
            ],
            cwd=ROOT,
            text=True,
        )
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryFile() as logs:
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
        )
        try:
            async with httpx.AsyncClient() as client:
                for _ in range(100):
                    try:
                        if (await client.get(base)).status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                    await asyncio.sleep(0.1)
                else:
                    raise RuntimeError("Production server did not start")
            await verify(base, data)
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    asyncio.run(main())
