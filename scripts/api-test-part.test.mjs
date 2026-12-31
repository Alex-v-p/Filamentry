// Tests for the split of the API test suite: `node --test scripts/api-test-part.test.mjs`.

import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'

const script = fileURLToPath(new URL('./api-test-part.mjs', import.meta.url))

const TEST_FILES = ['tests/test_a.py', 'tests/test_b.py', 'tests/test_c.py', 'tests/test_d.py', 'tests/deeper/e_test.py']
const OTHER_FILES = ['tests/conftest.py', 'tests/parsing_samples.py', 'tests/test_notes.txt']

const run = (...args) => spawnSync(process.execPath, [script, ...args], { encoding: 'utf8' })

/** A throwaway project folder holding the given files. */
function withProject(files, use) {
  const directory = mkdtempSync(join(tmpdir(), 'api-test-part-'))

  try {
    for (const [index, file] of files.entries()) {
      mkdirSync(dirname(join(directory, file)), { recursive: true })
      writeFileSync(join(directory, file), '#'.repeat(index * 100))
    }

    use(directory)
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
}

test('the parts together hold every test file exactly once, in the same order every time', () => {
  withProject([...TEST_FILES, ...OTHER_FILES], (directory) => {
    const parts = () => ['1', '2', '3'].map((part) => run(part, '3', directory).stdout)
    const first = parts()

    assert.deepEqual(first.join('').trim().split('\n').sort(), [...TEST_FILES].sort())
    assert.deepEqual(parts(), first)
  })
})

test('a wrong part number or count fails and prints no files', () => {
  withProject(TEST_FILES, (directory) => {
    for (const args of [[], ['1'], ['0', '4'], ['5', '4'], ['1', '0'], ['one', '4'], ['1.5', '4'], ['1', '6']]) {
      const result = run(...args, ...(args.length === 2 ? [directory] : []))

      assert.equal(result.status, 1, args.join(' '))
      assert.equal(result.stdout, '', args.join(' '))
    }
  })
})

test('a folder without usable test files fails', () => {
  for (const files of [[], OTHER_FILES, ['tests/test_two words.py']]) {
    withProject(files, (directory) => assert.equal(run('1', '1', directory).status, 1, files.join(', ')))
  }
})
