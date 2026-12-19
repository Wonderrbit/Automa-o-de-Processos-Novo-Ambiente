# Novo Ambiente — Extração de Tabelas de Preços com IA e Conferência Humana

Case prático para **Analista de IA e Automação de Processos**. Entrada: PDF de
fornecedor (todo mês, layouts diferentes). Saída: planilha padronizada com
`produto`, `variação`, `preço`, trilha de auditoria e fila de revisão humana.

**Fonte da verdade:** o workflow ativo no n8n. O repositório contém o export
auditado desse workflow e, separadamente, um protótipo local em Python usado
para reproduzir a entrega sem depender de n8n, internet ou credenciais.

---

## 1. Resumo executivo

| Item | Estado |
|---|---|
| Fluxo ativo | `Novo Ambiente - Extracao Tabela Precos 2027` — 16 nós, publicado |
| Onde a IA entra | Nó **AI Agent** com Gemini via OpenRouter, lendo o PDF binário (`passthroughBinaryPdfs`), `temperature=0` e parser estruturado |
| Onde a regra entra | Nó Code `Regras deterministicas (erratas + HITL)` — corrige errata, detecta anomalia, marca lacunas e vigência |
| Onde o humano entra | Aba `2_Fila_Revisao_HITL` da planilha gerada no Google Sheets |
| Memória de sessão | Redis Chat Memory dentro do agente (chave = ID do arquivo no Drive) |
| Persistência/observabilidade | Google Drive + Google Sheets (3 abas); Supabase existe apenas no protótipo local |
| Protótipo local | `src/pipeline.py` gera o XLSX offline, com os mesmosguardrails e regras |
| Entregável | `tabela_precos_padronizada.xlsx` + este repositório + documentação de discovery |

Resultado de referência (PDF de exemplo): **104 linhas · 90 VERDE · 13 AMARELO ·
1 VERMELHO · 1 errata aplicada · 1 anomalia · 2 preços ausentes · 2 "sob
consulta" · 1 descontinuação · 1 promoção · 7 lançamentos**.

---

## 2. Arquitetura de produção (n8n)

```mermaid
flowchart LR
  A["Tool Trigger<br/>email · nome · pacote · metodo · valor"] --> B["Google Drive<br/>buscar PDF"]
  B --> C["Google Drive<br/>download"]
  C --> D["AI Agent<br/>Agente Multimodal - Extrair tabela"]
  D --> M["Gemini 3.5 Flash Lite<br/>OpenRouter · temperature 0"]
  D --> R["Redis Chat Memory<br/>sessão por arquivo"]
  D --> P["Parser estruturado<br/>JSON"]
  D --> E["Regras determinísticas<br/>erratas · anomalias · HITL"]
  E --> F["Google Sheets<br/>criar planilha · 3 abas"]
  F --> G["Google Drive<br/>mover arquivo"]
  G --> H["Aba 1: Resumo Executivo"]
  G --> I["Aba 2: Fila Revisão HITL"]
  G --> J["Aba 3: Catálogo Padronizado"]
```

### Decisões de desenho

1. **IA não decide preço.** O agente transcreve o que está impresso, inclusive
   `—`, `sob consulta` e a seção "Correções desta edição". Toda correção é
   determinística, no nó Code.
2. **Valores brutos são preservados.** `valor_bruto_pdf` convive com
   `preco_extraido_pdf` e `preco_reconciliado`; nada é sobrescrito sem auditoria.
3. **Humano tem fila explícita.** `VERMELHO` bloqueia; `AMARELO` pede
   confirmação; `VERDE` segue. A decisão vive na aba `2_Fila_Revisao_HITL`.
4. **Sessão e custo são observáveis.** Redis guarda o histórico da sessão por
   arquivo; a planilha registra resumo e revisão.
5. **Reforma tributária é alerta, não cálculo.** As regras vivas contêm
   estimativas CBS/IBS; não são imposto definitivo.

> Export auditado, com credenciais e IDs redacionados:
> `n8n/workflow-agente-multimodal.live.json`. Foi comparado ao workflow ativo
> via MCP (somente leitura) e é idêntico.

