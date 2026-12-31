// Generates the TypeScript types of the API from the committed OpenAPI file.
//   npm run api:generate   writes src/app/core/api/generated/api.ts
//   npm run api:check      fails when that file does not match the contract
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import openapiTS, { astToString } from 'openapi-typescript';

const contract = new URL('../../../services/api/openapi/api-v1.json', import.meta.url);
const target = new URL('../src/app/core/api/generated/api.ts', import.meta.url);

const header =
  '// Generated from services/api/openapi/api-v1.json. Do not edit: npm run api:generate\n\n';
const generated = header + astToString(await openapiTS(contract, { alphabetize: true }));

if (process.argv.includes('--check')) {
  const committed = await readFile(target, 'utf8').catch(() => '');

  if (committed !== generated) {
    console.error('The generated API types are out of date. Run `npm run api:generate`.');
    process.exit(1);
  }

  console.log('The generated API types match the contract.');
} else {
  await mkdir(new URL('.', target), { recursive: true });
  await writeFile(target, generated);
  console.log('Wrote src/app/core/api/generated/api.ts');
}
