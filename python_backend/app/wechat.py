import asyncio
import json
import secrets
import time
from dataclasses import dataclass
from io import BytesIO

import httpx
from PIL import Image

from .errors import APIError


@dataclass(frozen=True)
class WechatSession:
    open_id: str
    union_id: str | None = None


class WechatClient:
    def __init__(self, app_id: str, app_secret: str):
        self.app_id, self.app_secret = app_id, app_secret
        self.http = httpx.AsyncClient(timeout=10)
        self._token: tuple[str, float] | None = None
        self._lock = asyncio.Lock()

    async def close(self) -> None:
        await self.http.aclose()

    async def code2session(self, code: str) -> WechatSession:
        try:
            response = await self.http.get(
                "https://api.weixin.qq.com/sns/jscode2session",
                params={
                    "appid": self.app_id,
                    "secret": self.app_secret,
                    "js_code": code,
                    "grant_type": "authorization_code",
                },
            )
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError):
            raise APIError(
                502, "WECHAT_LOGIN_UNAVAILABLE", "WeChat login service unavailable"
            ) from None
        if not isinstance(body, dict):
            raise APIError(502, "WECHAT_LOGIN_UNAVAILABLE")
        if body.get("errcode") in (40029, 40163):
            raise APIError(401, "WECHAT_LOGIN_REJECTED", "WeChat login code is invalid or expired")
        if body.get("errcode") or not isinstance(body.get("openid"), str) or not body["openid"]:
            raise APIError(502, "WECHAT_LOGIN_UNAVAILABLE")
        return WechatSession(body["openid"], body.get("unionid"))

    async def _access_token(self, *, failed_token: str | None = None) -> str:
        async with self._lock:
            if self._token and self._token[0] == failed_token:
                self._token = None
            if self._token and self._token[1] > time.monotonic() + 60:
                return self._token[0]
            try:
                response = await self.http.get(
                    "https://api.weixin.qq.com/cgi-bin/token",
                    params={
                        "grant_type": "client_credential",
                        "appid": self.app_id,
                        "secret": self.app_secret,
                    },
                )
                response.raise_for_status()
                body = response.json()
                if not isinstance(body, dict) or body.get("errcode"):
                    raise ValueError
                token = body.get("access_token")
                lifetime = body.get("expires_in", 7200)
                if (
                    not isinstance(token, str)
                    or not token.strip()
                    or type(lifetime) is not int
                    or not 0 < lifetime <= 86400
                ):
                    raise ValueError
            except (httpx.HTTPError, ValueError):
                raise APIError(
                    502, "WECHAT_TOKEN_UNAVAILABLE", "WeChat service is temporarily unavailable"
                ) from None
            self._token = (token, time.monotonic() + lifetime)
            return self._token[0]

    async def get_unlimited_code(self, scene: str, page: str) -> tuple[bytes, str]:
        token = await self._access_token()
        for attempt in range(2):
            try:
                async with self.http.stream(
                    "POST",
                    "https://api.weixin.qq.com/wxa/getwxacodeunlimit",
                    params={"access_token": token},
                    json={"scene": scene, "page": page, "width": 430, "check_path": True},
                ) as response:
                    if response.status_code != 200:
                        break
                    content_type = (
                        response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    )
                    raw = bytearray()
                    async for chunk in response.aiter_bytes(chunk_size=65536):
                        if len(raw) + len(chunk) > 2 * 1024 * 1024:
                            raise ValueError
                        raw.extend(chunk)
                if content_type in {"image/png", "image/jpeg"}:
                    fmt = "PNG" if content_type == "image/png" else "JPEG"
                    await asyncio.to_thread(validate_image, bytes(raw), fmt)
                    return bytes(raw), content_type
                body = json.loads(raw)
            except (
                httpx.HTTPError,
                OSError,
                SyntaxError,
                ValueError,
                Image.DecompressionBombError,
            ):
                break
            if not isinstance(body, dict) or body.get("errcode") not in (40001, 40014, 42001):
                break
            if attempt == 0:
                token = await self._access_token(failed_token=token)
            else:
                async with self._lock:
                    if self._token and self._token[0] == token:
                        self._token = None
        raise APIError(502, "WECHAT_CODE_UNAVAILABLE", "WeChat code generation failed")


def validate_image(data, fmt):
    with Image.open(BytesIO(data), formats=[fmt]) as img:
        if max(img.size) > 2048 or getattr(img, "is_animated", False):
            raise ValueError
        img.verify()
    with Image.open(BytesIO(data), formats=[fmt]) as img:
        img.load()


def new_referral_code() -> str:
    return "AG" + secrets.token_hex(6).upper()
