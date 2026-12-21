"""Probe a ready stack from outside Docker, including Web -> API connectivity."""

import argparse
import http.client
import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


http_client = build_opener(ProxyHandler({}), NoRedirects())


def probe(url, expected=200, cookie=None):
    request = Request(url, headers={"Cookie": cookie} if cookie else {})
    for attempt in range(6):
        try:
            try:
                response = http_client.open(request, timeout=5)
            except HTTPError as exc:
                response = exc
            with response:
                status = response.status
                body = response.read()
                media = response.headers.get_content_type()
            if status == expected:
                if cookie:
                    valid = (
                        media == "application/json"
                        and json.loads(body)["code"] == "UNAUTHORIZED"
                    )
                elif "/health/" in url:
                    valid = json.loads(body).get("ok") is True
                else:
                    valid = media == "text/html" and b"</html>" in body
                if not valid:
                    raise SystemExit(f"{url}: unexpected response body")
                print(f"OK {status} {url}")
                return
            if status not in (502, 503, 504):
                raise SystemExit(f"{url}: expected HTTP {expected}, got {status}")
            error = f"HTTP {status}"
        except (URLError, OSError, http.client.HTTPException) as exc:
            error = str(exc)
        print(f"{url}: attempt {attempt + 1} failed ({error})", flush=True)
        if attempt < 5:
            time.sleep(1)
    raise SystemExit(f"{url}: readiness retries exhausted")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("api")
    parser.add_argument("web")
    args = parser.parse_args()
    probe(args.api + "/health/ready")
    for page in ("/login", "/admin/pc", "/admin/mobile", "/agent/profile"):
        probe(args.web + page)
    # Supplying a synthetic invalid session forces the proxy to contact FastAPI.
    for role in ("admin", "agent"):
        probe(f"{args.web}/api/{role}/overview", 401, f"{role}_access_token=ci-probe")
