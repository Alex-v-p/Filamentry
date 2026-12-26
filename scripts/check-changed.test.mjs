// Tests for the blast-radius checks: `node --test scripts/check-changed.test.mjs`.

import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { chmodSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { delimiter, dirname, join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { combineStatuses, countParts, failedTests, splitIntoParts } from './check-changed-parts.mjs'

// CI runs only this file of the scripts tests, so the others come along.
import './api-test-part.test.mjs'
import './backup.test.mjs'
import './compose.test.mjs'
import './restore.test.mjs'

const script = fileURLToPath(new URL('./check-changed.mjs', import.meta.url))

// Stands in for Docker: every command passes, except pytest, which ends as the test asks.
const FAKE_DOCKER = `#!/usr/bin/env node
const { writeFileSync } = require('node:fs')

const args = process.argv.slice(2)
const idFile = args[args.indexOf('--iidfile') + 1]

if (args[0] === 'build') writeFileSync(idFile, 'sha256:synthetic')
if (args.includes('pytest') && args.includes('not postgres') && args.includes(process.env.FAKE_PYTEST_FILE)) {
  console.log(process.env.FAKE_PYTEST_OUTPUT)
  process.exit(Number(process.env.FAKE_PYTEST_STATUS))
}
`

/** Runs the checks in a throwaway repo where one new test file of the service was added. */
function runWithNewTest(service, { status, output }, ...flags) {
  const settings = typeof flags[0] === 'object' ? flags.shift() : { extraTests: 0 }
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

    for (let index = 0; index < settings.extraTests; index++) {
      write(`services/${service}/tests/test_many_${String(index).padStart(2, '0')}.py`, '')
    }

    return spawnSync(process.execPath, [script, '--base', 'HEAD', ...flags], {
      cwd: directory,
      encoding: 'utf8',
      env: {
        ...process.env,
        // Its own check slots, so a real check running on this machine cannot make the test wait.
        TMPDIR: directory,
        PATH: join(directory, 'bin') + delimiter + process.env.PATH,
        // The other parts, if any, pass.
        FAKE_PYTEST_FILE: `tests/${settings.extraTests ? 'test_many_00' : 'test_new'}.py`,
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

test('a handful of files is one part, many files are at most the maximum', () => {
  assert.equal(countParts(1, 4), 1)
  assert.equal(countParts(11, 4), 1)
  assert.equal(countParts(12, 4), 2)
  assert.equal(countParts(200, 4), 4)
  assert.equal(countParts(200, 1), 1)
})

test('every file is in exactly one part, and the parts weigh about the same', () => {
  const weights = new Map(Array.from({ length: 30 }, (_, index) => [`tests/test_${index}.py`, (index % 7) + 1]))
  const parts = splitIntoParts([...weights.keys()], 4, (file) => weights.get(file))
  const totals = parts.map((files) => files.reduce((sum, file) => sum + weights.get(file), 0))

  assert.equal(parts.length, 4)
  assert.deepEqual(parts.flat().sort(), [...weights.keys()].sort())
  assert.ok(Math.max(...totals) - Math.min(...totals) <= 7, String(totals))
})

test('a part without tests neither fails the step nor hides a failure', () => {
  assert.equal(combineStatuses([0, 5]), 0)
  assert.equal(combineStatuses([5, 5]), 5)
  assert.equal(combineStatuses([0, 5, 1]), 1)
  assert.equal(combineStatuses([5, 2]), 2)
  assert.equal(combineStatuses([0, null]), 1)
})

test('failing and erroring tests are named', () => {
  const output = 'F.E\nFAILED tests/test_a.py::test_b - boom\nERROR tests/test_c.py::test_d\n1 failed, 1 error'

  assert.deepEqual(failedTests(output), ['FAILED tests/test_a.py::test_b - boom', 'ERROR tests/test_c.py::test_d'])
})

/** Twelve test files make two parts; the fake Docker gives the part with file 00 this ending. */
const runInParts = (status, output) => runWithNewTest('api', { status, output }, { extraTests: 12 })

test('one failing part fails the step and its failing test is in the summary', () => {
  const result = runInParts(1, 'FAILED tests/test_many_00.py::test_x - boom\n1 failed in 1s')
  const summary = result.stdout.slice(result.stdout.indexOf('\nSummary'))

  assert.equal(result.status, 1, result.stdout)
  assert.match(summary, /FAIL +api +pytest \(13 files\), 2 parts/)
  assert.match(summary, /FAILED tests\/test_many_00\.py::test_x - boom/)
})

test('a part with nothing to run leaves the step passing', () => {
  const result = runInParts(5, '7 deselected in 0.42s')

  assert.equal(result.status, 0, result.stdout)
  assert.match(pytestLine(result), /pass .*2 parts/)
})
