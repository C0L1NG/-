"""WeChat Pay v3 outbound transport. No unsigned business response is trusted."""

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from starlette.datastructures import Headers

from .errors import APIError


class Merchant:
    def __init__(self, wx, config, transport=None):
        self.wx = wx
        self.serial = config["merchant_serial"]
        self.key = serialization.load_pem_private_key(
            config["merchant_private_key_pem"].encode(), None
        )
        self.notify = config["notify_url"]
        endpoint = urlsplit(self.notify)
        if (
            not isinstance(self.key, rsa.RSAPrivateKey)
            or self.key.key_size != 2048
            or not re.fullmatch("[0-9A-Fa-f]{1,64}", self.serial)
            or not wx.merchant_id.isdigit()
            or endpoint.scheme != "https"
            or not endpoint.hostname
            or endpoint.username
            or endpoint.query
            or endpoint.fragment
            or endpoint.path != "/api/payments/wechat/notify"
        ):
            raise ValueError("Invalid merchant configuration")
        self.transfer = config.get("transfer")
        if self.transfer is not None:
            t = self.transfer
            if (
                not isinstance(t, dict)
                or not re.fullmatch("[0-9]+", t["scene_id"])
                or type(t["max_fen"]) is not int
                or not 1 <= t["max_fen"] < 200000
                or not isinstance(t["report"], list)
                or not t["report"]
                or not all(
                    set(i) == {"info_type", "info_content"}
                    and all(isinstance(v, str) and v for v in i.values())
                    for i in t["report"]
                )
            ):
                raise ValueError("Invalid approved transfer scene")
        self.client = httpx.AsyncClient(
            base_url="https://api.mch.weixin.qq.com",
            transport=transport,
            timeout=6,
            follow_redirects=False,
            trust_env=False,
        )

    @classmethod
    def load(cls, settings, wx, config=None):
        if not wx:
            return None
        if config is None:
            config = json.loads(Path(settings.wechat_pay_config_file).read_bytes())
        if settings.tenant_id and (
            config.get("tenant_id") != settings.tenant_id
            or config.get("app_id") != settings.wechat_app_id
            or (
                "notify_url" in config
                and config["notify_url"] != settings.api_origin + "/api/payments/wechat/notify"
            )
        ):
            raise ValueError("Merchant credentials must belong to this tenant and API origin")
        if not any(
            k in config
            for k in ("merchant_private_key_pem", "merchant_serial", "notify_url", "transfer")
        ):
            return None
        if settings.wechat_app_id != wx.app_id or (
            config.get("transfer") and not settings.protected
        ):
            raise ValueError("Merchant requires matching agent app and dual control for payouts")
        result = cls(wx, config)
        result.config_path = settings.wechat_pay_config_file
        return result

    def sign(self, *parts):
        value = ("\n".join(parts) + "\n").encode()
        return base64.b64encode(self.key.sign(value, padding.PKCS1v15(), hashes.SHA256())).decode()

    async def call(self, path, payload=None):
        method = "GET" if payload is None else "POST"
        body = (
            ""
            if payload is None
            else json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        )
        auth = self.authorization(method, path, body)
        try:
            return await self._request(method, path, body, auth)
        except httpx.HTTPError:
            raise APIError(502, "CHANNEL_UNAVAILABLE") from None

    async def _request(self, method, path, body, auth):
        response = await self.client.request(
            method,
            path,
            content=body.encode(),
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "Authorization": auth,
                "Wechatpay-Serial": self.wx.key_id,
            },
        )
        try:
            self.wx.verify(
                Headers(raw=[(k.lower(), v) for k, v in response.headers.raw]), response.content
            )
            result = response.json()
            if response.status_code != 200 or not isinstance(result, dict):
                raise ValueError
        except (ValueError, APIError):
            raise APIError(502, "UNVERIFIED_CHANNEL_RESULT") from None
        return result

    def cashier(self, prepay):
        nonce = secrets.token_hex(16)
        ts = str(int(time.time()))
        package = "prepay_id=" + prepay
        return dict(
            timeStamp=ts,
            nonceStr=nonce,
            package=package,
            signType="RSA",
            paySign=self.sign(self.wx.app_id, ts, nonce, package),
        )

    def authorization(self, method, path, body):
        nonce = secrets.token_hex(16)
        ts = str(int(time.time()))
        signature = self.sign(method, path, ts, nonce, body)
        auth = (
            f'WECHATPAY2-SHA256-RSA2048 mchid="{self.wx.merchant_id}",nonce_str="{nonce}",'
            f'timestamp="{ts}",serial_no="{self.serial}",signature="{signature}"'
        )
        return auth

    async def statement(self, day):
        meta = await self.call(f"/v3/bill/tradebill?bill_date={day.isoformat()}&bill_type=ALL")
        url = urlsplit(meta.get("download_url") or "")
        if (
            url.scheme != "https"
            or url.netloc != "api.mch.weixin.qq.com"
            or url.path != "/v3/billdownload/file"
            or url.fragment
            or not url.query.startswith("token=")
            or meta.get("hash_type") != "SHA1"
            or not isinstance(meta.get("hash_value"), str)
        ):
            raise APIError(502, "INVALID_BILL_METADATA")
        path = url.path + "?" + url.query
        raw = bytearray()
        async with self.client.stream(
            "GET",
            path,
            headers={
                "Authorization": self.authorization("GET", path, ""),
                "Accept": "application/octet-stream",
            },
        ) as response:
            if response.status_code != 200:
                raise APIError(502, "BILL_DOWNLOAD_FAILED")
            async for chunk in response.aiter_bytes(chunk_size=65536):
                if len(raw) + len(chunk) > 16 * 1024 * 1024:
                    raise APIError(413, "BILL_TOO_LARGE")
                raw.extend(chunk)
        # Protocol checksum from the signed metadata. Download responses have no signature.
        if not hmac.compare_digest(
            hashlib.sha1(raw, usedforsecurity=False).hexdigest(), meta["hash_value"].lower()
        ):
            raise APIError(502, "BILL_CHECKSUM_MISMATCH")
        return raw
