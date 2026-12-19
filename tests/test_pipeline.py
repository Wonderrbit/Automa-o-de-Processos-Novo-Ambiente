"""Testes de integração leves: extração, XLSX e payload n8n."""

import json
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook

from src.exporter import exportar_xlsx
from src.extractor import extract_pdf
from src.models import ExecutionMetrics, OrigemExtracao
from src.n8n_bridge import N8nBridge, build_payload
from src.reconciler import reconcile

RAIZ = Path(__file__).resolve().parents[1]
PDF = RAIZ / "data" / "Case_IA_Tabela_de_Precos_Exemplo.pdf"


def test_extracao_pdf_sem_rede():
    resultado = extract_pdf(PDF, usar_llm=False)
    assert len(resultado.registros) == 104
    assert resultado.metadata.paginas_imagem == [5]
    assert resultado.metadata.ipi_pdf_pct == Decimal("5")
    assert any(
        r.codigo in {"JUC-01", "CAL-01"} and r.origem_extracao == OrigemExtracao.FIXTURE_VISAO_REVISADA
        for r in resultado.registros
    )
    assert resultado.avisos


def test_exportacao_quatro_abas(tmp_path):
    extracao = extract_pdf(PDF, usar_llm=False)
    resultado = reconcile(extracao)
    metrics = ExecutionMetrics(
        arquivo_pdf=str(PDF),
        sha256_pdf=extracao.metadata.sha256_arquivo,
        modo="offline",
        contagens=resultado.contagens,
        avisos=extracao.avisos,
    )
    destino = exportar_xlsx(extracao, resultado, metrics, tmp_path / "tabela.xlsx")
    wb = load_workbook(destino)
    assert wb.sheetnames == [
        "Precos_Padronizados",
        "Fila_Conferencia_Humana",
        "Regras_e_Vigencia",
        "Auditoria_Execucao",
    ]
    precos = wb["Precos_Padronizados"]
    assert precos.max_row == 105
    assert [c.value for c in precos[1]][:5] == [
        "codigo",
        "produto",
        "variacao",
        "valor_bruto_pdf",
        "preco_reconciliado",
    ]
    fila = wb["Fila_Conferencia_Humana"]
    assert fila.max_row == 15
    regras = wb["Regras_e_Vigencia"]
    assert any("IBS/CBS" in str(c.value) for row in regras.iter_rows() for c in row)


def test_payload_n8n_serializavel(tmp_path):
    extracao = extract_pdf(PDF, usar_llm=False)
    resultado = reconcile(extracao)
    metrics = ExecutionMetrics(modo="offline", contagens=resultado.contagens)
    payload = build_payload(resultado, metrics)
    texto = json.dumps(payload, ensure_ascii=False)
    reconstruido = json.loads(texto)
    assert reconstruido["event"] == "tabela_precos.reconciliada"
    assert len(reconstruido["itens_revisao"]) == 14
    assert reconstruido["resumo"]["vermelho"] == 1
    assert reconstruido["fiscal_2027"]["flag"] == "ALERTA_FISCAL_2027"
    assert any(e["regra"] == "ERRATA_CAM01_COURO" for e in reconstruido["erratas_aplicadas"])


def test_dry_run_nao_faz_rede(tmp_path):
    bridge = N8nBridge(
        webhook_url="http://localhost:1/webhook-que-nao-existe",
        destino_dry_run=tmp_path / "payload.json",
    )
    resposta = bridge.enviar({"event": "teste"}, dry_run=True)
    assert resposta.sucesso
    assert resposta.modo == "dry-run"
    assert resposta.caminho_payload is not None
    assert resposta.caminho_payload.exists()
