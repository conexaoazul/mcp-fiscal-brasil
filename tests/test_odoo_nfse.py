"""Testes da integração Odoo/NFS-e (Odoo simulado via httpx.MockTransport)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from mcp_fiscal_brasil._core import settings
from mcp_fiscal_brasil.odoo import (
    OdooClient,
    OdooConfigError,
    OdooRPCError,
    odoo_nfse_corrigir_reenviar,
    odoo_nfse_diagnosticar,
    odoo_nfse_emitir,
    odoo_nfse_pendencias,
    odoo_nfse_status,
)
from mcp_fiscal_brasil.odoo.nfse import descricao_segura

NOTA_ERRO = {
    "id": 7,
    "asaas_id": "inv_000000000001",
    "number": False,
    "asaas_nf_status": "ERROR",
    "status_description": "Retorno da prefeitura: Código L0",
    "last_error_message": False,
    "value": 212.5,
    "date": "2026-12-09",
    "partner_id": [501, "CLIENTE EXEMPLO LTDA"],
    "company_id": [3, "Empresa Exemplo"],
    "invoice_id": [1001, "INV/2026/00001"],
    "sale_order_id": False,
    "pdf_url": False,
    "xml_url": False,
    "asaas_status_changed_at": "2026-12-10 10:00:00",
}


class FakeOdoo:
    """Odoo de mentira: responde login e execute_kw e registra as chamadas."""

    def __init__(
        self, notas: list[dict[str, Any]] | None = None, fatura: dict[str, Any] | None = None
    ):
        self.notas = notas if notas is not None else [dict(NOTA_ERRO)]
        self.fatura = fatura
        self.calls: list[tuple[str, str, list[Any]]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        params = body["params"]
        if params["service"] == "common":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": 7})
        _db, _uid, _key, model, method, args, _kwargs = params["args"]
        self.calls.append((model, method, args))
        result: Any = None
        if model == "asaas.nfse" and method == "search_read":
            result = self.notas
        elif model == "asaas.nfse" and method == "action_fix_and_resend":
            self.notas = [dict(self.notas[0], asaas_nf_status="SYNCHRONIZED")]
            result = {"type": "ir.actions.client"}
        elif model == "account.move" and method == "search_read":
            result = [self.fatura] if self.fatura else []
        elif model == "account.move" and method == "action_open_nfse_link_diagnostic":
            result = {"res_id": 99}
        elif model == "asaas.nfse.link.diagnostic" and method == "read":
            result = [
                {
                    "result": "ready",
                    "message": "Pronto",
                    "transaction_id": [11, "TX0001"],
                    "remote_summary": False,
                    "can_link": True,
                }
            ]
        elif model == "account.move" and method == "action_emit_asaas_nfse":
            result = True
        elif method == "boom":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "error": {"message": "Odoo Server Error", "data": {"message": "Acesso negado"}},
                },
            )
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

    def client(self) -> OdooClient:
        return OdooClient(
            url="https://odoo.test",
            db="db",
            login="bot",
            api_key="segredo",
            transport=httpx.MockTransport(self.handler),
        )

    def writes(self) -> list[str]:
        return [
            m
            for _model, m, _a in self.calls
            if m in ("action_fix_and_resend", "action_emit_asaas_nfse")
        ]


@pytest.fixture
def write_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "odoo_nfse_allow_write", True)


@pytest.fixture
def write_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "odoo_nfse_allow_write", False)


async def test_cliente_sem_configuracao_falha_claro() -> None:
    with pytest.raises(OdooConfigError):
        await OdooClient(url="", db="", login="", api_key="").uid()


async def test_cliente_exige_https() -> None:
    with pytest.raises(OdooConfigError):
        await OdooClient(url="http://odoo.exemplo.com", db="d", login="l", api_key="k").uid()


async def test_erro_do_odoo_vira_excecao_sem_vazar_chave() -> None:
    fake = FakeOdoo()
    with pytest.raises(OdooRPCError) as exc:
        await fake.client().execute("x", "boom")
    assert "Acesso negado" in str(exc.value)
    assert "segredo" not in str(exc.value)


async def test_status_por_asaas_id() -> None:
    notas = await odoo_nfse_status(asaas_id="inv_000000000001", client=FakeOdoo().client())
    assert notas[0]["status"] == "ERROR"
    assert notas[0]["fatura_id"] == 1001
    assert notas[0]["cliente"] == "CLIENTE EXEMPLO LTDA"


async def test_status_valida_entrada() -> None:
    with pytest.raises(ValueError):
        await odoo_nfse_status(asaas_id="pay_123", client=FakeOdoo().client())
    with pytest.raises(ValueError):
        await odoo_nfse_status(client=FakeOdoo().client())


async def test_pendencias_separa_erro_e_presas() -> None:
    fake = FakeOdoo()
    resultado = await odoo_nfse_pendencias(client=fake.client())
    assert resultado["em_erro"][0]["asaas_id"] == "inv_000000000001"
    dominios = [args[0] for model, method, args in fake.calls if method == "search_read"]
    assert ("asaas_nf_status", "=", "SYNCHRONIZED") in [tuple(d) for d in dominios[1]]


async def test_diagnosticar_so_le() -> None:
    fake = FakeOdoo()
    resultado = await odoo_nfse_diagnosticar(1001, client=fake.client())
    assert resultado["resultado"] == "ready" and resultado["pode_vincular"] is True
    assert fake.writes() == []
    assert "action_link_transaction" not in [m for _x, m, _a in fake.calls]


async def test_reenviar_sem_confirmar_devolve_previa(write_on: None) -> None:
    fake = FakeOdoo()
    resultado = await odoo_nfse_corrigir_reenviar("inv_000000000001", client=fake.client())
    assert resultado["executado"] is False and "previa" in resultado
    assert fake.writes() == []


async def test_reenviar_com_escrita_desligada_nao_executa(write_off: None) -> None:
    fake = FakeOdoo()
    resultado = await odoo_nfse_corrigir_reenviar(
        "inv_000000000001", confirmar=True, client=fake.client()
    )
    assert resultado["executado"] is False
    assert "ODOO_NFSE_ALLOW_WRITE" in resultado["como_executar"]
    assert fake.writes() == []


async def test_reenviar_com_as_duas_travas_executa(write_on: None) -> None:
    fake = FakeOdoo()
    resultado = await odoo_nfse_corrigir_reenviar(
        "inv_000000000001", confirmar=True, client=fake.client()
    )
    assert resultado["executado"] is True
    assert fake.writes() == ["action_fix_and_resend"]
    assert resultado["nota"]["status"] == "SYNCHRONIZED"


async def test_reenviar_recusa_nota_que_nao_esta_em_erro(write_on: None) -> None:
    fake = FakeOdoo(notas=[dict(NOTA_ERRO, asaas_nf_status="AUTHORIZED", number="20")])
    resultado = await odoo_nfse_corrigir_reenviar(
        "inv_000000000001", confirmar=True, client=fake.client()
    )
    assert resultado["executado"] is False
    assert fake.writes() == []


FATURA = {
    "id": 1001,
    "name": "INV/2026/00001",
    "partner_id": [501, "CLIENTE EXEMPLO LTDA"],
    "company_id": [3, "Empresa Exemplo"],
    "amount_total": 212.5,
    "state": "posted",
    "move_type": "out_invoice",
    "invoice_date": "2026-12-09",
}


async def test_emitir_bloqueia_quando_ja_existe_nota(write_on: None) -> None:
    fake = FakeOdoo(fatura=FATURA)
    resultado = await odoo_nfse_emitir(1001, confirmar=True, client=fake.client())
    assert resultado["executado"] is False
    assert resultado["previa"]["bloqueios"]
    assert fake.writes() == []


async def test_emitir_bloqueia_fatura_em_rascunho(write_on: None) -> None:
    fake = FakeOdoo(notas=[], fatura=dict(FATURA, state="draft"))
    resultado = await odoo_nfse_emitir(1001, confirmar=True, client=fake.client())
    assert resultado["executado"] is False
    assert fake.writes() == []


async def test_emitir_com_as_duas_travas_chama_o_botao_do_odoo(write_on: None) -> None:
    fake = FakeOdoo(notas=[dict(NOTA_ERRO, asaas_nf_status="CANCELED")], fatura=FATURA)
    resultado = await odoo_nfse_emitir(1001, confirmar=True, client=fake.client())
    assert resultado["executado"] is True
    assert fake.writes() == ["action_emit_asaas_nfse"]


def test_descricao_segura() -> None:
    assert descricao_segura("Módulo — parcela 3/4 “SO0001”") == 'Modulo - parcela 3/4 "SO0001"'


def test_ferramentas_registradas() -> None:
    from mcp_fiscal_brasil.server import app

    nomes = {t.name for t in __import__("asyncio").run(app.list_tools())}
    assert {
        "odoo_nfse_status",
        "odoo_nfse_pendencias",
        "odoo_nfse_diagnosticar",
        "odoo_nfse_corrigir_reenviar",
        "odoo_nfse_emitir",
    } <= nomes
