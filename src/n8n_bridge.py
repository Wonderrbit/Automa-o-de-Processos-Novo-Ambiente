"""Cliente webhook para disparar a fila HITL no n8n.

Sem internet ou com o n8n fora do ar, use ``dry_run=True`` ou a flag
``--dry-run``: o payload é gravado em disco com o mesmo formato e pode ser
reenviado depois (ou colado no node Webhook do n8n).
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any

import requests

from .models import ExecutionMetrics, FlagHITL, ReconciliationResult, StatusHITL

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class N8nResponse:
    sucesso: bool
    status_http: int | None
    mensagem: str
    modo: str
    caminho_payload: Path | None = None


def _serializar(item: Any) -> Any:
    if hasattr(item, "model_dump"):
        return item.model_dump(mode="json")
    if isinstance(item, Decimal):
        return str(item)
    if isinstance(item, Enum):
        return item.value
    if isinstance(item, (date, datetime)):
        return item.isoformat()
    if isinstance(item, list):
        return [_serializar(v) for v in item]
    if isinstance(item, dict):
        return {k: _serializar(v) for k, v in item.items()}
    return item


def build_payload(
    resultado: ReconciliationResult,
    metrics: ExecutionMetrics,
    *,
    plano: str = "output/tabela_precos_padronizada.xlsx",
    run_id: str | None = None,
) -> dict[str, Any]:
    """Monta o JSON enviado ao Webhook do n8n."""
    revisao = [r for r in resultado.rows if r.status_hitl in {StatusHITL.AMARELO, StatusHITL.VERMELHO}]
    return _serializar(
        {
            "event": "tabela_precos.reconciliada",
            "run_id": run_id or str(uuid.uuid4()),
            "timestamp": datetime.now(UTC).isoformat(),
            "origem": "novo-ambiente-price-case",
            "resumo": {
                "total_linhas": resultado.contagens.total_linhas,
                "verde": resultado.contagens.verde,
                "amarelo": resultado.contagens.amarelo,
                "vermelho": resultado.contagens.vermelho,
                "itens_para_revisao": len(revisao),
            },
            "itens_revisao": [
                {
                    "codigo": r.codigo,
                    "produto": r.produto,
                    "variacao": r.variacao,
                    "status_hitl": r.status_hitl.value,
                    "flags": r.flags,
                    "valor_bruto_pdf": r.valor_bruto_pdf,
                    "preco_extraido_pdf": r.preco_extraido_pdf,
                    "preco_reconciliado": r.preco_reconciliado,
                    "motivo_alerta": r.motivo_alerta,
                    "sugestao_revisao": r.sugestao_revisao,
                    "pagina_origem": r.pagina_origem,
                    "auditoria": r.auditoria,
                }
                for r in revisao
            ],
            "erratas_aplicadas": [
                {
                    "codigo": a.codigo,
                    "variacao": a.variacao,
                    "regra": a.regra,
                    "valor_antes": a.valor_antes,
                    "valor_depois": a.valor_depois,
                    "justificativa": a.justificativa,
                }
                for a in resultado.auditoria
                if a.regra.startswith("ERRATA")
            ],
            "fiscal_2027": {
                "flag": FlagHITL.ALERTA_FISCAL_2027.value,
                "registrado_em_todas_as_linhas": resultado.contagens.alertas_fiscais,
                "orientacao": "Validar IBS/CBS, IPI 2027, ZFM, Imposto Seletivo e cálculo por fora com contabilidade/ERP. Não calcular imposto definitivo sem base legal.",
            },
            "metricas": {
                "provedor_vision": metrics.provedor_vision,
                "modelo_vision": metrics.modelo_vision,
                "latencia_total_ms": metrics.latencia_total_ms,
                "custo_estimado_usd": str(metrics.custo_estimado_usd),
                "modo": metrics.modo,
            },
            "planilha": plano,
        }
    )


class N8nBridge:
    """Envia o payload para um Webhook do n8n com fallback local."""

    def __init__(
        self,
        webhook_url: str | None = None,
        timeout: float = 20.0,
        destino_dry_run: str | Path = "output/n8n_payload_dry_run.json",
    ) -> None:
        self.webhook_url = webhook_url or os.getenv("N8N_WEBHOOK_URL", "")
        self.timeout = timeout
        self.destino_dry_run = Path(destino_dry_run)

    def enviar(self, payload: dict[str, Any], *, dry_run: bool = False) -> N8nResponse:
        if dry_run or not self.webhook_url:
            return self._gravar_local(payload, dry_run)
        try:
            resposta = requests.post(
                self.webhook_url,
                json=payload,
                timeout=self.timeout,
                headers={"Content-Type": "application/json"},
            )
            resposta.raise_for_status()
            logger.info("Payload enviado ao n8n: HTTP %s", resposta.status_code)
            return N8nResponse(
                sucesso=True,
                status_http=resposta.status_code,
                mensagem=resposta.text[:500] or "webhook aceito",
                modo="n8n",
            )
        except requests.RequestException as exc:
            logger.warning("Falha no webhook n8n (%s); gravando fallback local", exc)
            resposta_local = self._gravar_local(payload, True)
            return N8nResponse(
                sucesso=False,
                status_http=None,
                mensagem=f"Falha no n8n ({type(exc).__name__}: {exc}). Payload salvo localmente.",
                modo="fallback",
                caminho_payload=resposta_local.caminho_payload,
            )

    def _gravar_local(self, payload: dict[str, Any], dry_run: bool) -> N8nResponse:
        self.destino_dry_run.parent.mkdir(parents=True, exist_ok=True)
        self.destino_dry_run.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
        )
        modo = "dry-run" if dry_run else "sem-url"
        logger.info("Payload salvo (%s): %s", modo, self.destino_dry_run)
        return N8nResponse(
            sucesso=True,
            status_http=None,
            mensagem=f"Payload gravado localmente ({modo}); nenhuma chamada de rede.",
            modo=modo,
            caminho_payload=self.destino_dry_run,
        )


def main() -> None:
    """CLI para reenviar um payload salvo: python -m src.n8n_bridge ..."""
    import argparse

    parser = argparse.ArgumentParser(description="Reenvia payload HITL para o n8n")
    parser.add_argument("--payload", required=True, help="JSON salvo pelo pipeline")
    parser.add_argument("--webhook", default=None, help="URL do Webhook (ou env N8N_WEBHOOK_URL)")
    parser.add_argument("--dry-run", action="store_true", help="Não faz chamada de rede")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    payload = json.loads(Path(args.payload).read_text(encoding="utf-8"))
    resposta = N8nBridge(args.webhook).enviar(payload, dry_run=args.dry_run)
    print(f"modo={resposta.modo} sucesso={resposta.sucesso} msg={resposta.mensagem}")


if __name__ == "__main__":  # pragma: no cover
    main()