---

## 3. Por que existe um protótipo Python separado

O n8n é o fluxo que roda sozinho. O protótipo em `src/` existe para:

- reproduzir a entrega **offline** (`--offline --dry-run`), sem n8n/chave de IA;
- servir como prova executável para avaliadores que só receberam o PDF;
- concentrar os guardrails e as regras em código testável (`pytest`).

Ele **não** substitui nem alimenta o workflow ativo. É camada complementar de
validação, não arquitetura de produção.

```
src/extractor.py   → PDF → registros brutos (PyMuPDF + Structured Outputs)
src/reconciler.py  → erratas, anomalias, flags HITL, alerta fiscal
src/security.py    → Pydantic strict, HMAC, anti-SSRF, PII, prompt injection
src/exporter.py    → XLSX com 4 abas
src/pipeline.py    → orquestração CLI
```

---

## 4. Mapa de arquivos — o que faz sentido e por quê

| Caminho | Papel | Relação com o n8n ativo |
|---|---|---|
| `n8n/workflow-agente-multimodal.live.json` | Export do workflow publicado | **É o fluxo ativo** |
| `mcp/n8n-mcp-setup.md` | Config MCP, estado real, troubleshooting | Documentação do fluxo ativo |
| `docs/discovery-e-governanca.md` | Stakeholders, KPIs, RACI, semáforo | Entregável de discovery |
| `docs/seguranca-e-dados.md` | Guardrails, RLS, threat model | Base dos controles (Supabase é opcional) |
| `data/Case_IA_Tabela_de_Precos_Exemplo.pdf` | PDF do case | Mesmo insumo usado no Drive |
| `data/lancamentos_2027_fixture.json`, `data/extracao_pdf_fixture.json` | Snapshots para modo offline/teste | Apenas protótipo local |
| `contracts/payload.schema.ts`, `validate.ts`, `package.json` | Contrato Zod espelho do parser estruturado | Contrato do agente, não runtime no n8n Cloud |
| `src/models.py`, `extractor.py`, `reconciler.py`, `exporter.py`, `pipeline.py` | Protótipo local | Complementar, não é o fluxo ativo |
| `src/security.py`, `src/memory.py` | Guardrails e memória Redis do protótipo | Equivalem aos controles do agente |
| `src/db.py`, `supabase/migrations/001_init.sql` | Persistência opcional do protótipo | **Não usada** pelo workflow ativo (que usa Sheets) |
| `src/n8n_bridge.py` | Cliente webhook genérico do protótipo | **Não é** o disparo do fluxo ativo |
| `tests/` | 35 testes: protótipo, guardrails e aderência ao export do n8n | Garante que as regras não regressam e que o repo não se desalinha do fluxo |
| `.env.example`, `requirements.txt`, `pyproject.toml`, `.gitignore` | Config, dependências e qualidade | Suporte ao protótipo |
| `output/.gitkeep` | Diretório de saída versionado | Saída local |

Removidos: workflow HITL separado e a proposta inicial com Webhook/Supabase,
porque **não existem mais** no n8n.

---

## 5. Discovery e governança (resumo)

- **Stakeholders:** Operações, Comercial, Contabilidade/Tributário, TI/ERP,
  fornecedor e lojistas.
- **KPIs:** processamento de ~4 h para ≤ 15 min; cobertura 100% das linhas;
  rastreabilidade 100% do valor bruto; 0 anomalias publicadas sem aprovação.
- **RACI:** Responsável = Analista de IA/Automação; Aprovador = Gestor de
  Processos; Consultados = Comercial e Contabilidade.
- **Semáforo:** VERDE publica; AMARELO confirma; VERMELHO bloqueia.

Detalhes em `docs/discovery-e-governanca.md`.

---

## 6. Segurança e disclaimer fiscal

- **Defesa em profundidade:** prompt injection guard, PII redaction, allowlist
  anti-SSRF, path guard, HMAC opcional, parser estruturado e regras
  determinísticas. Não é garantia absoluta — ver `docs/seguranca-e-dados.md`.
