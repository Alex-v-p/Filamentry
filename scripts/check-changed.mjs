// Blast-radius checks: runs only the checks for the areas you touched, with the same commands
// and the same development-target tooling images as .github/workflows/ci.yml, but scoped to
// the changed files. The full suite stays in CI.
//
// Usage: npm run check:changed -- [--base <ref>] [--dry-run] [--build] [--postgres] [--verbose]
//   --base <ref>  compare against <ref> (or env CHECK_BASE); default: merge-base of origin/dev and HEAD
//   --dry-run     print the plan, run nothing
//   --build       web: also run `npm run check` (prettier on everything, API check, ng build)
//   --postgres    also run the PostgreSQL-backed tests that apply, in a disposable Compose
//                 project (filamentry-check-<random>), removed with `down --volumes` afterwards
//   --slice       a parallel slice: skip the generated contract (OpenAPI file, web API types); the
//                 integration branch regenerates it after each merge
//   --verbose     show the output of passing steps too (failures always show their output)
//
// Each pytest step splits its test files into up to 4 parts that run side by side, one container
// each (CHECK_PARTS changes the number; 1 turns it off). Every PostgreSQL part creates and migrates
// its own database on the step's one disposable server (services/api/tests/conftest.py).
//
// Test selection rules (never the full suite of a service or of the web app):
//   web      *.spec.ts changed, or a <stem>.spec.ts next to a changed <stem>.ts -> ng test --include;
//            tests/*.test.mjs changed -> node --test on exactly those files.
//   service  changed tests/test_*.py, plus tests/test_<package>*.py for every changed feature
//            package (src/filamentry/<package>/...) and tests/test_<name>*.py for every other
//            changed module <name>.py. Nothing matches -> the pytest step is skipped, said so.
//            The same when those files hold PostgreSQL tests only: --postgres runs them.
//   postgres the same selection plus the migration test; everything when core or conftest changed.
//   migrations  exactly one Alembic head.
//
// At most 2 runs work at the same time on one machine (CHECK_SLOTS changes it); others wait.
import { spawn, spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, renameSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { basename, dirname, join } from 'node:path'
import { combineStatuses, countParts, failedTests, splitIntoParts } from './check-changed-parts.mjs'

const SERVICES = ['api']
const DEFAULT_MAX_PARTS = 4
const WEB_PRETTIER_PATTERN = /\.(ts|html|scss|css|json|md|mjs|js|ya?ml)$/
const WEB_PRETTIER_SKIP = /(^|\/)package-lock\.json$/

const options = parseArguments(process.argv.slice(2))
const results = []
// Image id per tooling tag. Steps run by id, so a parallel check:changed in another worktree
// that re-tags filamentry-*-check between our build and our run cannot swap the image under us.
const imageIds = new Map()
let dockerChecked = null
const repoRoot = git(['rev-parse', '--show-toplevel']).trim()

process.chdir(repoRoot)

function parseArguments(argv) {
  const parsed = { base: process.env.CHECK_BASE || '' }

  for (let index = 0; index < argv.length; index++) {
    const argument = argv[index]

    if (argument === '--base') parsed.base = argv[++index]
    else if (argument.startsWith('--base=')) parsed.base = argument.slice('--base='.length)
    else if (['--dry-run', '--build', '--postgres', '--slice', '--verbose'].includes(argument)) {
      parsed[argument.slice(2).replace('-r', 'R')] = true
    } else {
      console.error(`check-changed: unknown argument ${argument}`)
      process.exit(2)
    }
  }

  return parsed
}

function git(args) {
  const result = spawnSync('git', args, { encoding: 'utf8' })

  return result.status === 0 ? result.stdout : ''
}

function lines(text) {
  return text
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
}

// ---------------------------------------------------------------- changed files

function findBase() {
  if (options.base) return options.base

  const mergeBase = lines(git(['merge-base', 'origin/dev', 'HEAD']))[0]

  if (mergeBase) return mergeBase

  console.warn('check-changed: origin/dev not found; comparing against HEAD only.')
  return 'HEAD'
}

/** Committed since the base, staged, unstaged and untracked (not ignored). Includes deletions. */
function collectChangedFiles(base) {
  const changed = new Set([
    ...lines(git(['diff', '--name-only', `${base}...HEAD`])),
    ...lines(git(['diff', '--name-only', 'HEAD'])),
    ...lines(git(['ls-files', '--others', '--exclude-standard'])),
  ])

  // Local worktree files are never part of a change, even where .gitignore is older.
  return [...changed].filter((file) => !['.worktree.json', 'compose.worktree.yaml'].includes(file)).sort()
}

// ---------------------------------------------------------------- running steps

function recordResult(area, check, status, startedAt, note = '', failures = []) {
  results.push({ area, check, status, seconds: (Date.now() - startedAt) / 1000, note, failures })
}

/**
 * Runs one command; output is shown only on failure (or with --verbose).
 *
 * `skipReason` may look at a failed command's exit status and output and say why there was nothing
 * to run; the step is then skipped instead of failed.
 */
function runStep(area, check, command, args, { skipReason, ...runOptions } = {}) {
  console.log(`> [${area}] ${check}`)

  if (options.dryRun) {
    console.log(`    ${[command, ...args].join(' ')}`)
    recordResult(area, check, 'planned', Date.now())
    return true
  }

  const startedAt = Date.now()
  const needsDaemon = command === 'docker' && !args.includes('config')

  if (needsDaemon && !isDockerRunning()) {
    console.log('  Docker is not running.')
    recordResult(area, check, 'FAIL', startedAt, 'Docker is not running')
    return false
  }

  const result = spawnSync(command, args, { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024, ...runOptions })
  const output = `${result.stdout ?? ''}${result.stderr ?? ''}`.trimEnd()
  const ok = result.status === 0
  const reasonToSkip = ok ? null : skipReason?.(result.status, output)

  if (reasonToSkip) {
    skipStep(area, check, reasonToSkip)
    return true
  }

  if (!ok || options.verbose) console.log(output.split('\n').slice(-60).join('\n'))

  recordResult(area, check, ok ? 'pass' : 'FAIL', startedAt)
  return ok
}

// ---------------------------------------------------------------- pytest in parts

let interrupted = false
const runningParts = new Map()

function removeContainer(name) {
  spawnSync('docker', ['rm', '-f', name], { stdio: 'ignore' })
}

function stopRunningParts() {
  interrupted = true

  for (const [name, child] of runningParts) {
    child.kill('SIGTERM')
    removeContainer(name)
  }
}

/** A signal that arrived during a spawnSync is only handled once the event loop gets a turn. */
const handlePendingSignals = () => new Promise((resolve) => setTimeout(resolve, 50))

/** Ctrl+C stops the parts but lets `run` finish its clean-up, then ends the check. */
async function stopCleanlyOnSignal(run) {
  const signals = ['SIGINT', 'SIGTERM', 'SIGHUP']

  for (const signal of signals) process.on(signal, stopRunningParts)

  try {
    await run()
  } finally {
    await handlePendingSignals()

    for (const signal of signals) process.off(signal, stopRunningParts)
  }

  if (interrupted) process.exit(130)
}

/** Runs one container and collects its output, so parts running together never mix. */
function runContainer(name, args) {
  return new Promise((resolve) => {
    const child = spawn('docker', args)
    let output = ''
    const collect = (chunk) => (output += chunk)
    const finish = (status) => {
      runningParts.delete(name)
      resolve({ status, output: output.trimEnd() })
    }

    runningParts.set(name, child)
    child.stdout.setEncoding('utf8').on('data', collect)
    child.stderr.setEncoding('utf8').on('data', collect)
    child.on('error', (error) => {
      collect(`${error.message}\n`)
      finish(null)
    })
    child.on('close', finish)
  })
}

function printPart(label, { status, output }, seconds) {
  const failed = status !== 0 && status !== PYTEST_NO_TESTS_RAN
  const lastLine = output.split('\n').at(-1) ?? ''

  console.log(`  ${label}: ${failed ? 'FAIL' : 'done'} in ${seconds.toFixed(1)}s: ${lastLine}`)

  if (failed || options.verbose) console.log(output.split('\n').slice(-60).join('\n'))
}

/**
 * One pytest step over `files` (paths within the project), split into side-by-side containers.
 * `skipReason` works as in runStep, on the status and output of the parts together.
 */
async function runPytest(area, check, { projectDir, image, dockerArguments = [], marker, files, skipReason }) {
  const maxParts = Math.floor(Number(process.env.CHECK_PARTS)) || DEFAULT_MAX_PARTS
  // At least 1, so empty files still spread over the parts.
  const sizeOf = (file) => statSync(join(projectDir, file), { throwIfNoEntry: false })?.size || 1
  const parts = splitIntoParts(files, countParts(files.length, maxParts), sizeOf)
  const label = parts.length > 1 ? `${check}, ${parts.length} parts` : check
  const prefix = `filamentry-pytest-${process.pid}-${Math.random().toString(36).slice(2, 6)}`
  const commands = parts.map((partFiles, index) => {
    const name = `${prefix}-${index + 1}`

    return { name, args: dockerRun(image, ['--name', name, ...dockerArguments], ['pytest', '-q', ...marker, ...partFiles]) }
  })

  console.log(`> [${area}] ${label}`)

  if (options.dryRun) {
    for (const { args } of commands) console.log(`    docker ${args.join(' ')}`)
    recordResult(area, label, 'planned', Date.now())
    return
  }

  const startedAt = Date.now()

  if (!isDockerRunning()) {
    console.log('  Docker is not running.')
    recordResult(area, label, 'FAIL', startedAt, 'Docker is not running')
    return
  }

  await handlePendingSignals()
  if (interrupted) return

  const outcomes = await Promise.all(
    commands.map(async ({ name, args }, index) => {
      const outcome = await runContainer(name, args)

      // `--rm` removes it, except when the run was interrupted while the container was starting.
      if (interrupted) removeContainer(name)
      else printPart(`part ${index + 1}/${parts.length} (${parts[index].length} files)`, outcome, (Date.now() - startedAt) / 1000)

      return outcome
    }),
  )
  const status = interrupted ? 130 : combineStatuses(outcomes.map((outcome) => outcome.status))
  const output = outcomes.map((outcome) => outcome.output).join('\n')
  const reasonToSkip = status === 0 ? null : skipReason?.(status, output)

  if (reasonToSkip) {
    skipStep(area, check, reasonToSkip)
    return
  }

  recordResult(area, label, status === 0 ? 'pass' : 'FAIL', startedAt, interrupted ? 'interrupted' : '', failedTests(output))
}

function skipStep(area, check, reason) {
  console.log(`> [${area}] ${check}: skipped (${reason})`)
  recordResult(area, check, 'skipped', Date.now(), reason)
}

function buildImage(area, tag, dockerfile) {
  if (imageIds.has(tag)) return true

  const idDirectory = mkdtempSync(join(tmpdir(), 'check-image-'))
  const idFile = join(idDirectory, 'iid')

  // The CI tag is still applied (handy for manual docker run), but only the id is used below.
  const ok = runStep(area, `build ${tag}`, 'docker', [
    'build', '--target', 'development', '--iidfile', idFile, '-t', tag, '-f', dockerfile, '.',
  ])

  if (ok && !options.dryRun) imageIds.set(tag, readFileSync(idFile, 'utf8').trim())
  if (ok && options.dryRun) imageIds.set(tag, tag)

  rmSync(idDirectory, { recursive: true, force: true })
  return ok
}

function dockerRun(image, extraArguments, command) {
  return ['run', '--rm', ...extraArguments, imageIds.get(image) ?? image, ...command]
}

/** Docker is only needed by some steps, so it is checked when the first one wants it. */
function isDockerRunning() {
  if (dockerChecked === null) {
    dockerChecked = spawnSync('docker', ['info'], { stdio: 'ignore' }).status === 0
  }

  return dockerChecked
}

// ---------------------------------------------------------------- area helpers

const underPrefix = (files, prefix) => files.filter((file) => file.startsWith(prefix))
const relativeTo = (files, prefix) => files.map((file) => file.slice(prefix.length))
const isPython = (file) => file.endsWith('.py')
const exists = (file) => existsSync(file)

/** ng test needs spec paths relative to apps/web. */
function selectWebSpecs(existingWebFiles) {
  const specs = new Set()

  for (const file of existingWebFiles) {
    if (file.endsWith('.spec.ts')) {
      specs.add(file)
    } else if (file.endsWith('.ts')) {
      const sibling = file.replace(/\.ts$/, '.spec.ts')
      if (exists(join('apps/web', sibling))) specs.add(sibling)
    }
  }

  return [...specs]
}

/** The name the tests of a source file start with: its feature package, or the module itself. */
function testPrefix(sourceFile) {
  const parts = sourceFile.split('/').slice(2)

  return parts.length > 1 && parts[0] !== 'core' ? parts[0] : basename(sourceFile, '.py')
}

/** Test files for a Python project dir: changed tests plus tests named after changed modules. */
function selectPythonTests(projectDir, files) {
  const testsDir = join(projectDir, 'tests')
  const allTests = exists(testsDir) ? readdirSync(testsDir).filter((name) => /^test_.*\.py$/.test(name)) : []
  const selected = new Set()

  for (const file of files) {
    if (!isPython(file) || !file.startsWith(`${projectDir}/`)) continue

    const relative = file.slice(projectDir.length + 1)

    if (relative.startsWith('tests/')) {
      if (allTests.includes(basename(file))) selected.add(basename(file))
    } else if (relative.startsWith('src/')) {
      const prefix = `test_${testPrefix(relative)}`

      for (const name of allTests) {
        if (name === `${prefix}.py` || name.startsWith(`${prefix}_`)) selected.add(name)
      }
    }
  }

  return [...selected].sort().map((name) => `tests/${name}`)
}

// ---------------------------------------------------------------- web

function checkWeb(changed, existing) {
  const area = 'web'
  const image = 'filamentry-web-check'
  const webFiles = underPrefix(existing, 'apps/web/')
  const touchesOpenApi = changed.some((file) => /^services\/api\/openapi\/.*\.json$/.test(file))

  if (!changed.some((file) => file.startsWith('apps/web/')) && !touchesOpenApi) return
  if (!buildImage(area, image, 'apps/web/Dockerfile')) return

  const relative = relativeTo(webFiles, 'apps/web/')
  const prettierFiles = relative.filter((file) => WEB_PRETTIER_PATTERN.test(file) && !WEB_PRETTIER_SKIP.test(file))
  const touchesApiCode =
    touchesOpenApi || relative.some((file) => /^(scripts\/api-types\.mjs|src\/app\/core\/api\/)/.test(file))
  const legacyTests = relative.filter((file) => /^tests\/.*\.test\.mjs$/.test(file))
  const specs = selectWebSpecs(relative)

  if (prettierFiles.length) {
    runStep(area, 'prettier --check', 'docker', dockerRun(image, [], ['npx', 'prettier', '--check', ...prettierFiles]))
  }
  if (touchesApiCode && options.slice) {
    skipStep(area, 'api:check', '--slice: the integration branch regenerates the API types')
  } else if (touchesApiCode) {
    runStep(area, 'api:check', 'docker', dockerRun(image, [], ['npm', 'run', 'api:check']))
  }
  if (legacyTests.length) {
    const nodeTest = ['node', '--disable-warning=ExperimentalWarning', '--experimental-strip-types', '--test']
    runStep(area, 'node tests', 'docker', dockerRun(image, [], [...nodeTest, ...legacyTests]))
  }
  if (specs.length) {
    const includes = specs.flatMap((spec) => ['--include', spec])
    runStep(area, 'ng test (changed specs)', 'docker', dockerRun(image, [], ['npx', 'ng', 'test', '--no-watch', '--no-progress', ...includes]))
  } else if (!legacyTests.length) {
    skipStep(area, 'unit tests', 'no spec or tests/*.test.mjs changed or next to a changed file')
  }
  if (options.build) {
    runStep(area, 'npm run check (prettier, api:check, ng build)', 'docker', dockerRun(image, [], ['npm', 'run', 'check']))
  }
}

// ---------------------------------------------------------------- python services

function pythonFileChecks(area, image, projectDir, existing, workdirArguments = []) {
  const pythonFiles = relativeTo(underPrefix(existing, `${projectDir}/`).filter(isPython), `${projectDir}/`)

  if (!pythonFiles.length) return

  runStep(area, 'ruff format --check', 'docker', dockerRun(image, workdirArguments, ['ruff', 'format', '--check', ...pythonFiles]))
  runStep(area, 'ruff check', 'docker', dockerRun(image, workdirArguments, ['ruff', 'check', ...pythonFiles]))
}

function checkOpenApi(service, image, changed) {
  const area = service
  const openApiFile = `services/${service}/openapi/${service}-v1.json`
  const relevant = changed.some(
    (file) =>
      file.startsWith(`services/${service}/openapi/`) ||
      // Any source change can alter the schema (dtos, *_routes, claims, exports, ...).
      (file.startsWith(`services/${service}/src/`) && file.endsWith('.py')),
  )

  if (!relevant || !exists(openApiFile)) return
  if (options.slice) {
    skipStep(area, 'OpenAPI matches committed file', '--slice: the integration branch regenerates it')
    return
  }

  if (options.dryRun) {
    runStep(area, 'generate OpenAPI and diff against the committed file', 'docker', ['run', '--rm', image, 'python', 'scripts/generate_openapi.py'])
    return
  }

  // Generate inside a named container and copy the file out (no bind mount: Docker Desktop only
  // shares some host paths), so the committed file is never overwritten. Then diff.
  const tempDir = mkdtempSync(join(tmpdir(), `openapi-${service}-`))
  const container = `filamentry-openapi-${service}-${process.pid}`
  const envArguments = ['--env-file', '.env.example']
  const generatedFile = join(tempDir, `${service}-v1.json`)

  const generated = runStep(area, 'generate OpenAPI', 'docker', ['run', '--name', container, ...envArguments, imageIds.get(image) ?? image, 'python', 'scripts/generate_openapi.py'])
  const copied =
    generated &&
    runStep(area, 'copy generated OpenAPI', 'docker', ['cp', `${container}:/app/services/${service}/openapi/${service}-v1.json`, generatedFile])

  spawnSync('docker', ['rm', '-f', container], { stdio: 'ignore' })

  if (copied) runStep(area, 'OpenAPI matches committed file', 'diff', ['-u', openApiFile, generatedFile])

  rmSync(tempDir, { recursive: true, force: true })
}

const PYTEST_NO_TESTS_RAN = 5

/** pytest exits with 5 when `-m "not postgres"` leaves nothing of the selected files to run. */
function postgresTestsOnly(status, output) {
  if (status !== PYTEST_NO_TESTS_RAN || !/\b[1-9]\d* deselected\b/.test(output)) return null

  return options.postgres
    ? 'PostgreSQL tests only: covered by the postgres step'
    : 'nothing to run: PostgreSQL tests only, add --postgres to run them'
}

async function checkService(service, changed, existing) {
  const area = service
  const projectDir = `services/${service}`
  const image = `filamentry-${service}-check`

  if (!changed.some((file) => file.startsWith(`${projectDir}/`))) return
  if (!buildImage(area, image, `${projectDir}/Dockerfile`)) return

  pythonFileChecks(area, image, projectDir, existing)

  runStep(area, 'mypy src tests', 'docker', dockerRun(image, [], ['mypy', 'src', 'tests']))

  const tests = selectPythonTests(projectDir, changed)
  const marker = ['-m', 'not postgres']

  if (tests.length) {
    const check = `pytest (${tests.length} file${tests.length === 1 ? '' : 's'})`

    await stopCleanlyOnSignal(() =>
      runPytest(area, check, { projectDir, image, marker, files: tests, skipReason: postgresTestsOnly }),
    )
  } else {
    skipStep(area, 'pytest', 'no changed test and no tests/test_<module>.py for the changed modules')
  }

  checkOpenApi(service, image, changed)
}

// ---------------------------------------------------------------- migrations

/** Migrations live inside the service, so its tooling image already holds them. */
function checkMigrations(service, changed) {
  const area = `${service}-migrations`
  const projectDir = `services/${service}`
  const image = `filamentry-${service}-check`

  if (!changed.some((file) => file.startsWith(`${projectDir}/migrations/`))) return
  if (!buildImage(area, image, `${projectDir}/Dockerfile`)) return

  if (options.dryRun) {
    runStep(area, 'alembic heads (exactly one head)', 'docker', dockerRun(image, [], ['alembic', 'heads']))
  } else {
    checkSingleAlembicHead(area, image)
  }
}

function checkSingleAlembicHead(area, image) {
  const startedAt = Date.now()

  if (!options.dryRun && !isDockerRunning()) {
    recordResult(area, 'alembic heads (exactly one head)', 'FAIL', startedAt, 'Docker is not running')
    return
  }

  const result = spawnSync('docker', dockerRun(image, [], ['alembic', 'heads']), { encoding: 'utf8' })
  const heads = lines(`${result.stdout ?? ''}`).filter((line) => line.includes('(head)'))
  const ok = result.status === 0 && heads.length === 1

  console.log(`> [${area}] alembic heads`)
  if (!ok) console.log(`${result.stdout ?? ''}${result.stderr ?? ''}`.trim() || 'no output')

  recordResult(area, 'alembic heads (exactly one head)', ok ? 'pass' : 'FAIL', startedAt, ok ? '' : `${heads.length} heads`)
}

// ---------------------------------------------------------------- compose, hooks, scripts

function checkCompose(changed) {
  const touched = changed.some((file) => /^compose[^/]*\.ya?ml$/.test(file) || file === '.env.example')

  if (touched) {
    const area = 'compose'
    const envFile = ['--env-file', '.env.example']
    const variants = [
      [],
      ['-f', 'compose.yaml', '-f', 'compose.dev.yaml'],
      ['-f', 'compose.yaml', '-f', 'compose.develop.yaml'],
      ['-f', 'compose.yaml', '-f', 'compose.dev.yaml', '-f', 'compose.develop.yaml'],
      ['-f', 'compose.yaml', '-f', 'compose.lan.yaml'],
    ]

    for (const files of variants.filter((parts) => parts.every((part) => part === '-f' || exists(part)))) {
      runStep(area, `config ${files.filter((part) => part !== '-f').join(' + ') || 'default'}`, 'docker', ['compose', ...envFile, ...files, 'config', '--quiet'])
    }

    if (exists('scripts/compose.test.mjs')) {
      runStep(area, 'node --test scripts/compose.test.mjs', 'node', ['--test', 'scripts/compose.test.mjs'])
    }
  }

  if (changed.some((file) => file.startsWith('infra/caddy/'))) {
    const mount = `${repoRoot}/infra/caddy/Caddyfile:/etc/caddy/Caddyfile:ro`

    runStep('compose', 'caddy validate', 'docker', [
      'run', '--rm', '--volume', mount, 'caddy:2.11.7-alpine', 'caddy', 'validate', '--config', '/etc/caddy/Caddyfile', '--adapter', 'caddyfile',
    ])
  }
}

function checkHooksAndScripts(changed, existing) {
  const hookTests = exists('.claude/hooks') ? readdirSync('.claude/hooks').filter((name) => name.endsWith('.test.mjs')) : []

  if (changed.some((file) => file.startsWith('.claude/hooks/')) && hookTests.length) {
    runStep('hooks', 'node --test .claude/hooks', 'node', ['--test', ...hookTests.map((name) => `.claude/hooks/${name}`)])
  }

  const scripts = existing.filter((file) => /^scripts\/[^/]+\.mjs$/.test(file))

  for (const script of scripts) runStep('scripts', `node --check ${script}`, 'node', ['--check', script])

  if (scripts.some((script) => /^scripts\/(check-changed|compose\.test)/.test(script))) {
    runStep('scripts', 'node --test scripts/check-changed.test.mjs', 'node', ['--test', 'scripts/check-changed.test.mjs'])
  }
}

// ---------------------------------------------------------------- PostgreSQL (opt-in)

function readEnvExample() {
  const values = {}

  for (const line of readFileSync('.env.example', 'utf8').split('\n')) {
    const match = line.match(/^([A-Za-z_][A-Za-z0-9_]*)=(.*)$/)
    if (match) values[match[1]] = match[2]
  }

  return values
}

/** Every test file of a project, as pytest would collect them from `tests/`. */
function allPythonTests(projectDir) {
  return readdirSync(join(projectDir, 'tests'), { recursive: true })
    .filter((name) => /^(test_.*|.*_test)\.py$/.test(basename(name)))
    .sort()
    .map((name) => `tests/${name}`)
}

/** Everything when shared code changed (an empty list), otherwise the touched modules' tests. */
function selectPostgresTests(changed) {
  if (changed.some((file) => /^services\/api\/(src\/filamentry\/core\/|tests\/conftest\.py|uv\.lock)/.test(file))) return []

  return [...new Set([...selectPythonTests('services/api', changed), 'tests/test_migrations.py'])]
}

/** The PostgreSQL-marked tests against a disposable database; the tests run the migrations. */
async function checkPostgres(changed) {
  const area = 'api-postgres'
  const image = 'filamentry-api-check'

  if (!changed.some((file) => file.startsWith('services/api/'))) {
    skipStep('postgres', 'PostgreSQL tests', 'services/api not touched')
    return
  }
  if (!buildImage(area, image, 'services/api/Dockerfile')) return

  const project = `filamentry-check-${Math.random().toString(36).slice(2, 8)}`
  const compose = ['compose', '-p', project, '--env-file', '.env.example']
  const env = options.dryRun ? {} : readEnvExample()
  const url = `postgresql+psycopg://${env.POSTGRES_USER}:${env.POSTGRES_PASSWORD}@postgres:5432/${env.POSTGRES_DB}`

  const selected = selectPostgresTests(changed)
  const files = selected.length ? selected : allPythonTests('services/api')
  const scope = selected.length ? `${files.length} files` : `all ${files.length} files`

  await stopCleanlyOnSignal(async () => {
    try {
      if (!runStep(area, `start postgres (${project})`, 'docker', [...compose, 'up', '-d', '--wait', 'postgres'])) return

      const dockerArguments = ['--network', `${project}_default`, '--env', `FILAMENTRY_TEST_DATABASE_URL=${url}`]

      await runPytest(area, `postgres tests (${scope})`, {
        projectDir: 'services/api',
        image,
        dockerArguments,
        marker: ['-m', 'postgres'],
        files,
      })
    } finally {
      if (!options.dryRun) runStep(area, `remove ${project}`, 'docker', [...compose, 'down', '--volumes'])
    }
  })
}

// ---------------------------------------------------------------- main

function printSummary() {
  console.log('\nSummary')

  for (const result of results) {
    const note = result.note ? `  (${result.note})` : ''
    const time = result.status === 'planned' || result.status === 'skipped' ? '' : `  ${result.seconds.toFixed(1)}s`

    console.log(`  ${result.status.padEnd(7)} ${result.area.padEnd(18)} ${result.check}${time}${note}`)

    for (const failure of result.failures) console.log(`          ${failure}`)
  }

  const failed = results.filter((result) => result.status === 'FAIL').length
  const passed = results.filter((result) => result.status === 'pass').length
  const skipped = results.filter((result) => result.status === 'skipped').length

  console.log(`\n${passed} passed, ${failed} failed, ${skipped} skipped${options.dryRun ? ' (dry run: nothing executed)' : ''}`)

  return failed === 0
}

// ---------------------------------------------------------------- shared machine

const SLOT_WAIT_MS = 2000

/** Takes one of the machine-wide check slots; the claim is a directory, so taking it is atomic. */
function waitForSlot() {
  const slotCount = Number(process.env.CHECK_SLOTS) || 2
  const slotsRoot = join(tmpdir(), `filamentry-check-slots-${process.getuid?.() ?? 'user'}`)
  let announced = false

  mkdirSync(slotsRoot, { recursive: true })

  for (;;) {
    for (let index = 1; index <= slotCount; index++) {
      const slot = join(slotsRoot, String(index))

      if (claimSlot(slot)) {
        process.on('exit', () => rmSync(slot, { recursive: true, force: true }))
        return
      }
    }

    if (!announced) console.log(`Waiting: ${slotCount} other checks are running.`)
    announced = true
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, SLOT_WAIT_MS)
  }
}

