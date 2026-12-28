import { mkdir, writeFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { resolve } from 'node:path'
import openapiTS, { astToString } from 'openapi-typescript'

const origin = new URL(process.env.MANAGER_BACKEND_URL || 'http://127.0.0.1:5000')
const output = fileURLToPath(new URL('../shared/types/generated/', import.meta.url))
const operations = [
  'get-default',
  'get-businesses',
  'get-tabs',
  'get-customer',
  'get-customer-batch',
  'get-supplier',
  'get-base-currency',
  'get-sales-invoice-view'
]

await mkdir(output, { recursive: true })
for (const operation of operations) {
  const response = await fetch(new URL(`/openapi/${operation}.json`, origin), { signal: AbortSignal.timeout(30000) })
  if (!response.ok) throw new Error(`OpenAPI ${operation}: HTTP ${response.status}`)
  const document = await response.json()
  const types = await openapiTS(document)
  await writeFile(resolve(output, `${operation}.ts`), `// Generated from ManagerServer ${document.info.version}.\n${astToString(types)}`)
  console.log(`OpenAPI: ${operation}`)
}
