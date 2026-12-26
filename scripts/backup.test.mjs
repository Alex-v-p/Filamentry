// The refusals of the backup and restore scripts, and the folder they need, with a stand-in for Docker:
// `node --test scripts/backup.test.mjs`. What protects the present data is in restore.test.mjs; that a
// backup can be put back is tried on a real stack.

import assert from 'node:assert/strict'
import { spawn, spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, readdirSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'
import {
  MARK,
  NAME,
  calls,
  environment,
  resultOf,
  runScript,
  setDatabases,
  withFolder,
  writeBackup,
} from './backup-test-support.mjs'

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

for (const [state, extra] of [
  ['good', {}],
  ['failed', { FAKE_DUMP_STATUS: '1' }],
]) {
  test(`a backup that is ${state} holds the mark of its data, and never says it`, () => {
    return withFolder((folder) => {
      const made = runScript(folder, 'backup', [], extra)
      const result = resultOf(folder)

      assert.deepEqual([result.state, result.mark], [state, MARK])
      assert.ok(!made.output.includes(MARK), made.output)
    })
  })
}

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

for (const [state, prepare, extra] of [
  ['copying', { _restoring: 'backup' }, {}],
  ['switched', { own: 'backup', _previous: 'present' }, {}],
  ['unknown', {}, { FAKE_FAIL: 'psql' }],
]) {
  test(`a backup waits until a restore that was stopped halfway is dealt with: ${state}`, () => {
    return withFolder((folder) => {
      setDatabases(folder, prepare)

      assert.equal(runScript(folder, 'backup', [], extra).status, 1)
      assert.deepEqual(readdirSync(join(folder, 'backups')), ['.lock'])
    })
  })
}

for (const name of ['backup', 'restore']) {
  test(`${name} refuses containers of two Filamentrys from one folder`, () => {
    return withFolder((folder) => {
      writeBackup(folder)
      const args = name === 'restore' ? [NAME] : []

      const refused = runScript(folder, name, args, { input: 'yes\n', FAKE_POSTGRES_PROJECT: 'another' })

      assert.equal(refused.status, 1)
      assert.match(refused.output, /COMPOSE_PROJECT_NAME/)
      assert.doesNotMatch(calls(folder), /^(exec|stop|start) /m)
    })
  })
}

// --- The folder itself, which Docker would make as root ------------------------------------------

/** The folder as it is before the first start, with this in its .env. */
function beforeFirstStart(folder, env) {
  rmSync(join(folder, 'backups'), { recursive: true })
  writeFileSync(join(folder, '.env.example'), env)
}

for (const [title, env, made, extra] of [
  ['the default', '', 'backups', {}],
  ['an empty setting', 'FILAMENTRY_BACKUPS_PATH=\n', 'backups', {}],
  ['the last setting counts', 'FILAMENTRY_BACKUPS_PATH=./a\nFILAMENTRY_BACKUPS_PATH=./b # disk\n', 'b', {}],
  ['a name with spaces', 'FILAMENTRY_BACKUPS_PATH="./second disk/copies"\n', 'second disk/copies', {}],
  ['the shell goes first', 'FILAMENTRY_BACKUPS_PATH=./a\n', 'b', { FILAMENTRY_BACKUPS_PATH: './b' }],
]) {
  test(`up-dev makes the folder for backups before Docker does: ${title}`, () => {
    return withFolder((folder) => {
      beforeFirstStart(folder, `POSTGRES_PASSWORD=synthetic-secret\n${env}`)

      const started = runScript(folder, 'up-dev', [], extra)

      assert.equal(started.status, 0, started.output)
      assert.ok(statSync(join(folder, made)).isDirectory())
      assert.equal(existsSync(join(folder, 'a')), false)
      assert.match(calls(folder), /^compose .* up --build$/m)
      assert.doesNotMatch(started.output, /synthetic-secret/)
    })
  })
}

test('a folder for backups that cannot be made is told, without its name, and stops nothing', () => {
  return withFolder((folder) => {
    beforeFirstStart(folder, 'FILAMENTRY_BACKUPS_PATH=./taken/copies\n')
    writeFileSync(join(folder, 'taken'), '')

    const started = runScript(folder, 'up-dev')

    assert.equal(started.status, 0, started.output)
    assert.match(started.output, /FILAMENTRY_BACKUPS_PATH/)
    assert.doesNotMatch(started.output, /taken/)
    assert.match(calls(folder), /^compose /m)
  })
})

test('wt:up makes the folder for backups in the worktree', () => {
  return withFolder((folder) => {
    const worktree = join(folder, '.claude/worktrees/one')
    const state = { name: 'one', project: 'synthetic-one', ports: { web: 4610, api: 8610 } }

    beforeFirstStart(folder, '')
    mkdirSync(worktree, { recursive: true })
    writeFileSync(join(worktree, '.env'), 'FILAMENTRY_BACKUPS_PATH=./copies\n')
    writeFileSync(join(worktree, '.worktree.json'), JSON.stringify(state))
    assert.equal(spawnSync('git', ['init', '--quiet', folder]).status, 0)

    const started = spawnSync(process.execPath, [join(folder, 'scripts/wt.mjs'), 'up', 'one'], {
      cwd: folder,
      encoding: 'utf8',
      env: environment(folder),
    })

    assert.equal(started.status, 0, started.stderr)
    assert.ok(statSync(join(worktree, 'copies')).isDirectory())
    assert.equal(existsSync(join(folder, 'backups')), false)
  })
})
