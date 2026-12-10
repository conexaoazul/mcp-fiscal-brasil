"""Registro das ferramentas Odoo/NFS-e no servidor MCP."""

from __future__ import annotations

from typing import Any

from .nfse import (
    odoo_nfse_corrigir_reenviar,
    odoo_nfse_diagnosticar,
    odoo_nfse_emitir,
    odoo_nfse_pendencias,
    odoo_nfse_status,
)


def register(app: Any) -> None:
    """Registra as ferramentas de NFS-e do Odoo (blue_payment_asaas_nfse)."""

    @app.tool(
        name="odoo_nfse_status",
        description=(
            "Consulta NFS-e emitidas pelo Odoo (Asaas): status, número, motivo do erro, fatura, "
            "PDF e XML. Busca por asaas_id (inv_...), fatura_id ou numero. Somente leitura."
        ),
    )
    async def tool_odoo_nfse_status(
        asaas_id: str | None = None, fatura_id: int | None = None, numero: str | None = None
    ) -> list[dict[str, Any]]:
        return await odoo_nfse_status(asaas_id=asaas_id, fatura_id=fatura_id, numero=numero)

    @app.tool(
        name="odoo_nfse_pendencias",
        description=(
            "Lista NFS-e do Odoo que precisam de atenção: em ERRO na prefeitura ou processando "
            "há mais de 2 horas. Somente leitura."
        ),
    )
    async def tool_odoo_nfse_pendencias(limite: int = 50) -> dict[str, Any]:
        return await odoo_nfse_pendencias(limite=limite)

    @app.tool(
        name="odoo_nfse_diagnosticar",
        description=(
            "Diagnostica o vínculo fatura x transação Asaas antes de emitir: empresa, valor, CNPJ, "
            "duplicidade local e remota. Não emite nem vincula nada."
        ),
    )
    async def tool_odoo_nfse_diagnosticar(fatura_id: int) -> dict[str, Any]:
        return await odoo_nfse_diagnosticar(fatura_id=fatura_id)

    @app.tool(
        name="odoo_nfse_corrigir_reenviar",
        description=(
            "Corrige e reenvia uma NFS-e em ERRO no MESMO registro do Asaas (sem criar nota nova). "
            "Sem confirmar=true, devolve só a prévia. Exige ODOO_NFSE_ALLOW_WRITE=true no servidor."
        ),
    )
    async def tool_odoo_nfse_corrigir_reenviar(
        asaas_id: str, confirmar: bool = False
    ) -> dict[str, Any]:
        return await odoo_nfse_corrigir_reenviar(asaas_id=asaas_id, confirmar=confirmar)

    @app.tool(
        name="odoo_nfse_emitir",
        description=(
            "Emite a NFS-e de uma fatura lançada pelo Odoo (Asaas). Bloqueia se já houver nota "
            "ativa. Sem confirmar=true, devolve só a prévia. Exige ODOO_NFSE_ALLOW_WRITE=true."
        ),
    )
    async def tool_odoo_nfse_emitir(fatura_id: int, confirmar: bool = False) -> dict[str, Any]:
        return await odoo_nfse_emitir(fatura_id=fatura_id, confirmar=confirmar)
