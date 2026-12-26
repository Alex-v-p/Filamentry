// The refusals of the backup and restore scripts, with a stand-in for Docker:
// `node --test scripts/backup.test.mjs`. That a backup can be put back is tried on a real stack.

import assert from 'node:assert/strict'
import { spawn, spawnSync } from 'node:child_process'
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { delimiter, join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'

const scripts = fileURLToPath(new URL('.', import.meta.url))
const NAME = '2026-01-15-0300'
const EMPTY_SHA256 = 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'

// Stands in for Docker: three containers, a database, and an app that notes what it was asked.
const FAKE_DOCKER = `#!/usr/bin/env bash
arguments="$*"
printf '%s\\n' "$arguments" >>"$FAKE_FOLDER/calls"

case "$arguments" in
  ps*service=api*) echo api ;;
  ps*service=worker*) echo worker ;;
  ps*service=postgres*) echo postgres ;;
  inspect*Running*) echo true ;;
  inspect*Mounts*) echo "$FAKE_FOLDER/backups" ;;
  inspect*) echo synthetic-project ;;
  *backup_copy*)
    printf '%s\\n' "snapshot 1-1" "name ${NAME}" "at 2026-01-15T02:00:00+00:00" "entries 3" \\
      "originals 0" "revision 0011" "version 1" "database_bytes 10" "\${FAKE_FILE_BYTES:-file_bytes 0}" \\
      "\${FAKE_END:-ready}"
    # The app waits for the end of its input only when it had everything.
    [[ -n "\${FAKE_END:-}" ]] || cat >/dev/null
    ;;
  *pg_dump*)
    printf 'synthetic dump'
    exit "\${FAKE_DUMP_STATUS:-0}"
    ;;
  *'tar --create'*) tar --create --file - --files-from /dev/null ;;
  *knows-revision*) exit "\${FAKE_REVISION_STATUS:-0}" ;;
  *'server_steps describe'*) printf 'when 15 January, 03:00\\nchanges 2\\n' ;;
  *psql*) cat >/dev/null; echo "\${FAKE_DATABASES:-0}" ;;
  *'df --block'*) printf 'Avail\\n999999999999\\n' ;;
esac
`

/** A folder with an own copy of the scripts, because they look for the stack of their own folder. */
async function withFolder(run) {
  const folder = mkdtempSync(join(tmpdir(), 'filamentry-backup-'))

  try {
    mkdirSync(join(folder, 'scripts'))
    mkdirSync(join(folder, 'bin'))
    mkdirSync(join(folder, 'backups'))

    for (const name of ['backup', 'restore', 'backup-tools.sh']) {
      writeFileSync(join(folder, 'scripts', name), readFileSync(join(scripts, name)))
      chmodSync(join(folder, 'scripts', name), 0o755)
    }

    writeFileSync(join(folder, 'bin/docker'), FAKE_DOCKER)
    chmodSync(join(folder, 'bin/docker'), 0o755)

    await run(folder)
  } finally {
    rmSync(folder, { recursive: true, force: true })
  }
}

function environment(folder, extra = {}) {
  const PATH = `${join(folder, 'bin')}${delimiter}${process.env.PATH}`

  return { PATH, HOME: folder, FAKE_FOLDER: folder, ...extra }
}

function runScript(folder, name, args = [], { input = '', ...extra } = {}) {
  const result = spawnSync(join(folder, 'scripts', name), args, {
    encoding: 'utf8',
    timeout: 60_000,
    env: environment(folder, extra),
    input,
  })

  return { status: result.status, output: `${result.stdout}${result.stderr}` }
}

const calls = (folder) => readFileSync(join(folder, 'calls'), 'utf8')
const resultOf = (folder, name = NAME) =>
  JSON.parse(readFileSync(join(folder, 'backups', name, 'result.json'), 'utf8'))

/** A small good backup, whose list has the checksums of its files. */
function writeBackup(folder, { state = 'good', content = '' } = {}) {
  const backup = join(folder, 'backups', NAME)
  const checksums = `${EMPTY_SHA256}  database.dump\n`

  mkdirSync(join(backup, 'files'), { recursive: true })
  writeFileSync(join(backup, 'database.dump'), content)
  writeFileSync(join(backup, 'checksums'), checksums)

  const sha256 = spawnSync('sha256sum', [], { input: checksums, encoding: 'utf8' }).stdout.split(' ')[0]
  const result = {
    format: 1,
    state,
    at: '2026-01-15T02:00:00+00:00',
    revision: '0011',
    checksums_sha256: sha256,
    entries: 3,
    originals: 0,
    database_bytes: 10,
    size_bytes: 10,
  }
  writeFileSync(join(backup, 'result.json'), `${JSON.stringify(result, null, 2)}\n`)
}

test('a backup says that it is good only at the end, and never replaces an older one', () => {
  return withFolder((folder) => {
    assert.equal(runScript(folder, 'backup').status, 0)
    assert.equal(runScript(folder, 'backup').status, 0)

    const { state, entries, at } = resultOf(folder)

    assert.deepEqual({ state, entries, at }, { state: 'good', entries: 3, at: '2026-01-15T02:00:00+00:00' })
    assert.equal(resultOf(folder, `${NAME}-2`).state, 'good')
    assert.match(calls(folder), /backup-finished/)
  })
})

for (const [reason, extra] of [
  ['database_copy', { FAKE_DUMP_STATUS: '1' }],
  ['no_room', { FAKE_FILE_BYTES: 'file_bytes 9000000000000000' }],
  ['file_missing', { FAKE_END: 'failed file_missing' }],
  ['database_copy', { FAKE_END: 'version 1' }],
]) {
  test(`a backup that fails tells why: ${reason} ${JSON.stringify(extra)}`, () => {
    return withFolder((folder) => {
      assert.equal(runScript(folder, 'backup', [], extra).status, 1)

      const { state, problem } = resultOf(folder)

      assert.deepEqual({ state, problem }, { state: 'failed', problem: reason })
      assert.match(calls(folder), new RegExp(`backup-failed ${NAME} ${reason}`))
      assert.doesNotMatch(calls(folder), /backup-finished/)
    })
  })
}

test('only one script runs at a time', () =>
  withFolder(async (folder) => {
    const lock = join(folder, 'backups/.lock')
    writeFileSync(lock, '')
    const holder = spawn('flock', [lock, 'sh', '-c', 'echo held; exec sleep 30'])
    await new Promise((resolve) => holder.stdout.once('data', resolve))

    try {
      const second = runScript(folder, 'backup')

      assert.equal(second.status, 1)
      assert.match(second.output, /already running/)
      assert.deepEqual(readdirSync(join(folder, 'backups')), ['.lock'])
    } finally {
      holder.kill()
    }
  }))

for (const name of ['../outside', '/etc', '2026-01-15', '2026-01-15-0300/..', '--help', '']) {
  test(`restore refuses the name ${JSON.stringify(name)} before it does anything`, () => {
    return withFolder((folder) => {
      assert.equal(runScript(folder, 'restore', [name], { input: 'yes\n' }).status, 2)
      assert.equal(existsSync(join(folder, 'calls')), false)
    })
  })
}

for (const [reason, backup, extra] of [
  ['file_damaged', { content: 'changed' }, {}],
  ['not_finished_backup', { state: 'failed' }, {}],
  ['not_finished_backup', { state: 'running' }, {}],
  ['newer_version', {}, { FAKE_REVISION_STATUS: '3' }],
]) {
  test(`restore refuses a backup and touches nothing: ${reason} ${JSON.stringify(backup)}`, () => {
    return withFolder((folder) => {
      writeBackup(folder, backup)

      assert.equal(runScript(folder, 'restore', [NAME], { input: 'yes\n', ...extra }).status, 1)
      assert.match(calls(folder), new RegExp(`restore-stopped ${NAME} .*${reason}`))
      assert.doesNotMatch(calls(folder), /^(stop|start) |pg_restore|put-back-files/m)
    })
  })
}

for (const answer of ['no\n', '', 'y\n']) {
  test(`restore goes on only after "yes", not after ${JSON.stringify(answer)}`, () => {
    return withFolder((folder) => {
      writeBackup(folder)

      assert.equal(runScript(folder, 'restore', [NAME], { input: answer }).status, 0)
      assert.doesNotMatch(calls(folder), /^(stop|start) |pg_restore|restore-stopped/m)
    })
  })
}

test('a backup waits until a restore that was stopped halfway is dealt with', () => {
  return withFolder((folder) => {
    const refused = runScript(folder, 'backup', [], { FAKE_DATABASES: '1' })

    assert.equal(refused.status, 1)
    assert.deepEqual(readdirSync(join(folder, 'backups')), ['.lock'])
  })
})
