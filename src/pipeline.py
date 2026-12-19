"""Orquestrador do case: PDF -> IA/regras -> HITL -> XLSX -> n8n.

Uso típico:
    python -m src.pipeline --offline
    python -m src.pipeline --offline --dry-run
    python -m src.pipeline --dispatch-n8n
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import time
import uuid
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from . import __version__
from .db import SupabaseClient, SupabaseError, persistir_execucao
from .exporter import exportar_xlsx
from .extractor import extract_pdf
from .memory import SessionMemory
from .models import ExecutionMetrics
from .n8n_bridge import N8nBridge, build_payload
from .reconciler import reconcile
from .security import validar_payload

logger = logging.getLogger("pipeline")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extrai, reconcilia e exporta a tabela de preços com governança HITL"
    )
    parser.add_argument("--pdf", default="data/Case_IA_Tabela_de_Precos_Exemplo.pdf")
    parser.add_argument("--output", default="output/tabela_precos_padronizada.xlsx")
    parser.add_argument("--payload", default="output/n8n_payload.json")
    parser.add_argument("--fixture-dir", default="data", help="Onde está lancamentos_2027_fixture.json")
    parser.add_argument("--offline", action="store_true", help="Não chama IA; usa fixture revisada na pág. 5")
    parser.add_argument("--provider", default=os.getenv("LLM_PROVIDER", "openrouter"))
    parser.add_argument("--model", default=os.getenv("LLM_MODEL", "google/gemini-2.5-flash"))
    parser.add_argument(
        "--base-url",
        default=os.getenv("LLM_BASE_URL", "https://openrouter.ai/api/v1"),
    )
    parser.add_argument("--api-key", default=os.getenv("LLM_API_KEY"))
    parser.add_argument("--timeout", type=float, default=float(os.getenv("LLM_TIMEOUT", "60")))
    parser.add_argument(
        "--custo-por-1k",
        type=Decimal,
        default=Decimal(os.getenv("LLM_COST_PER_1K_TOKENS_USD", "0.0005")),
    )
    parser.add_argument("--webhook", default=os.getenv("N8N_WEBHOOK_URL"), help="Webhook do n8n")
    parser.add_argument("--dispatch-n8n", action="store_true", help="Envia o payload ao n8n")
    parser.add_argument("--dry-run", action="store_true", help="Grava o payload sem chamar o n8n")
    parser.add_argument(
        "--data-referencia",
        default=None,
        help="AAAA-MM-DD para vigência promocional (default: vigência do PDF)",
    )
    parser.add_argument("--sem-memoria", action="store_true", help="Desativa memória Redis de sessão")
    parser.add_argument("--sem-db", action="store_true", help="Não persiste no Supabase")
    parser.add_argument("--run-id", default=None, help="ID explícito do run (auditoria)")
    parser.add_argument("--log-level", default="INFO")
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    inicio = time.perf_counter()
    referencia = date.fromisoformat(args.data_referencia) if args.data_referencia else None
    memoria = None if args.sem_memoria else SessionMemory()

    extracao = extract_pdf(
        args.pdf,
        fixture_dir=args.fixture_dir,
        usar_llm=not args.offline,
        provedor=args.provider,
        modelo=args.model,
        base_url=args.base_url,
        api_key=args.api_key,
        timeout=args.timeout,
        custo_por_1k_tokens_usd=args.custo_por_1k,
        memory=memoria,
    )
    resultado = reconcile(extracao, referencia)

    latencia_total = int((time.perf_counter() - inicio) * 1000)
    metrics = ExecutionMetrics(
        versao_pipeline=__version__,
        arquivo_pdf=extracao.metadata.arquivo_origem,
        sha256_pdf=extracao.metadata.sha256_arquivo,
        provedor_vision=extracao.provedor_vision or "none",
        modelo_vision=extracao.modelo_vision or "none",
        latencia_total_ms=latencia_total,
        latencia_vision_ms=extracao.latencia_vision_ms,
        custo_estimado_usd=extracao.custo_estimado_usd or Decimal("0"),
        modo="offline" if args.offline else "padrao",
        contagens=resultado.contagens,
        avisos=extracao.avisos,
    )

    destino = exportar_xlsx(extracao, resultado, metrics, args.output)

    run_id = args.run_id or str(uuid.uuid4())
    payload = build_payload(resultado, metrics, plano=str(destino), run_id=run_id)
    payload_validado, eventos_guardrail = validar_payload(payload)
    logger.info(
        "Guardrails: %s evento(s); payload validado para %s itens",
        len(eventos_guardrail),
        len(payload_validado.itens_revisao),
    )

    persistencia: dict[str, int] = {}
    if not args.sem_db and os.getenv("SUPABASE_URL") and os.getenv("SUPABASE_SERVICE_KEY"):
        try:
            persistencia = persistir_execucao(SupabaseClient(), extracao, resultado, metrics, run_id=run_id)
            logger.info("Supabase: %s", persistencia)
        except SupabaseError as exc:
            logger.warning("Supabase não persistiu (%s); pipeline segue com XLSX", exc)

    caminho_payload = Path(args.payload)
    caminho_payload.parent.mkdir(parents=True, exist_ok=True)
    caminho_payload.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    logger.info("Payload HITL salvo: %s", caminho_payload)

    if args.dispatch_n8n or args.dry_run:
        bridge = N8nBridge(
            webhook_url=args.webhook,
            timeout=float(os.getenv("N8N_TIMEOUT", "20")),
        )
        resposta = bridge.enviar(payload, dry_run=args.dry_run)
        logger.info(
            "Dispatch n8n: modo=%s sucesso=%s mensagem=%s",
            resposta.modo,
            resposta.sucesso,
            resposta.mensagem,
        )

    c = resultado.contagens
    print("\n=== RESUMO ===")
    print(f"Planilha:        {destino}")
    print(f"Payload:         {caminho_payload}")
    print(f"Linhas:          {c.total_linhas}")
    print(f"VERDE/AMARELO/VERMELHO: {c.verde}/{c.amarelo}/{c.vermelho}")
    print(
        f"Erratas/Anomalias/Ausentes/Sob consulta: "
        f"{c.erratas_aplicadas}/{c.anomalias_preco}/{c.precos_ausentes}/{c.sob_consulta}"
    )
    print(f"Descontinuações/Promoções/Lançamentos: {c.descontinuacoes}/{c.promocoes}/{c.lancamentos}")
    print(f"Alerta fiscal 2027: {c.alertas_fiscais} linhas")
    print(f"Supabase:        {persistencia or 'não configurado'}")
    print(f"Sessão multimodal: {extracao.paginas_cache_hit or 'sem cache hit'}")
    print(f"Latência total:  {latencia_total} ms")
    print(f"Concluído em:    {datetime.now().isoformat(timespec='seconds')}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
