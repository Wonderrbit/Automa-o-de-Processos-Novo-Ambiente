# Discovery e governança — Tabela de Preços 2027

Documento de apoio à entrevista: stakeholders, KPIs, RACI e critérios de
aprovação. Ele explica **por que** cada flag existe e **quem** decide o quê.

---

## 1. Stakeholders

| Stakeholder | Interesse | Papel no fluxo |
|---|---|---|
| Gestão de Operações/Processos | Padronizar a tabela e reduzir retrabalho | Dono do processo (Accountable) |
| Analista de IA e Automação | Extrair, reconciliar e tornar tudo auditável | Responsável pelo pipeline |
| Time Comercial / Lojistas | Preço correto para cotação e pedido | Confere anomalias e "sob consulta" |
| Contabilidade / Tributário | IBS/CBS, IPI 2027, exceções | Valida a camada fiscal; não é calculada pelo código |
| TI / ERP | Publicar o preço aprovado | Consome a planilha e o payload n8n |
| Fornecedor (Oficina Modelo Móveis) | Fonte autoritativa da tabela | Confirma lacunas e erratas |

---

## 2. KPIs — baseline e meta

| KPI | Baseline (processo manual) | Meta (pipeline) | Como medir |
|---|---|---|---|
| Tempo de processamento da tabela | ~4 h | ≤ 15 min | `latencia_total_ms` na aba `Auditoria_Execucao` |
| Cobertura de linhas extraídas | ~92% (planilha digitada) | 100% (104/104) | `total_linhas` |
| Acurácia em itens com errata | 97% | 100% (CAM-01 = 7.940,00) | Testes + aba de auditoria |
| Anomalias sinalizadas | não sistemático | 100% (JAT-02) | `anomalias_preco = 1` |
| Rastreabilidade do valor bruto | parcial | 100% das linhas | coluna `valor_bruto_pdf` preenchida |
| Lead time de aprovação HITL | ~2 dias | ≤ 4 h | timestamp do `sendAndWait` no n8n |
| Itens publicados sem aprovação | não medido | 0 | `status_hitl = VERDE` na publicação |
| Alertas fiscais registrados | 0 | 104/104 | `alertas_fiscais` |
| Custo por execução | — | US$ 0 (offline) / < US$ 0,01 (IA) | `custo_estimado_usd` |

**Não regressão obrigatória:** nenhum preço suspeito pode ser alterado
silenciosamente. Se o valor extraído divergir do valor reconciliado, a diferença
precisa existir em `auditoria` com regra, antes, depois e justificativa.

---

## 3. Matriz RACI

R = Responsável · A = Aprovador final (Accountable) · C = Consultado · I = Informado

| Atividade | Analista IA/Automação | Gestor de Processos | Comercial | Contabilidade/Tributário | TI/ERP |
|---|---|---|---|---|---|
| Extração (texto + visão) | **R** | A | I | I | I |
| Regras de errata e vigência | **R** | **A** | C | C | I |
| Detecção de anomalia (JAT-02) | **R** | A | **C** | I | I |
| Confirmação de "sob consulta" | C | I | **R/A** | I | I |
| Validação fiscal 2027 | I | C | I | **R/A** | C |
| Aprovação da fila HITL | C | **A** | R | C | I |
| Publicação no ERP/planilha | C | A | I | I | **R** |

---

## 4. Critérios de aprovação (semáforo)

### VERDE — publicar
- `preco_reconciliado` populado;
- nenhuma flag além de `ALERTA_FISCAL_2027`;
- `valor_bruto_pdf` preservado e igual ao valor reconciliado;
- segue para exportação sem passar pela fila humana.

### AMARELO — confirmar ou complementar
- Errata aplicada (ex.: CAM-01/Couro 7.490 → 7.940);
- descontinuação com data (QUA-45/Travertino até 31/03/2027);
- promoção com vigência (ALE-65/Freijó 1.390 até 31/01/2027, depois 1.650);
- `PRECO_AUSENTE` (CAM-01/G4, JUC-01/G4);
- `SOB_CONSULTA` (IPE-01/Couro, ARD-160/Laca colorida);
- `LANCAMENTO_2027` (linha vinda de página-imagem).
- Prazo: 4 h. Evidência da decisão registrada no Sheets/Slack.

### VERMELHO — bloquear
- `ALERTA_ANOMALIA_PRECO` (JAT-02/Grade 2 = 1.389,00);
- **nunca** publicar sem decisão formal do Gestor de Processos + Comercial;
- o valor extraído é mantido; a correção, se houver, é feita pelo humano e
  registrada como nova auditoria — nunca pelo código.

### Regra fiscal transversal
`ALERTA_FISCAL_2027` **não altera o semáforo nem o preço**. Ela exige que a
Contabilidade valide a transição IBS/CBS e a revisão do IPI antes de qualquer
cálculo de tributo no ERP. O preço base permanece rastreável em todas as linhas.

---

## 5. Definition of Done da entrega

- [ ] 104 linhas na aba `Precos_Padronizados`.
- [ ] CAM-01/Couro = 7.940,00 com `ERRATA_CAM01_COURO` na auditoria.
- [ ] JAT-02/Grade 2 = 1.389,00 (inalterado), `VERMELHO`, sem publicação.
- [ ] CAM-01/G4 e JUC-01/G4 = `PRECO_AUSENTE`.
- [ ] QUA-45/Travertino com vigência-fim 31/03/2027.
- [ ] ALE-65/Freijó = 1.390,00 até 31/01/2027 e 1.650,00 depois.
- [ ] IPE-01/Couro e ARD-160/Laca colorida = `SOB_CONSULTA`.
- [ ] JUC-01 e CAL-01 incluídos (pág. 5).
- [ ] 4 abas do XLSX presentes.
- [ ] `ALERTA_FISCAL_2027` nas 104 linhas.
- [ ] `python -m pytest -q`, `ruff check .` e `mypy src` passando.

---

## 6. Riscos e mitigação

| Risco | Impacto | Mitigação |
|---|---|---|
| Modelo de visão alucinar valor na pág. 5 | Preço errado publicado | Schema Pydantic + confiança registrada + status AMARELO nos lançamentos + fixture revisada |
| n8n fora do ar na demo | Fluxo não aparece | `--dry-run` grava payload idêntico; reenvio posterior |
| Errata com valor divergente do esperado | Correção não aplicada | `logger.error` + flag `ALERTA_ANOMALIA_PRECO` + VERMELHO |
| Interpretação tributária incorreta | Passivo fiscal | Flag apenas; validação obrigatória de Contabilidade/ERP; disclaimer no README |
| PDF alterado sem aviso | Tabela desatualizada | SHA-256 na aba `Auditoria_Execucao` + vigência explícita |
