import { workflow, node, trigger, newCredential, expr, nodeJson, languageModel, memory, outputParser } from '@n8n/workflow-sdk';

const webhook = trigger({
  type: 'n8n-nodes-base.webhook',
  version: 2.1,
  config: {
    name: 'Webhook - Receber PDF',
    webhookId: 'analisar-tabela-precos-2027',
    parameters: {
      httpMethod: 'POST',
      path: 'analisar-tabela',
      responseMode: 'responseNode',
      options: { binaryData: true }
    }
  },
  output: [{ json: { body: { run_id: 'demo' } }, binary: { data: {} } }]
});

const parser = outputParser({
  type: '@n8n/n8n-nodes-langchain.outputParserStructured',
  version: 1.3,
  config: {
    name: 'Parser estruturado',
    parameters: {
      schemaType: 'fromJson',
      jsonSchemaExample: '{ "registros": [{ "codigo": "JAT-01", "produto": "Sofá Jatobá", "variacao": "Grade 1", "valor_bruto_pdf": "9.870,00", "pagina_origem": 2 }], "metadata": { "vigencia": "04/01/2027", "ipi_pdf_pct": 5, "regra_com_pct": 8, "erratas": ["CAM-01 couro 7.940,00"] } }'
    }
  }
});

const modelo = languageModel({
  type: '@n8n/n8n-nodes-langchain.lmChatOpenRouter',
  version: 1,
  config: {
    name: 'Gemini multimodal (OpenRouter)',
    credentials: { openRouterApi: newCredential('openrouter_cloudfy') },
    parameters: {
      model: 'google/gemini-2.5-flash',
      options: { temperature: 0, responseFormat: 'json_object', maxTokens: 12000, timeout: 180000 }
    }
  }
});

const memoria = memory({
  type: '@n8n/n8n-nodes-langchain.memoryRedisChat',
  version: 1.6,
  config: {
    name: 'Memoria de sessao Redis',
    credentials: { redis: newCredential('redis_cloudfy') },
    parameters: {
      sessionIdType: 'customKey',
      sessionKey: nodeJson(webhook, 'body.run_id'),
      sessionTTL: 86400,
      contextWindowLength: 3
    }
  }
});

const agente = node({
  type: '@n8n/n8n-nodes-langchain.agent',
  version: 3.1,
  config: {
    name: 'Agente Multimodal - Extrair tabela',
    parameters: {
      promptType: 'define',
      text: expr('Leia o PDF anexo. Transcreva TODAS as linhas de preço, preservando exatamente o valor impresso em valor_bruto_pdf (incluindo "—" e "sob consulta"). Use variacao = Grade 1..4 / Couro / acabamento conforme a tabela. Inclua a seção "Correções desta edição" em metadata.erratas. NÃO corrija, NÃO calcule e NÃO invente nada. Responda apenas o JSON estruturado.'),
      hasOutputParser: true,
      options: {
        systemMessage: 'Agente determinístico de extração. Nunca altere valores impressos. Nunca interprete regras de negócio; apenas transcreva.',
        maxIterations: 2,
        passthroughBinaryPdfs: true,
        passthroughBinaryImages: true,
        returnIntermediateSteps: false
      }
    },
    subnodes: { model: modelo, memory: memoria, outputParser: parser }
  },
  output: [{ json: { output: { registros: [], metadata: {} } } }]
});

