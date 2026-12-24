// Which containers get the printer's secrets: `node --test scripts/compose.test.mjs`.
// CI runs it through check-changed.test.mjs. Only `.env.example` is read, never `.env`.

import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'

const repository = fileURLToPath(new URL('..', import.meta.url))

const SECRETS = ['FILAMENTRY_CC2_HOST', 'FILAMENTRY_CC2_ACCESS_CODE', 'FILAMENTRY_PRINTER_CC2_SERIAL']
const PORTS = ['FILAMENTRY_PRINTER_CC2_MQTT_PORT', 'FILAMENTRY_PRINTER_CC2_CAMERA_PORT']

/** The names of the variables that each service gets; their values are never kept or shown. */
function variablesByService() {
  const files = ['--env-file', '.env.example', '-f', 'compose.yaml', '--profile', '*']
  const result = spawnSync('docker', ['compose', ...files, 'config', '--format', 'json'], {
    cwd: repository,
    encoding: 'utf8',
  })
  assert.equal(result.status, 0, result.stderr)

  const { services } = JSON.parse(result.stdout)

  return Object.fromEntries(
    Object.entries(services).map(([name, service]) => [name, Object.keys(service.environment ?? {})]),
  )
}

test('only the worker gets the secrets and the ports of the printer', () => {
  const { worker, ...others } = variablesByService()

  assert.deepEqual(
    [...SECRETS, ...PORTS].filter((name) => !worker.includes(name)),
    [],
  )

  for (const [service, variables] of Object.entries(others)) {
    assert.deepEqual(
      SECRETS.filter((name) => variables.includes(name)),
      [],
      service,
    )
  }
})

test('the API still knows whether the printer is on', () => {
  assert.ok(variablesByService().api.includes('FILAMENTRY_CC2_ENABLED'))
})
