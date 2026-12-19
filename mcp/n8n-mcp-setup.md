# n8n via MCP — conexão, teste e fallback local

Este guia mostra como conectar a IDE ao n8n via MCP para **disparar, validar e
apresentar** o fluxo HITL ao vivo, e como sobreviver a uma queda de internet ou
do n8n durante a entrevista.

## 1. Pré-requisitos

- n8n (self-hosted ou Cloud) com a API habilitada.
- Chave de API: **Settings → n8n API → Create an API key** (escopo de leitura e
  execução de workflows).
- URL base da API, ex.: `http://localhost:5678/api/v1` ou
  `https://seu-n8n.exemplo.com/api/v1`.
- Pacote MCP compatível com a API do n8n (ex.: `n8n-mcp` via `npx`).

> Nunca colem a chave da API no repositório. Use `.env` (já no `.gitignore`).

## 1.1 Conexão MCP (Antigravity / n8n Cloud)

> Os valores reais de URL e token ficam **fora deste repositório**, apenas na
> configuração global da IDE. Use os placeholders abaixo como guia.

- Servidor MCP HTTP: `https://<SUA_INSTANCIA_N8N>/mcp-server/http`
- Arquivo: `~/.gemini/config/mcp_config.json` (compartilhado pela IDE, pelo app
  desktop e pela CLI `agy`).
- Entrada: `n8n-mcp`, tipo `http`, com header `Authorization: Bearer <token>`.
- O token fica **somente** nesse arquivo global — nunca no repositório, nunca no
  `.env`, nunca em logs. Após salvar, reinicie a IDE/`agy` para carregar as tools.

Verificação feita por JSON-RPC direto ao endpoint:
`initialize` → `notifications/initialized` → `tools/list` retornou **62 ferramentas**
(`search_workflows`, `get_workflow_details`, `execute_workflow`, etc.). O token de
MCP **não** autoriza a REST API (`GET /api/v1/workflows` → 401): use as ferramentas
MCP, não a API REST.

### Regra de ouro — não alterar os workflows do outro projeto

A instância contém **308 workflows** do projeto `iadocontador`. Até aqui só foram
usadas ferramentas de leitura (`search_workflows`, `get_instance_context`,
`search_projects`). Buscas por `HITL`, `Tabela de Preços`, `novo-ambiente` e
`price-case` retornaram **0 resultados**: o workflow deste case ainda não existe
na instância e deve ser **criado como novo**, sem tocar nos existentes.

Nunca chamar, em IDs que não sejam deste case: `update_workflow`,
`archive_workflow`, `publish_workflow`, `unpublish_workflow`,
`move_workflows_to_folder`, `restore_workflow_version`, `delete_agent`, etc.

## 2. Configurar o servidor MCP na IDE

Exemplo de bloco `mcpServers` (o arquivo muda conforme a IDE; em opencode ele
fica em `~/.config/opencode/opencode.json` ou `.opencode/opencode.json`):

```json
{
  "mcpServers": {
    "n8n": {
      "command": "npx",
      "args": ["-y", "n8n-mcp"],
      "environment": {
        "N8N_API_URL": "http://localhost:5678/api/v1",
        "N8N_API_KEY": "cole_sua_chave_aqui"
      }
    }
  }
}
```

Para o fluxo desta pasta, o mais importante é a URL do **Webhook** (não a URL
da API). Ela vai em `.env`:

```env
N8N_WEBHOOK_URL=https://<SUA_INSTANCIA_N8N>/webhook/tabela-precos-hitl
LLM_API_KEY=
LLM_PROVIDER=openrouter
LLM_MODEL=google/gemini-2.5-flash
LLM_BASE_URL=https://openrouter.ai/api/v1
```

## 3. Importar e configurar o workflow

1. No n8n: **Workflows → Import from file** → `n8n/workflow-hitl-revisao.json`.
2. Configure as credenciais dos nós:
   - `Vermelho - Aprovação Slack` e `Amarelo - Aprovação Slack`: Slack.
   - `Vermelho - Registrar auditoria` e `Amarelo - Fila Sheets`: Google Sheets
     (substitua `GOOGLE_SHEETS_ID` e crie as abas `Auditoria_Vermelho` e
     `Fila_Conferencia`).
   - `Email - Resumo ao time`: SMTP.
3. Ative o workflow e copie a **Production webhook URL**.
4. Cole essa URL em `N8N_WEBHOOK_URL` no `.env`.

O desenho do workflow é:

```
Webhook → Preparar itens → Switch(status_hitl)
  ├─ VERMELHO → Sheets(auditoria) → Slack(sendAndWait: bloqueia) ─┐
  ├─ AMARELO  → Sheets(fila)      → Slack(sendAndWait: confirma) ─┼→ Merge → Email → Consolidação → Respond
   └─ VERDE    → NoOp ─────────────────────────────────────────────┘
```

### 3.1 Estado real do n8n (auditado via MCP, somente leitura)

Hoje existe **um único workflow** na instância, ativo:

