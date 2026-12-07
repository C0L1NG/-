"""Current production React build, controlled API; no accounts or transfers."""

import asyncio
import json
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
from playwright.async_api import async_playwright, expect

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/implementation/evidence/review7-fixes"


async def main():
    node = shutil.which("node")
    source = """import {getDemoAgent} from './web/lib/demo-data.ts';
import {demoAdminOverview,demoNetworkNodes} from './web/lib/admin-demo-data.ts';
console.log(JSON.stringify({agent:getDemoAgent('first'),overview:demoAdminOverview,nodes:demoNetworkNodes('all')}));"""
    data = json.loads(
        subprocess.check_output(
            [node, "--import", "tsx", "--input-type=module", "-e", source],
            cwd=ROOT,
            text=True,
        )
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    state = {"slow": False, "shrink": False}
    requested = asyncio.Event()
    release = asyncio.Event()

    async def api(route):
        path = urlsplit(route.request.url).path
        q = parse_qs(urlsplit(route.request.url).query)
        if state["slow"] and path in ("/api/agent/overview", "/api/agent/activity"):
            requested.set()
            await release.wait()
        empty = {"items": [], "page": 1, "pageSize": 20, "total": 0, "totalPages": 0}
        if path == "/api/agent/overview":
            value = data["agent"]["overview"]
        elif path == "/api/agent/referral":
            value = data["agent"]["referral"]
        elif path == "/api/agent/activity":
            value = {**empty, "items": data["agent"]["ledger"][:2]}
        elif path == "/api/admin/overview":
            value = data["overview"]
        elif path == "/api/admin/team-network/details":
            p = int(q.get("page", ["1"])[0])
            value = {
                "items": [{**data["nodes"][0], "displayName": f"ROOT-PAGE-{p}"}],
                "page": p,
                "pageSize": 20,
                "total": 21,
                "totalPages": 2,
            }
            if state["shrink"]:
                value = {**value, "total": 20, "totalPages": 1}
                if p == 2:
                    value["items"] = []
        else:
            value = empty
        await route.fulfill(status=200, content_type="application/json", body=json.dumps(value))

    OUT.mkdir(parents=True, exist_ok=True)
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
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(
                    channel=__import__("os").getenv("BROWSER_CHANNEL"), headless=True
                )
                page = await browser.new_page(viewport={"width": 375, "height": 812})
                await page.route("**/api/**", api)
                await page.goto(base + "/agent/")
                hero = page.locator(".partner-amount strong")
                await expect(hero).to_be_visible()
                initial = await hero.inner_text()
                await page.screenshot(path=str(OUT / "agent-before-refresh.png"), full_page=True)
                state["slow"] = True
                await page.evaluate("window.dispatchEvent(new Event('focus'))")
                await asyncio.wait_for(requested.wait(), timeout=5)
                await expect(hero).to_have_text(initial)
                await expect(page.locator(".partner-ledger-row")).to_have_count(2)
                await page.screenshot(path=str(OUT / "agent-during-refresh.png"), full_page=True)
                release.set()
                await expect(hero).to_have_text(initial)
                await page.goto(base + "/admin/mobile/team/")
                await expect(page.get_by_text("ROOT-PAGE-1", exact=True)).to_be_visible()
                await page.wait_for_timeout(350)  # Let initial search debounce finish.
                await page.get_by_role("button", name="下一页", exact=True).click()
                await expect(page.get_by_text("ROOT-PAGE-2", exact=True)).to_be_visible()
                state["shrink"] = True
                await page.wait_for_timeout(1100)
                await page.evaluate("window.dispatchEvent(new Event('focus'))")
                await expect(page.get_by_text("ROOT-PAGE-1", exact=True)).to_be_visible()
                await expect(page.get_by_role("button", name="上一页", exact=True)).to_have_count(0)
                await page.screenshot(path=str(OUT / "network-page-recovered.png"), full_page=True)
                proof = {
                    "baseline": "e83fb22 + review7 fixes",
                    "browser": "Chrome; production build; mocked API",
                    "backgroundRefreshPreservesBalanceAndActivity": True,
                    "page2AfterCountShrinksRecoversToPage1": True,
                }
                (OUT / "review7-probes.json").write_text(json.dumps(proof, indent=2) + "\n")
                print(json.dumps(proof))
                await browser.close()
        finally:
            release.set()
            server.terminate()
            server.wait(timeout=10)


asyncio.run(main())
