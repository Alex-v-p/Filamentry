// Prints the test files of one part of the API test suite, one per line, for the CI jobs that run
// the parts side by side: `node scripts/api-test-part.mjs <part> <count> [<project folder>]`.
// Anything that could leave a test unrun is an error, never an empty answer.

import { readdirSync, statSync } from 'node:fs'
import { basename, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { splitIntoParts } from './check-changed-parts.mjs'

const API_PROJECT = fileURLToPath(new URL('../services/api', import.meta.url))

/** The file names pytest collects by default. */
const TEST_FILE = /^(test_.*|.*_test)\.py$/

function positiveNumber(text, what) {
  if (!/^[1-9]\d*$/.test(text ?? '')) throw new Error(`the ${what} must be a whole number from 1, not "${text ?? ''}"`)

  return Number(text)
}

/** Paths relative to the project folder, as pytest takes them inside the container. */
function testFiles(projectDir) {
  const files = readdirSync(join(projectDir, 'tests'), { recursive: true })
    .filter((name) => TEST_FILE.test(basename(name)))
    .sort()
    .map((name) => `tests/${name}`)

  if (!files.length) throw new Error(`no test files in ${join(projectDir, 'tests')}`)

  // The job passes the list to pytest unquoted, so such a name would fall apart.
  const unusable = files.find((file) => /[\s*?[]/.test(file))

  if (unusable) throw new Error(`a test file name may not hold spaces or wildcards: ${unusable}`)

  return files
}

function filesOfPart([partText, countText, projectDir = API_PROJECT]) {
  const part = positiveNumber(partText, 'part')
  const count = positiveNumber(countText, 'count')

  if (part > count) throw new Error(`there is no part ${part} of ${count}`)

  const files = testFiles(projectDir)

  if (count > files.length) throw new Error(`${files.length} test files cannot fill ${count} parts`)

  // File size is a rough stand-in for run time; at least 1, so empty files still spread out.
  const sizeOf = (file) => statSync(join(projectDir, file)).size || 1

  return splitIntoParts(files, count, sizeOf)[part - 1]
}

try {
  console.log(filesOfPart(process.argv.slice(2)).join('\n'))
} catch (error) {
  console.error(`api-test-part: ${error.message}`)
  process.exitCode = 1
}
