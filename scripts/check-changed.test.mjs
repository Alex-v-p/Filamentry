// Tests for the blast-radius checks: `node --test scripts/check-changed.test.mjs`.

import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { chmodSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { delimiter, dirname, join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'

const script = fileURLToPath(new URL('./check-changed.mjs', import.meta.url))

// Stands in for Docker: every command passes, except pytest, which ends as the test asks.
const FAKE_DOCKER = `#!/usr/bin/env node
const { writeFileSync } = require('node:fs')

const args = process.argv.slice(2)
const idFile = args[args.indexOf('--iidfile') + 1]

if (args[0] === 'build') writeFileSync(idFile, 'sha256:synthetic')
if (args.includes('pytest') && args.includes('not postgres') && args.some((item) => item.startsWith('tests/test_new'))) {
  console.log(process.env.FAKE_PYTEST_OUTPUT)
  process.exit(Number(process.env.FAKE_PYTEST_STATUS))
}
`

/** Runs the checks in a throwaway repo where one new test file of the service was added. */
function runWithNewTest(service, { status, output }, ...options) {
  const directory = mkdtempSync(join(tmpdir(), 'check-changed-'))
  const git = (...args) => {
    const result = spawnSync('git', ['-c', 'user.name=Test', '-c', 'user.email=test@example.test', ...args], {
      cwd: directory,
      encoding: 'utf8',
    })
    assert.equal(result.status, 0, result.stderr)
  }
  const write = (file, content) => {
    mkdirSync(dirname(join(directory, file)), { recursive: true })
    writeFileSync(join(directory, file), content)
  }

  try {
    git('init', '--quiet')
    write('.gitignore', 'bin/\n')
    write('.env.example', '')
    git('add', '.')
    git('commit', '--quiet', '-m', 'base')

    write('bin/docker', FAKE_DOCKER)
    chmodSync(join(directory, 'bin/docker'), 0o755)
    write(`services/${service}/tests/test_new.py`, '')

    return spawnSync(process.execPath, [script, '--base', 'HEAD', ...options], {
      cwd: directory,
      encoding: 'utf8',
      env: {
        ...process.env,
        PATH: join(directory, 'bin') + delimiter + process.env.PATH,
        FAKE_PYTEST_STATUS: String(status),
        FAKE_PYTEST_OUTPUT: output,
      },
    })
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
}

/** The planned commands for a throwaway repo. Files with null content were there before the change. */
function dryRunWith(files) {
  const directory = mkdtempSync(join(tmpdir(), 'check-changed-'))
  const git = (...args) =>
    spawnSync('git', ['-c', 'user.name=Test', '-c', 'user.email=test@example.test', ...args], { cwd: directory })
  const writeAll = (entries) => {
    for (const [file, content] of entries) {
      mkdirSync(dirname(join(directory, file)), { recursive: true })
      writeFileSync(join(directory, file), content ?? '')
    }
  }

  try {
    git('init', '--quiet')
    writeAll(Object.entries(files).filter(([, content]) => content === null))
    git('add', '.')
    git('commit', '--quiet', '-m', 'base')
    writeAll(Object.entries(files).filter(([, content]) => content !== null))

    return spawnSync(process.execPath, [script, '--base', 'HEAD', '--dry-run'], { cwd: directory, encoding: 'utf8' }).stdout
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
}

const pytestLine = (result) => result.stdout.split('\n').find((line) => /^ {2}\S+ +\S+ +pytest \(/.test(line)) ?? ''

const ALL_DESELECTED = { status: 5, output: '7 deselected in 0.42s' }

for (const service of ['api']) {
  test(`${service}: a file with postgres tests only is nothing to run without --postgres`, () => {
    const result = runWithNewTest(service, ALL_DESELECTED)

    assert.equal(result.status, 0, result.stdout)
    assert.match(pytestLine(result), /skipped .*nothing to run/)
  })

  test(`${service}: a file with postgres tests only is covered by the postgres step`, () => {
    const result = runWithNewTest(service, ALL_DESELECTED, '--postgres')

    assert.equal(result.status, 0, result.stdout)
    assert.match(pytestLine(result), /skipped .*covered by the postgres step/)
  })
}

test('a failing test still fails the check', () => {
  const result = runWithNewTest('api', { status: 1, output: '1 failed, 7 deselected in 0.42s' })

  assert.equal(result.status, 1)
  assert.match(pytestLine(result), /FAIL/)
})

test('a file without any test still fails the check', () => {
  const result = runWithNewTest('api', { status: 5, output: 'no tests ran in 0.01s' })

  assert.equal(result.status, 1)
  assert.match(pytestLine(result), /FAIL/)
})

test('a changed feature module selects the tests of its package, a core module its own', () => {
  const plan = dryRunWith({
    'services/api/src/filamentry/library/storage.py': '',
    'services/api/src/filamentry/core/jobs.py': '',
    'services/api/tests/test_library_search.py': null,
    'services/api/tests/test_jobs.py': null,
    'services/api/tests/test_spools.py': null,
  })
  const pytest = plan.split('\n').find((line) => line.includes('pytest -q -m not postgres'))

  assert.match(pytest, /tests\/test_jobs\.py tests\/test_library_search\.py$/)
})
