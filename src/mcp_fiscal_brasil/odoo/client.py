"""Cliente JSON-RPC mínimo para Odoo 17+ (autenticação por chave de API)."""

from __future__ import annotations

import itertools
from typing import Any

import httpx

from mcp_fiscal_brasil._core import get_logger, settings

logger = get_logger(__name__)


class OdooConfigError(RuntimeError):
    """Integração Odoo não configurada (ODOO_URL, ODOO_DB, ODOO_LOGIN, ODOO_API_KEY)."""


class OdooRPCError(RuntimeError):
    """Erro devolvido pelo Odoo (UserError, AccessError, ValidationError...)."""


class OdooClient:
    """Executa ``execute_kw`` no Odoo com o usuário da chave de API.

    A chave nunca aparece em logs nem nas mensagens de erro.
    """

    def __init__(
        self,
        url: str | None = None,
        db: str | None = None,
        login: str | None = None,
        api_key: str | None = None,
        timeout: float | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.url = (url if url is not None else settings.odoo_url).rstrip("/")
        self.db = db if db is not None else settings.odoo_db
        self.login = login if login is not None else settings.odoo_login
        self._api_key = api_key if api_key is not None else settings.odoo_api_key
        self._timeout = timeout if timeout is not None else settings.odoo_timeout
        self._transport = transport
        self._uid: int | None = None
        self._ids = itertools.count(1)

    @property
    def configured(self) -> bool:
        return bool(self.url and self.db and self.login and self._api_key)

    def _require_config(self) -> None:
        if not self.configured:
            raise OdooConfigError(
                "Integração Odoo não configurada: defina ODOO_URL, ODOO_DB, ODOO_LOGIN e ODOO_API_KEY."
            )
        if not self.url.lower().startswith(("https://", "http://localhost", "http://127.0.0.1")):
            raise OdooConfigError("ODOO_URL deve usar https:// (a chave de API trafega no corpo).")

    async def _call(self, service: str, method: str, *args: Any) -> Any:
        payload = {
            "jsonrpc": "2.0",
            "method": "call",
            "id": next(self._ids),
            "params": {"service": service, "method": method, "args": list(args)},
        }
        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            response = await client.post(self.url + "/jsonrpc", json=payload)
        response.raise_for_status()
        body = response.json()
        if body.get("error"):
            data = body["error"].get("data") or {}
            message = data.get("message") or body["error"].get("message") or "erro desconhecido"
            raise OdooRPCError(str(message))
        return body.get("result")

    async def uid(self) -> int:
        self._require_config()
        if self._uid is None:
            uid = await self._call("common", "login", self.db, self.login, self._api_key)
            if not uid:
                raise OdooConfigError("Login no Odoo recusado (confira ODOO_LOGIN e ODOO_API_KEY).")
            self._uid = int(uid)
        return self._uid

    async def execute(
        self,
        model: str,
        method: str,
        args: list[Any] | None = None,
        kwargs: dict[str, Any] | None = None,
    ) -> Any:
        uid = await self.uid()
        return await self._call(
            "object",
            "execute_kw",
            self.db,
            uid,
            self._api_key,
            model,
            method,
            args or [],
            kwargs or {},
        )

    async def search_read(
        self,
        model: str,
        domain: list[Any],
        fields: list[str],
        limit: int = 50,
        order: str | None = None,
    ) -> list[dict[str, Any]]:
        kwargs: dict[str, Any] = {"fields": fields, "limit": limit}
        if order:
            kwargs["order"] = order
        result = await self.execute(model, "search_read", [domain], kwargs)
        return list(result or [])