- **Fiscal:** documento fictício. A transição IBS/CBS e a revisão do IPI em 2027
  exigem validação contábil/ERP. Estimativas presentes no fluxo não são apuração
  de tributo e não substituem profissional habilitado.

---

## 7. Entrega e demo

**Links para o formulário**
- Código: `https://github.com/Wonderrbit/Automa-o-de-Processos-Novo-Ambiente`
- Fluxo n8n: `<URL_DO_WORKFLOW>` (preenchida no momento da entrega)

**Artefatos**
- Planilha: `output/tabela_precos_padronizada.xlsx` (4 abas).
- Apresentação: este README + `docs/discovery-e-governanca.md` + diagrama Mermaid.
- Resumo de ferramentas: n8n, OpenRouter/Gemini, Redis, Google Drive/Sheets,
  PyMuPDF, Pydantic, Zod, openpyxl, pytest/ruff/mypy.

**Roteiro de 20 minutos**

| Tempo | Fala |
|---|---|
| 0–3 | Problema: PDF todo mês, digitação manual, risco de erro |
| 3–6 | Discovery: quem entrevistar, KPIs, RACI |
| 6–10 | Diagrama do n8n: Drive → agente → regras → Sheets |
| 10–13 | Regras ao vivo: CAM-01 7.490→7.940; JAT-02 1.389 bloqueado |
| 13–16 | Planilha: 4 abas, fila HITL, auditoria |
| 16–18 | Segurança e fiscal: IA transcreve, humano decide, imposto não é calculado |
| 18–20 | Links, próximos passos e perguntas |

**Comandos locais**

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python -m src.pipeline --offline --dry-run
python -m pytest -q
ruff check . && ruff format --check . && mypy src
```

---

## 8. Como testar

### 8.1 Protótipo local — executável por qualquer avaliador

```powershell
python -m pytest -q
python -m pytest -q tests/test_reconciler.py -v
python -m src.pipeline --offline --dry-run
```

Esses testes cobrem **o protótipo Python**: extração do PDF, erratas, anomalia
do JAT-02, vigência do ALE-65, lacunas e guardrails. Eles **não** chamam o n8n
e não substituem o teste do workflow ao vivo.

### 8.2 Aderência ao n8n — testes do export

`tests/test_workflow_export.py` valida que o repositório continua fiel ao
workflow ativo: nome, 16 nós, cadeia de conexões, agente com parser estruturado,
memória Redis, modelo Gemini via OpenRouter, três abas do Sheets e credenciais
redacionadas.

```powershell
python -m pytest -q tests/test_workflow_export.py -v
```

Se o workflow mudar no n8n, atualize
`n8n/workflow-agente-multimodal.live.json` via MCP (`get_workflow_details`,
`detailLevel=full`) e rode esse teste antes de commitar.

### 8.3 Workflow ao vivo no n8n

1. Abra o workflow no n8n e clique em **Execute workflow**.
2. Preencha os campos do `Tool Trigger` (`email`, `nome`, `pacote`, `metodo`, `valor`).
3. Confirme que o Google Drive localiza `Case_IA_Tabela_de_Precos_Exemplo (1).pdf`
   e que o nó de download entrega o binário ao agente.
4. Verifique no Google Sheets as abas `1_Resumo_Executivo`,
   `2_Fila_Revisao_HITL` e `3_Catalogo_Padronizado`.
5. Via MCP na IDE, use `search_workflow_executions` e
   `get_workflow_execution` para ler status/erros; use `get_workflow_details`
   para comparar com o export versionado.

**Critérios de aceite:** agente retorna JSON com `registros`; regras mantêm
CAM-01 em 7.940,00 e JAT-02 como `VERMELHO` sem alterar 1.389,00; planilha com
as três abas. Se o nó do agente falhar com `resource not found`, o modelo
OpenRouter configurado está indisponível — isso é ajuste de configuração no
nó, não falha das regras.

---

## 9. Qualidade

`pytest`: 35 testes · `ruff`: limpo · `mypy`: limpo. Nenhuma chave, URL de
instância ou ID de credencial está versionado; `.env` é ignorado pelo Git.
