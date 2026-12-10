"""Integração com Odoo (JSON-RPC) para operar NFS-e emitidas pelo módulo blue_payment_asaas_nfse."""

from .client import OdooClient, OdooConfigError, OdooRPCError
from .nfse import (
    OdooWriteBlockedError,
    odoo_nfse_corrigir_reenviar,
    odoo_nfse_diagnosticar,
    odoo_nfse_emitir,
    odoo_nfse_pendencias,
    odoo_nfse_status,
)

__all__ = [
    "OdooClient",
    "OdooConfigError",
    "OdooRPCError",
    "OdooWriteBlockedError",
    "odoo_nfse_corrigir_reenviar",
    "odoo_nfse_diagnosticar",
    "odoo_nfse_emitir",
    "odoo_nfse_pendencias",
    "odoo_nfse_status",
]
