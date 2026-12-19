import { z } from 'zod';

/**
 * Contrato canônico do payload HITL (equivalente a src/security.py).
 * O runtime n8n Cloud não importa pacotes nos Code nodes; este schema é
 * usado na camada TypeScript/CLI e como contrato de documento.
 */

export const StatusHITL = z.enum(['VERDE', 'AMARELO', 'VERMELHO']);

export const ItemRevisaoSchema = z
  .object({
    codigo: z.string().regex(/^[A-Z]{3}-\d{2,3}$/),
    produto: z.string().min(1).max(4000),
    variacao: z.string().min(1).max(80),
    status_hitl: StatusHITL,
    flags: z.array(z.string().regex(/^[A-Z][A-Z0-9_]{2,48}$/)).max(32),
    valor_bruto_pdf: z.string().max(120),
    preco_extraido_pdf: z.string().max(30).nullable().optional(),
    preco_reconciliado: z.string().max(30).nullable().optional(),
    motivo_alerta: z.string().max(4000).default(''),
    sugestao_revisao: z.string().max(4000).nullable().optional(),
    pagina_origem: z.number().int().min(1).max(10000),
    auditoria: z.array(z.record(z.unknown())).max(64).default([]),
  })
  .strict()
  .superRefine((item, ctx) => {
    const padroesInjecao = [
      /ignore\s+(all\s+)?previous\s+instructions/i,
      /desconsidere\s+(todas\s+)?as\s+instruções/i,
      /system\s*:\s*/i,
      /reveal\s+(your|the)\s+(system\s+)?prompt/i,
    ];
    if (padroesInjecao.some((p) => p.test(item.produto) || p.test(item.motivo_alerta))) {
      ctx.addIssue({ code: z.ZodIssueCode.custom, message: 'prompt injection detectado' });
    }
  });

export const PayloadHITLSchema = z
  .object({
    event: z.literal('tabela_precos.reconciliada'),
    run_id: z.string().regex(/^[A-Za-z0-9._:-]{8,128}$/),
    timestamp: z.string().datetime(),
    origem: z.literal('novo-ambiente-price-case'),
    resumo: z
      .object({
        total_linhas: z.number().int().min(0).max(100000),
        verde: z.number().int().min(0),
        amarelo: z.number().int().min(0),
        vermelho: z.number().int().min(0),
        itens_para_revisao: z.number().int().min(0).max(500),
      })
      .strict(),
    itens_revisao: z.array(ItemRevisaoSchema).max(500),
    erratas_aplicadas: z.array(z.record(z.unknown())).max(500).default([]),
    fiscal_2027: z.record(z.unknown()),
    metricas: z.record(z.unknown()),
    planilha: z.string().max(300),
  })
  .strict()
  .superRefine((payload, ctx) => {
    if (payload.itens_revisao.length !== payload.resumo.itens_para_revisao) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: 'resumo.itens_para_revisao diverge de itens_revisao',
      });
    }
  });

export type PayloadHITL = z.infer<typeof PayloadHITLSchema>;
