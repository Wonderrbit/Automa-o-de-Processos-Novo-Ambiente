import { readFileSync } from 'node:fs';
import { PayloadHITLSchema } from './payload.schema.js';

const arquivo = process.argv[2];
if (!arquivo) {
  console.error('Uso: npm run validate -- <payload.json>');
  process.exit(2);
}

try {
  const dados = JSON.parse(readFileSync(arquivo, 'utf8'));
  const resultado = PayloadHITLSchema.parse(dados);
  console.log(`OK: ${resultado.itens_revisao.length} itens, run_id=${resultado.run_id}`);
} catch (erro: unknown) {
  console.error('REJEITADO:', erro);
  process.exit(1);
}
