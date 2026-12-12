import asyncio

import httpx
import pytest

from app.errors import APIError
from app.wechat import WechatClient


@pytest.mark.asyncio
@pytest.mark.parametrize("recover", [True, False])
async def test_expired_poster_token_has_one_retry_and_shared_refresh(recover):
    requests = []
    tokens = 0

    async def reply(request):
        nonlocal tokens
        if request.url.path == "/cgi-bin/token":
            tokens += 1
            return httpx.Response(200, json={"access_token": f"token-{tokens}"})
        used = request.url.params["access_token"]
        requests.append(used)
        await asyncio.sleep(0)
        if used == "token-1" or not recover:
            return httpx.Response(200, json={"errcode": 42001})
        return httpx.Response(200, content=b"image-content", headers={"Content-Type": "image/png"})

    module = WechatClient("test", "test")
    await module.http.aclose()
    module.http = httpx.AsyncClient(transport=httpx.MockTransport(reply))
    try:
        result = await asyncio.gather(
            *(module.get_unlimited_code("r=test", "pages/home/index") for _ in range(3)),
            return_exceptions=True,
        )
        assert tokens == 2
        assert requests.count("token-1") == requests.count("token-2") == 3
        if recover:
            assert result == [(b"image-content", "image/png")] * 3
        else:
            assert all(
                isinstance(item, APIError) and item.code == "WECHAT_CODE_UNAVAILABLE"
                for item in result
            )
    finally:
        await module.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(503, text="unavailable"),
        httpx.Response(200, text="invalid"),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"access_token": 123}),
        httpx.Response(200, json={"access_token": "bad", "expires_in": "invalid"}),
        httpx.Response(200, json={"access_token": "bad", "expires_in": True}),
    ],
)
async def test_malformed_token_is_not_cached_and_next_poster_recovers(response):
    replies = iter(
        [
            response,
            httpx.Response(200, json={"access_token": "ok", "expires_in": 7200}),
            httpx.Response(200, content=b"png", headers={"Content-Type": "image/png"}),
        ]
    )
    module = WechatClient("test", "test")
    await module.http.aclose()
    module.http = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: next(replies)))
    try:
        with pytest.raises(APIError) as error:
            await module.get_unlimited_code("r=test", "pages/home/index")
        assert error.value.status_code == 502 and error.value.code == "WECHAT_TOKEN_UNAVAILABLE"
        assert await module.get_unlimited_code("r=test", "pages/home/index") == (
            b"png",
            "image/png",
        )
    finally:
        await module.close()
