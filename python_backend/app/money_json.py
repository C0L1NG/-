"""Preserve decimal tokens before FastAPI validates financial request bodies."""

import json
from decimal import Decimal, InvalidOperation

from fastapi import Request
from fastapi.routing import APIRoute


def decimal_json(raw: bytes):
    try:
        return json.loads(raw, parse_float=Decimal)
    except (ValueError, InvalidOperation) as exc:
        raise json.JSONDecodeError("Invalid financial JSON", "", 0) from exc


class DecimalRequest(Request):
    async def json(self):
        return decimal_json(await self.body())


class FinancialRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            return await handler(DecimalRequest(request.scope, request.receive))

        return handle
