"""Cliente Supabase (REST) para persistência, auditoria e observabilidade.

Credenciais vêm de variáveis de ambiente. Nunca são gravadas no repositório.
Falha de rede gera exceção: nenhum dado é inventado para "preencher" a lacuna.
"""

from __future__ import annotations

import logging
import os
from datetime import UTC, datetime
from typing import Any

import requests

from .models import ExecutionMetrics, ReconciliationResult

logger = logging.getLogger(__name__)


class SupabaseError(RuntimeError):
    """Falha de persistência; o chamador decide como tratar."""


class SupabaseClient:
    def __init__(
        self,
        base_url: str | None = None,
        chave: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        url_efetiva = base_url or os.getenv("SUPABASE_URL") or ""
        chave_efetiva = chave or os.getenv("SUPABASE_SERVICE_KEY") or os.getenv("SUPABASE_KEY") or ""
        self.base_url: str = url_efetiva.rstrip("/")
        self.chave: str = chave_efetiva
        self.timeout = timeout
        if not self.base_url or not self.chave:
            raise SupabaseError("SUPABASE_URL e SUPABASE_SERVICE_KEY são obrigatórios")

    @property
    def _headers(self) -> dict[str, str]:
        return {
            "apikey": self.chave,
            "Authorization": f"Bearer {self.chave}",
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        }

    def _request(
        self, metodo: str, tabela: str, *, params: dict[str, Any] | None = None, json: Any = None
    ) -> Any:
        try:
            resposta = requests.request(
                metodo,
                f"{self.base_url}/rest/v1/{tabela}",
                headers=self._headers,
                params=params,
                json=json,
                timeout=self.timeout,
            )
            resposta.raise_for_status()
            return resposta.json() if resposta.text else []
        except requests.RequestException as exc:
            logger.error("Falha Supabase em %s: %s", tabela, type(exc).__name__)
            raise SupabaseError(f"Supabase indisponível ({tabela})") from exc

    def inserir(self, tabela: str, registros: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not registros:
            return []
        return self._request("POST", tabela, json=registros)

    def consultar(
        self, tabela: str, *, colunas: str = "*", filtros: dict[str, str] | None = None
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"select": colunas}
        params.update(filtros or {})
        return self._request("GET", tabela, params=params)


def _para_json(valor: Any) -> Any:
    if hasattr(valor, "model_dump"):
        return valor.model_dump(mode="json")
    if isinstance(valor, list):
        return [_para_json(v) for v in valor]
    if isinstance(valor, dict):
        return {k: _para_json(v) for k, v in valor.items()}
    return valor


def persistir_execucao(
    cliente: SupabaseClient,
    extracao: Any,
    resultado: ReconciliationResult,
    metrics: ExecutionMetrics,
    *,
    run_id: str,
) -> dict[str, int]:
    """Persiste run, linhas, auditoria e observabilidade em uma única chamada lógica."""
    agora = datetime.now(UTC).isoformat()
    run = {
        "run_id": run_id,
        "pdf_sha256": extracao.metadata.sha256_arquivo,
        "arquivo_pdf": extracao.metadata.arquivo_origem,
        "modo": metrics.modo,
        "provedor_vision": metrics.provedor_vision,
        "modelo_vision": metrics.modelo_vision,
        "latencia_total_ms": metrics.latencia_total_ms,
        "custo_estimado_usd": str(metrics.custo_estimado_usd),
        "contagens": _para_json(resultado.contagens),
        "avisos": metrics.avisos,
        "iniciado_em": extracao.iniciado_em.isoformat(),
        "finalizado_em": agora,
    }
    cliente.inserir("pipeline_runs", [run])

    linhas = []
    for row in resultado.rows:
        item = row.model_dump(mode="json")
        item["run_id"] = run_id
        item["alerta_fiscal_2027"] = bool("ALERTA_FISCAL_2027" in row.flags)
        item.pop("auditoria", None)
        linhas.append(item)
    cliente.inserir("price_rows", linhas)

    eventos = []
    for entry in resultado.auditoria:
        item = entry.model_dump(mode="json")
        item["run_id"] = run_id
        eventos.append(item)
    cliente.inserir("audit_events", eventos)

    observabilidade = [
        {
            "run_id": run_id,
            "level": "WARNING" if metrics.avisos else "INFO",
            "event": "pipeline.execucao",
            "node_name": "pipeline",
            "message": f"{metrics.contagens.total_linhas} linhas processadas",
            "payload": _para_json(metrics.contagens),
        }
    ]
    cliente.inserir("observability_events", observabilidade)

    return {
        "pipeline_runs": 1,
        "price_rows": len(linhas),
        "audit_events": len(eventos),
        "observability_events": len(observabilidade),
    }