function claimSlot(slot) {
  try {
    mkdirSync(slot)
  } catch (error) {
    if (error.code !== 'EEXIST') throw error
    if (!isOwnerAlive(slot)) freeStaleSlot(slot)

    return false
  }

  writeFileSync(join(slot, 'pid'), String(process.pid))
  return true
}

/**
 * The run that held this slot was killed. Renaming is atomic, so only one waiting run moves it
 * away; when that turns out to be a live claim made a moment earlier, it is put back.
 */
function freeStaleSlot(slot) {
  const removed = `${slot}.stale-${process.pid}`

  try {
    renameSync(slot, removed)
  } catch {
    return
  }

  if (isOwnerAlive(removed)) {
    try {
      renameSync(removed, slot)
      return
    } catch {
      // Somebody claimed the free name in between: two runs overlap once, which is harmless.
    }
  }

  rmSync(removed, { recursive: true, force: true })
}

const CLAIM_GRACE_MS = 5000

function isOwnerAlive(slot) {
  try {
    process.kill(Number(readFileSync(join(slot, 'pid'), 'utf8')), 0)
    return true
  } catch (error) {
    if (error.code === 'ESRCH') return false
    if (error.code !== 'ENOENT') return true

    // No pid file: the claim is a moment old, or its run was killed before writing it.
    const createdAt = statSync(slot, { throwIfNoEntry: false })?.mtimeMs

    return createdAt === undefined || Date.now() - createdAt < CLAIM_GRACE_MS
  }
}

const base = findBase()
const changed = collectChangedFiles(base)
const existing = changed.filter(exists)

console.log(`Base: ${base}\nChanged files (${changed.length}):\n${changed.map((file) => `  ${file}`).join('\n') || '  none'}\n`)

if (!changed.length) {
  console.log('No changed files. Nothing to check.')
  process.exit(0)
}

if (!options.dryRun) waitForSlot()

checkWeb(changed, existing)

for (const service of SERVICES) await checkService(service, changed, existing)

for (const service of SERVICES) checkMigrations(service, changed)

checkCompose(changed)
checkHooksAndScripts(changed, existing)

if (options.postgres) await checkPostgres(changed)

if (!results.length) {
  const docsOnly = changed.every((file) => /\.md$/.test(file) || file.startsWith('docs/'))

  console.log(docsOnly ? 'docs only: nothing to run' : 'No check is mapped to the changed files: nothing to run.')
  process.exit(0)
}

process.exit(printSummary() ? 0 : 1)
