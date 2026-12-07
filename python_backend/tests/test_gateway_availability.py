from types import SimpleNamespace

import httpx
import pytest

from app.errors import APIError
from app.operations import health_state
from app.wechat import WechatClient


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,payload,expected",
    [
        (503, {}, 502),
        (200, {"errcode": -1}, 502),
        (200, [], 502),
        (200, {"errcode": 40029}, 401),
        (200, {"errcode": 40163}, 401),
    ],
)
async def test_wechat_outage_does_not_revoke_local_session(status, payload, expected):
    client = WechatClient("app", "private")
    await client.close()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(status, json=payload))
    ) as transport:
        client.http = transport
        with pytest.raises(APIError) as error:
            await client.code2session("one-time-code")
        assert error.value.status_code == expected


def test_first_failed_audit_is_distinguished_from_worker_never_started():
    assert health_state(None, 90) == "unavailable"
    assert (
        health_state(SimpleNamespace(last_error="TimeoutError", last_success_at=None), 90)
        == "degraded"
    )
