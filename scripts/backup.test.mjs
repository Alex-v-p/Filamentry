// The refusals of the backup and restore scripts, with a stand-in for Docker:
// `node --test scripts/backup.test.mjs`. What protects the present data is in restore.test.mjs; that a
// backup can be put back is tried on a real stack.

import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { existsSync, readdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'
import { NAME, calls, resultOf, runScript, setDatabases, withFolder, writeBackup } from './backup-test-support.mjs'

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