const regras = node({
  type: 'n8n-nodes-base.code',
  version: 2,
  config: {
    name: 'Regras deterministicas (erratas + HITL)',
    parameters: {
      mode: 'runOnceForAllItems',
      jsCode: 'const item = $input.first().json;' + '\n' +
        'const out = (item && typeof item.output === "object" && item.output) ? item.output : (item || {});' + '\n' +
        'const brutos = Array.isArray(out.registros) ? out.registros : [];' + '\n' +
        'const runId = (item && item.run_id) || "sem-run-id";' + '\n' +
        'const rows = brutos.map((r) => {' + '\n' +
        '  const raw = String(r.valor_bruto_pdf ?? "").trim();' + '\n' +
        '  const limpo = raw.replace("R$", "").replace(/\s/g, "");' + '\n' +
        '  let preco = null;' + '\n' +
        '  if (/^\d{1,3}(\.\d{3})*(,\d{2})?$/.test(limpo)) preco = Number(limpo.replace(/\./g, "").replace(",", "."));' + '\n' +
        '  else if (/^\d{1,3}(\.\d{3})?$/.test(limpo)) preco = Number(limpo.replace(/\./g, ""));' + '\n' +
        '  return { codigo: String(r.codigo ?? ""), produto: String(r.produto ?? ""), variacao: String(r.variacao ?? ""), valor_bruto_pdf: raw, preco_extraido_pdf: preco, preco_reconciliado: preco, preco_base: preco, status_hitl: "VERDE", flags: ["ALERTA_FISCAL_2027"], motivo_alerta: "", alerta_fiscal_2027: "SIM - validar IBS/CBS e IPI 2027 com contabilidade/ERP", pagina_origem: Number(r.pagina_origem ?? 0), auditoria: [] };' + '\n' +
        '});' + '\n' +
        'const achar = (c, v) => rows.find((r) => r.codigo === c && r.variacao === v);' + '\n' +
        'const flag = (r, nome, motivo, status) => { if (!r.flags.includes(nome)) r.flags.push(nome); r.motivo_alerta = r.motivo_alerta ? r.motivo_alerta + " | " + motivo : motivo; if (status) r.status_hitl = status; };' + '\n' +
        'const cam = achar("CAM-01", "Couro");' + '\n' +
        'if (cam && cam.preco_reconciliado === 7490) { cam.preco_reconciliado = 7940; cam.preco_base = 7940; flag(cam, "ERRATA_APLICADA", "Errata pag.4: 7.490,00 corrigido para 7.940,00", "AMARELO"); cam.auditoria.push("ERRATA_CAM01_COURO:7490.00>7940.00"); }' + '\n' +
        'const qua = achar("QUA-45", "Travertino");' + '\n' +
        'if (qua) flag(qua, "DESCONTINUACAO", "Qua-45 Travertino sai de linha em 31/03/2027", "AMARELO");' + '\n' +
        'const ale = achar("ALE-65", "Freijó") || achar("ALE-65", "Freijo");' + '\n' +
        'if (ale) { ale.preco_pos_promocao = 1650; flag(ale, "PROMOCAO_VIGENCIA", "ALE-65 Freijo: promocional 1.390,00 ate 31/01/2027, depois 1.650,00", "AMARELO"); }' + '\n' +
        'for (const r of rows) {' + '\n' +
        '  if (r.preco_extraido_pdf === null) {' + '\n' +
        '    if (/sob consulta/i.test(r.valor_bruto_pdf)) flag(r, "SOB_CONSULTA", "Preco sob consulta: requer cotacao", "AMARELO");' + '\n' +
        '    else flag(r, "PRECO_AUSENTE", "Preco ausente: nao inferir valor", "AMARELO");' + '\n' +
        '  }' + '\n' +
        '}' + '\n' +
        'const familias = {};' + '\n' +
        'for (const r of rows) { const f = r.codigo.split("-")[0] + "/" + r.variacao; (familias[f] = familias[f] || []).push(r); }' + '\n' +
        'for (const chave in familias) {' + '\n' +
        '  const grupo = familias[chave].filter((r) => r.preco_reconciliado !== null).sort((a, b) => a.preco_reconciliado - b.preco_reconciliado);' + '\n' +
        '  if (grupo.length < 3) continue;' + '\n' +
        '  const mediana = grupo[Math.floor(grupo.length / 2)].preco_reconciliado;' + '\n' +
        '  for (const r of grupo) { if (mediana > 0 && (r.preco_reconciliado / mediana < 0.25 || r.preco_reconciliado / mediana > 4)) flag(r, "ALERTA_ANOMALIA_PRECO", "Anomalia: " + r.valor_bruto_pdf + " diverge da mediana " + mediana + ". Valor mantido.", "VERMELHO"); }' + '\n' +
        '}' + '\n' +
        'const contagens = { total: rows.length, verde: rows.filter((r) => r.status_hitl === "VERDE").length, amarelo: rows.filter((r) => r.status_hitl === "AMARELO").length, vermelho: rows.filter((r) => r.status_hitl === "VERMELHO").length };' + '\n' +
        'return [{ json: { run_id: runId, linhas: rows, contagens: contagens, metadata: out.metadata || {} } }];'
    }
  },
  output: [{ json: { run_id: 'demo', linhas: [], contagens: {} } }]
});

const registrar = node({
  type: 'n8n-nodes-base.supabase',
  version: 1,
  config: {
    name: 'Supabase - Registrar execucao',
    credentials: { supabaseApi: newCredential('Supabase account 2') },
    parameters: {
      resource: 'row',
      operation: 'create',
      tableId: "={{ 'pipeline_runs' }}",
      dataToSend: 'defineBelow',
      fieldsUi: { fieldValues: [
        { fieldId: 'run_id', fieldValue: '={{ $json.run_id }}' },
        { fieldId: 'modo', fieldValue: 'offline' },
        { fieldId: 'provedor_vision', fieldValue: 'openrouter' },
        { fieldId: 'modelo_vision', fieldValue: 'google/gemini-2.5-flash' },
        { fieldId: 'contagens', fieldValue: '={{ JSON.stringify($json.contagens) }}' }
      ] },
      options: {}
    }
  },
  output: [{ json: { run_id: 'demo' } }]
});

const separar = node({
  type: 'n8n-nodes-base.splitOut',
  version: 1,
  config: {
    name: 'Separar linhas para XLSX',
    parameters: { fieldToSplitOut: 'linhas', options: {} }
  },
  output: [{ json: { codigo: 'JAT-01', variacao: 'Grade 1' } }]
});

const xlsx = node({
  type: 'n8n-nodes-base.convertToFile',
  version: 1.2,
  config: {
    name: 'Gerar XLSX',
    parameters: {
      operation: 'xlsx',
      binaryPropertyName: 'data',
      options: { fileName: 'tabela_precos_padronizada.xlsx', sheetName: 'Precos_Padronizados', headerRow: true }
    }
  },
  output: [{ json: {}, binary: { data: {} } }]
});

const responder = node({
  type: 'n8n-nodes-base.respondToWebhook',
  version: 1.1,
  config: {
    name: 'Responder com XLSX',
    parameters: { respondWith: 'binary', binaryPropertyName: 'data', options: {} }
  },
  output: [{ json: { ok: true } }]
});

export default workflow('analisar-tabela-multimodal', 'Analise autonoma de tabela de precos PDF (IA multimodal)')
  .add(webhook)
  .to(agente)
  .to(regras)
  .to(registrar)
  .to(separar)
  .to(xlsx)
  .to(responder);
