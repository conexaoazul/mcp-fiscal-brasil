"""Ferramentas de NFS-e sobre o Odoo (módulo blue_payment_asaas_nfse, emissão via Asaas).

Leitura é livre. Escrita (emitir, corrigir e reenviar) exige DUAS travas:
``ODOO_NFSE_ALLOW_WRITE=true`` no servidor e ``confirmar=True`` na chamada.
Sem as duas, a ferramenta só devolve a prévia do que faria.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Any

from mcp_fiscal_brasil._core import settings

from .client import OdooClient

NFSE_MODEL = "asaas.nfse"
NFSE_FIELDS = [
    "asaas_id",
    "number",
    "asaas_nf_status",
    "status_description",
    "last_error_message",
    "value",
    "date",
    "partner_id",
    "company_id",
    "invoice_id",
    "sale_order_id",
    "pdf_url",
    "xml_url",
    "asaas_status_changed_at",
]
STUCK_SYNC_HOURS = 2
_ASAAS_ID = re.compile(r"^inv_[A-Za-z0-9]+$")
_CHAR_MAP = {
    chr(0x2014): "-",
    chr(0x2013): "-",
    chr(0x2018): "'",
    chr(0x2019): "'",
    chr(0x201C): '"',
    chr(0x201D): '"',
}


class OdooWriteBlockedError(PermissionError):
    """Escrita no Odoo bloqueada pela configuração do servidor."""


def _client(client: OdooClient | None) -> OdooClient:
    return client or OdooClient()


def _m2o(value: Any) -> str | None:
    if isinstance(value, list) and len(value) == 2:
        return str(value[1])
    return None


def _m2o_id(value: Any) -> int | None:
    if isinstance(value, list) and value:
        return int(value[0])
    return None


def _resumo(rec: dict[str, Any]) -> dict[str, Any]:
    return {
        "id_odoo": rec.get("id"),
        "asaas_id": rec.get("asaas_id") or None,
        "numero": rec.get("number") or None,
        "status": rec.get("asaas_nf_status") or None,
        "motivo": rec.get("status_description") or rec.get("last_error_message") or None,
        "valor": rec.get("value"),
        "data": rec.get("date") or None,
        "cliente": _m2o(rec.get("partner_id")),
        "empresa": _m2o(rec.get("company_id")),
        "fatura": _m2o(rec.get("invoice_id")),
        "fatura_id": _m2o_id(rec.get("invoice_id")),
        "pedido": _m2o(rec.get("sale_order_id")),
        "pdf": rec.get("pdf_url") or None,
        "xml": rec.get("xml_url") or None,
        "status_desde": rec.get("asaas_status_changed_at") or None,
    }


def _ascii(texto: str) -> str:
    for src, dst in _CHAR_MAP.items():
        texto = texto.replace(src, dst)
    texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", texto).strip()


def _escrita_liberada(confirmar: bool) -> bool:
    return bool(settings.odoo_nfse_allow_write and confirmar)


async def odoo_nfse_status(
    asaas_id: str | None = None,
    fatura_id: int | None = None,
    numero: str | None = None,
    client: OdooClient | None = None,
) -> list[dict[str, Any]]:
    """Consulta NFS-e no Odoo por id do Asaas (inv_...), id da fatura ou número da nota."""
    domain: list[Any]
    if asaas_id:
        if not _ASAAS_ID.match(asaas_id.strip()):
            raise ValueError("asaas_id deve ter o formato inv_XXXX")
        domain = [("asaas_id", "=", asaas_id.strip())]
    elif fatura_id:
        domain = [("invoice_id", "=", int(fatura_id))]
    elif numero:
        domain = [("number", "=", numero.strip())]
    else:
        raise ValueError("informe asaas_id, fatura_id ou numero")
    registros = await _client(client).search_read(NFSE_MODEL, domain, NFSE_FIELDS, limit=20)
    return [_resumo(r) for r in registros]


async def odoo_nfse_pendencias(
    limite: int = 50, client: OdooClient | None = None
) -> dict[str, Any]:
    """Lista NFS-e que precisam de atenção: em ERRO ou processando há mais de 2 h."""
    limite = max(1, min(int(limite), 200))
    corte = (datetime.now(UTC) - timedelta(hours=STUCK_SYNC_HOURS)).strftime("%Y-%m-%d %H:%M:%S")
    odoo = _client(client)
    erros = await odoo.search_read(
        NFSE_MODEL,
        [("asaas_nf_status", "=", "ERROR"), ("asaas_status_changed_at", "!=", False)],
        NFSE_FIELDS,
        limit=limite,
        order="asaas_status_changed_at desc",
    )
    presas = await odoo.search_read(
        NFSE_MODEL,
        [("asaas_nf_status", "=", "SYNCHRONIZED"), ("asaas_status_changed_at", "<", corte)],
        NFSE_FIELDS,
        limit=limite,
        order="asaas_status_changed_at asc",
    )
    return {
        "em_erro": [_resumo(r) for r in erros],
        "processando_ha_mais_de_2h": [_resumo(r) for r in presas],
        "observacao": "Notas antigas sem data de mudança de status não entram (sem alerta retroativo).",
    }


async def odoo_nfse_diagnosticar(
    fatura_id: int, client: OdooClient | None = None
) -> dict[str, Any]:
    """Roda o diagnóstico de vínculo fatura x transação do Odoo. Não emite e não vincula nada."""
    odoo = _client(client)
    acao = await odoo.execute(
        "account.move", "action_open_nfse_link_diagnostic", [[int(fatura_id)]]
    )
    wizard_id = int((acao or {}).get("res_id") or 0)
    if not wizard_id:
        return {"resultado": None, "mensagem": "O Odoo não devolveu o diagnóstico."}
    dados = await odoo.execute(
        "asaas.nfse.link.diagnostic",
        "read",
        [[wizard_id], ["result", "message", "transaction_id", "remote_summary", "can_link"]],
    )
    item = (dados or [{}])[0]
    return {
        "resultado": item.get("result"),
        "mensagem": item.get("message"),
        "transacao": _m2o(item.get("transaction_id")),
        "asaas": item.get("remote_summary") or None,
        "pode_vincular": bool(item.get("can_link")),
    }


async def odoo_nfse_corrigir_reenviar(
    asaas_id: str, confirmar: bool = False, client: OdooClient | None = None
) -> dict[str, Any]:
    """Corrige e reenvia uma NFS-e em ERRO no mesmo registro do Asaas (botão 'Corrigir e reenviar')."""
    odoo = _client(client)
    notas = await odoo_nfse_status(asaas_id=asaas_id, client=odoo)
    if not notas:
        raise ValueError(f"NFS-e {asaas_id} não encontrada no Odoo")
    nota = notas[0]
    if nota["status"] != "ERROR":
        return {
            "executado": False,
            "nota": nota,
            "motivo": "Só notas em ERRO podem ser reenviadas.",
        }
    previa = {
        "acao": f"PUT invoices/{asaas_id} + POST authorize (mesmo registro, sem nota nova)",
        "nota": nota,
        "ajustes": [
            "descrição do serviço convertida para ASCII",
            "nbsCode, taxSituationCode, taxClassificationCode e operationIndicatorCode dentro de taxes",
            "data de competência = hoje",
        ],
    }
    if not _escrita_liberada(confirmar):
        return {"executado": False, "previa": previa, "como_executar": _como_liberar()}
    await odoo.execute(NFSE_MODEL, "action_fix_and_resend", [[nota["id_odoo"]]])
    atualizada = await odoo_nfse_status(asaas_id=asaas_id, client=odoo)
    return {"executado": True, "nota": atualizada[0] if atualizada else nota}


async def odoo_nfse_emitir(
    fatura_id: int, confirmar: bool = False, client: OdooClient | None = None
) -> dict[str, Any]:
    """Emite a NFS-e de uma fatura pelo Odoo (mesmo botão 'Emitir NFS-e' da tela)."""
    odoo = _client(client)
    faturas = await odoo.search_read(
        "account.move",
        [("id", "=", int(fatura_id))],
        ["name", "partner_id", "company_id", "amount_total", "state", "move_type", "invoice_date"],
        limit=1,
    )
    if not faturas:
        raise ValueError(f"Fatura {fatura_id} não encontrada")
    fatura = faturas[0]
    existentes = [
        n
        for n in await odoo_nfse_status(fatura_id=int(fatura_id), client=odoo)
        if n["status"] != "CANCELED"
    ]
    bloqueios: list[str] = []
    if fatura.get("move_type") != "out_invoice" or fatura.get("state") != "posted":
        bloqueios.append("a fatura precisa ser de cliente e estar lançada")
    if existentes:
        ativas = ", ".join(str(n["asaas_id"] or n["numero"]) for n in existentes)
        bloqueios.append(f"já existe NFS-e ativa para esta fatura: {ativas}")
    previa = {
        "fatura": fatura.get("name"),
        "cliente": _m2o(fatura.get("partner_id")),
        "empresa": _m2o(fatura.get("company_id")),
        "valor": fatura.get("amount_total"),
        "bloqueios": bloqueios,
        "nfse_existentes": existentes,
    }
    if bloqueios:
        return {"executado": False, "previa": previa}
    if not _escrita_liberada(confirmar):
        return {"executado": False, "previa": previa, "como_executar": _como_liberar()}
    await odoo.execute("account.move", "action_emit_asaas_nfse", [[int(fatura_id)]])
    return {
        "executado": True,
        "previa": previa,
        "nfse": await odoo_nfse_status(fatura_id=int(fatura_id), client=odoo),
    }


def _como_liberar() -> str:
    if not settings.odoo_nfse_allow_write:
        return "Escrita desligada no servidor (ODOO_NFSE_ALLOW_WRITE=false). Peça a liberação ao responsável."
    return "Revise a prévia e chame de novo com confirmar=true."


def descricao_segura(texto: str) -> str:
    """Prévia local de como a descrição chega à prefeitura (mesma regra do Odoo)."""
    return _ascii(texto)
