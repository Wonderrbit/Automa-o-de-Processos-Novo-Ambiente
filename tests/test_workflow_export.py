"""Testes de aderência entre o repositório e o workflow ativo do n8n.

O export é redacionado (credenciais e IDs), então o teste valida estrutura,
conexões e parâmetros — não segredos.
"""

import json
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
EXPORT = RAIZ / "n8n" / "workflow-agente-multimodal.live.json"

NOS_ESPERADOS = {
    "Tool Trigger",
    "Preparar Aba 1 - Resumo",
    "Gravar Aba 1 - Resumo",
    "Preparar Aba 2 - HITL",
    "Gravar Aba 2 - HITL",
    "Preparar Aba 3 - Catalogo",
    "Gravar Aba 3 - Catalogo",
    "Search files and folders1",
    "Download file1",
    "Agente Multimodal - Extrair tabela1",
    "Gemini multimodal (OpenRouter)1",
    "Memoria de sessao Redis1",
    "Parser estruturado1",
    "Regras deterministicas (erratas + HITL)1",
    "Create spreadsheet1",
    "Move file1",
}

CADEIA = [
    ("Tool Trigger", "Search files and folders1"),
    ("Search files and folders1", "Download file1"),
    ("Download file1", "Agente Multimodal - Extrair tabela1"),
    ("Agente Multimodal - Extrair tabela1", "Regras deterministicas (erratas + HITL)1"),
    ("Regras deterministicas (erratas + HITL)1", "Create spreadsheet1"),
    ("Create spreadsheet1", "Move file1"),
    ("Move file1", "Preparar Aba 1 - Resumo"),
    ("Move file1", "Preparar Aba 2 - HITL"),
    ("Move file1", "Preparar Aba 3 - Catalogo"),
]


def carregar():
    return json.loads(EXPORT.read_text(encoding="utf-8"))


def no_por_nome(wf, nome):
    return next(n for n in wf["nodes"] if n["name"] == nome)


def test_export_e_o_workflow_ativo():
    wf = carregar()
    assert wf["name"] == "Novo Ambiente - Extracao Tabela Precos 2027"
    assert wf["active"] is True
    assert len(wf["nodes"]) == 16
    assert {n["name"] for n in wf["nodes"]} == NOS_ESPERADOS


def test_conexoes_correspondem_a_arquitetura():
    wf = carregar()
    pares = {
        (origem, destino.get("node"))
        for origem, destinos in wf["connections"].items()
        for saida in destinos.get("main", [])
        for destino in saida
    }
    for par in CADEIA:
        assert par in pares


def test_agente_multimodal_esta_configurado():
    wf = carregar()
    agente = no_por_nome(wf, "Agente Multimodal - Extrair tabela1")
    params = agente["parameters"]
    assert params["hasOutputParser"] is True
    assert params["options"]["passthroughBinaryPdfs"] is True

    modelo = no_por_nome(wf, "Gemini multimodal (OpenRouter)1")
    assert modelo["parameters"]["model"] == "google/gemini-3.5-flash-lite"
    assert modelo["parameters"]["options"]["temperature"] == 0

    memoria = no_por_nome(wf, "Memoria de sessao Redis1")
    assert memoria["parameters"]["sessionIdType"] == "customKey"

    parser = no_por_nome(wf, "Parser estruturado1")
    assert "registros" in parser["parameters"]["jsonSchemaExample"]


def test_planilha_tem_tres_abas_de_negocio():
    wf = carregar()
    Sheet = no_por_nome(wf, "Create spreadsheet1")
    abas = {s["title"] for s in Sheet["parameters"]["sheetsUi"]["sheetValues"]}
    assert abas == {
        "1_Resumo_Executivo",
        "2_Fila_Revisao_HITL",
        "3_Catalogo_Padronizado",
    }


def test_credenciais_estao_redacionadas():
    wf = carregar()
    bruto = EXPORT.read_text(encoding="utf-8")
    for no in wf["nodes"]:
        for cred in (no.get("credentials") or {}).values():
            assert cred["id"] == "<REDACTED>"
    assert "anxioussalmon" not in bruto
    assert "eyJ" not in bruto