| Campo | Valor |
|---|---|
| Nome | `Novo Ambiente - Extracao Tabela Precos 2027` |
| ID | `<ID_DO_WORKFLOW>` |
| Status | **ativo** |
| Nós | 16 |
| Credenciais | `Google Sheets account`, `Google Drive account`, `openrouter_cloudfy`, `redis_cloudfy` |
| Export no repo | `n8n/workflow-agente-multimodal.live.json` (credenciais e IDs redacionados) |

Cadeia real (lida de `get_workflow_details`, não deduzida):

```
Tool Trigger (email, nome, pacote, metodo, valor)
  → Search files and folders1 (Google Drive: "Case_IA_Tabela_de_Precos_Exemplo (1).pdf")
  → Download file1
  → Agente Multimodal - Extrair tabela1
       ├─ Gemini multimodal (OpenRouter)1 : google/gemini-3.5-flash-lite
       ├─ Memoria de sessao Redis1 (sessionKey = id do arquivo no Drive)
       └─ Parser estruturado1 (JSON)
  → Regras deterministicas (erratas + HITL)1
  → Create spreadsheet1 (Google Sheets: 1_Resumo_Executivo, 2_Fila_Revisao_HITL, 3_Catalogo_Padronizado)
  → Move file1 (Google Drive)
  → Preparar/Gravar Aba 1, 2 e 3 (Code + Google Sheets)
```

O agente usa `passthroughBinaryPdfs = true`, `temperature = 0` e parser
estruturado. A IA **transcreve**; erratas, anomalias e flags ficam no nó Code
determinístico. O workflow live contém estimativas CBS 10,5% / IBS 0,1% —
são **estimativas**, não cálculo tributário definitivo; o repositório mantém a
regra conservadora de `ALERTA_FISCAL_2027`.

> O workflow HITL criado anteriormente **não existe mais** na instância.
> `n8n/workflow-hitl-revisao.json` é referência histórica para importação
> manual, não o estado atual do n8n.
>
> `n8n/workflow-agente-multimodal.proposta-inicial.sdk.js` é a proposta com
> Webhook/Supabase/Convert-to-File que **não** foi a versão adotada no n8n.
> A fonte da verdade é o export `.live.json` acima.

## 4. Testar via MCP (ao vivo na entrevista)

Com o servidor MCP conectado, peça à IDE (linguagem natural):

- "Liste os workflows do n8n e me diga o ID de `HITL - Revisão de Tabela de Preços 2027`."
- "Mostre os nós e conexões desse workflow."
- "Execute o workflow com o payload de `output/n8n_payload.json` e me traga o
  JSON de consolidação."
- "Me mostre a execução mais recente e os itens que ficaram pendentes."

Para validar sem depender da IDE:

```bash
# dispara o pipeline e envia ao webhook configurado no .env
python -m src.pipeline --offline --dispatch-n8n

# reenvia um payload já salvo (útil após ajustar as credenciais)
python -m src.n8n_bridge --payload output/n8n_payload.json --webhook http://localhost:5678/webhook/tabela-precos-hitl
```

Também é possível testar o webhook com `curl`:

```bash
curl -X POST "http://localhost:5678/webhook/tabela-precos-hitl" ^
  -H "Content-Type: application/json" ^
  --data-binary "@output/n8n_payload.json"
```

## 5. Fallback local (internet/n8n oscilando)

O pipeline foi desenhado para **nunca travar a demo**:

| Situação | Comando | Resultado |
|---|---|---|
| Sem chave de IA | `python -m src.pipeline --offline` | Pág. 5 lida do fixture revisado; aviso registrado na `Auditoria_Execucao` |
| IA falhou no meio da chamada | comando padrão | `except` explícito → fixture + aviso; `origem_extracao=fixture_visao_revisada` |
| n8n fora do ar | `python -m src.pipeline --offline --dispatch-n8n` | Payload salvo em `output/n8n_payload_dry_run.json` com `modo=fallback` |
| Quero só simular | `python -m src.pipeline --offline --dry-run` | Nenhuma chamada de rede; payload idêntico ao enviado |

Depois, quando o n8n voltar:

```bash
python -m src.n8n_bridge --payload output/n8n_payload_dry_run.json --webhook %N8N_WEBHOOK_URL%
```

## 6. Roteiro de fala para a demo (30 s)

> "A IA entra apenas na página-imagem, com Structured Outputs validados por
> Pydantic. Tudo o mais é regra determinística e auditável: erratas, anomalia
> do JAT-02 e vigência do ALE-65. O integrante humano entra no Slack via
> `sendAndWait`; o VERMELHO bloqueia. O alerta fiscal 2027 está em todas as
> linhas, mas não altera o preço base — imposto definitivo só com base legal.
> Se o n8n cair, o `--dry-run` deixa o payload pronto para reenvio."

## 7. Troubleshooting

- **`404` no webhook**: workflow não ativo, ou URL de teste em vez de
  production (ou vice-versa).
- **Node Slack não aparece como `sendAndWait`**: versão do n8n antiga;
  substitua por "Send message" + node Wait/Manual approval temporário.
- **Erro de credencial no Sheets**: confirme o `documentId` e o compartilhamento
  da planilha com a conta de serviço.
- **Payload com `Decimal`**: use sempre `build_payload()`; ela serializa Decimals
  e datas antes do `json.dumps`.
