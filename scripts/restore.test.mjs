// What protects the present data when a restore breaks off, with a stand-in for Docker:
// `node --test scripts/restore.test.mjs`.

import assert from 'node:assert/strict'
import { writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'
import {
  MARK,
  NAME,
  calls,
  databasesOf,
  runScript,
  runningIn,
  setDatabases,
  withFolder,
  writeBackup,
} from './backup-test-support.mjs'

const ALL = ['api', 'postgres', 'worker']
const PRESENT = { own: 'present' }
const SWITCHED = { own: 'backup', _previous: 'present' }

// Calls of the stand-in, as patterns.
const SWAP = '--set leaving=_previous'
const SWAP_BACK = '--set coming=_previous'
const MAKE_FINAL = '--set kept='

const RUNS_WITH_OLD_DATA = /Nothing was replaced/
const IS_UNKNOWN = /isn't known which data is in use/

function restore(folder, extra = {}) {
  writeBackup(folder)

  return runScript(folder, 'restore', [NAME], { input: 'yes\n', ...extra })
}

/** A run after one that broke off with the backup in use. */
function resume(folder, answer, extra = {}) {
  writeBackup(folder)
  setDatabases(folder, SWITCHED)

  return runScript(folder, 'restore', [], { input: `${answer}\n`, ...extra })
}

test('a restore keeps the data of before, and the worker waits until it is final', () => {
  return withFolder((folder) => {
    const done = restore(folder)

    assert.equal(done.status, 0, done.output)
    assert.deepEqual(databasesOf(folder), { own: 'backup', _before_: 'present' })
    assert.deepEqual(runningIn(folder), ALL)

    const all = calls(folder)
    const steps = [/^stop .*worker$/m, /put-back-files/, /leaving=_previous/, /started api with backup/, /kept=/, /started worker/]
    const places = steps.map((step) => all.search(step))

    assert.ok(!places.includes(-1), all)
    assert.deepEqual(places, places.toSorted((a, b) => a - b))
    assert.equal(all.match(/started .*worker/g).length, 1)
  })
})

for (const [when, extra] of [
  ['the database is not readable', { FAKE_FAIL: 'pg_restore' }],
  ['the files are not copied', { FAKE_FAIL: 'put-back-files' }],
  ['the copy cannot be prepared', { FAKE_FAIL: 'prepare-database' }],
  ['the owner stops it while it copies', { FAKE_STOP_AT: 'put-back-files' }],
  ['the databases cannot be swapped', { FAKE_FAIL: SWAP }],
  ['the owner stops it right after the switch', { FAKE_STOP_AT: SWAP }],
  ['the owner stops it during the switch', { FAKE_STOP_DURING: SWAP }],
  ['the owner stops it while the copy is being made', { FAKE_STOP_DURING: '--set about=' }],
  ['the owner stops it while the worker stops', { FAKE_STOP_DURING: '^stop .* 30 worker$' }],
  ['the owner stops it while Filamentry stops', { FAKE_STOP_DURING: '^stop .* worker api$' }],
  ['Filamentry does not start with the backup', { FAKE_NOT_READY_WITH: 'backup' }],
  ['another database is in use than expected', { FAKE_FAIL: 'is-in-use' }],
  ['the last step fails', { FAKE_FAIL: MAKE_FINAL }],
  ['PostgreSQL is away for a moment after the switch', { FAKE_AWAY_AT: SWAP, FAKE_AWAY_FOR: '8' }],
]) {
  test(`the present data is in use again when ${when}`, () => {
    return withFolder((folder) => {
      const failed = restore(folder, { FILAMENTRY_START_TIMEOUT_S: '5', ...extra })

      assert.equal(failed.status, 1, failed.output)
      assert.match(failed.output, RUNS_WITH_OLD_DATA)
      assert.deepEqual(databasesOf(folder), PRESENT)
      assert.deepEqual(runningIn(folder), ALL)
      assert.match(calls(folder), /restore-stopped/)
      assert.doesNotMatch(calls(folder), /started .*worker with backup/)
    })
  })
}

test('without an answer of the database nobody claims to know which data is in use', () => {
  return withFolder((folder) => {
    const failed = restore(folder, { FAKE_AWAY_AT: SWAP })

    assert.equal(failed.status, 1)
    assert.match(failed.output, IS_UNKNOWN)
    assert.doesNotMatch(failed.output, RUNS_WITH_OLD_DATA)
    assert.deepEqual(databasesOf(folder), SWITCHED)
    assert.doesNotMatch(calls(folder), /started .*worker/)
  })
})

test('a closed terminal does not keep the present data from coming back', () => {
  return withFolder((folder) => {
    assert.equal(restore(folder, { isUnread: true, FAKE_STOP_AT: SWAP }).status, 1)

    assert.deepEqual(databasesOf(folder), PRESENT)
    assert.deepEqual(runningIn(folder), ALL)
    assert.match(calls(folder), /restore-stopped/)
  })
})

for (const [when, extra] of [
  ['its output goes to a command that ends too', { isPiped: true }],
  ['the signal comes several times', { FAKE_STOP_TIMES: '5' }],
]) {
  test(`a stop brings the present data back when ${when}`, () => {
    return withFolder((folder) => {
      assert.equal(restore(folder, { FAKE_STOP_AT: SWAP, ...extra }).status, 1)

      assert.deepEqual(databasesOf(folder), PRESENT)
      assert.deepEqual(runningIn(folder), ALL)
      assert.match(calls(folder), /restore-stopped/)
    })
  })
}

test('signals that keep coming do not end the way back', () => {
  return withFolder((folder) => {
    const failed = restore(folder, { FAKE_STOP_AT: `${SWAP}|${SWAP_BACK}|^start|health/ready`, FAKE_STOP_TIMES: '3' })

    assert.equal(failed.status, 1, failed.output)
    assert.deepEqual(databasesOf(folder), PRESENT)
    assert.deepEqual(runningIn(folder), ALL)
    assert.match(calls(folder), /restore-stopped/)
  })
})

test('a stop during the last step comes too late: the restore is done', () => {
  return withFolder((folder) => {
    const done = restore(folder, { FAKE_STOP_AT: MAKE_FINAL })

    assert.equal(done.status, 0, done.output)
    assert.deepEqual(databasesOf(folder), { own: 'backup', _before_: 'present' })
    assert.deepEqual(runningIn(folder), ALL)
    assert.doesNotMatch(calls(folder), /restore-stopped/)
  })
})

test('a last step that was done without an answer counts as done', () => {
  return withFolder((folder) => {
    const done = restore(folder, { FILAMENTRY_START_TIMEOUT_S: '5', FAKE_AWAY_AT: MAKE_FINAL, FAKE_AWAY_FOR: '2' })

    assert.equal(done.status, 0, done.output)
    assert.deepEqual(databasesOf(folder), { own: 'backup', _before_: 'present' })
    assert.deepEqual(runningIn(folder), ALL)
  })
})

test('a last step that may be done or not is never undone', () => {
  return withFolder((folder) => {
    const open = restore(folder, { FAKE_AWAY_AT: MAKE_FINAL })

    assert.equal(open.status, 1)
    assert.match(open.output, IS_UNKNOWN)
    assert.doesNotMatch(open.output, RUNS_WITH_OLD_DATA)
    assert.deepEqual(databasesOf(folder), { own: 'backup', _before_: 'present' })

    // PostgreSQL is back, and the next run brings the worker back too.
    writeFileSync(join(folder, 'away'), '\n')
    const next = runScript(folder, 'restore', [], { FAKE_AWAY_FOR: '1' })

    assert.equal(next.status, 0, next.output)
    assert.deepEqual(runningIn(folder), ALL)
  })
})

// --- What the question says -----------------------------------------------------------------------

const PASSWORD_COMES_BACK = /The password of then comes back/

for (const [title, answer, expected, other] of [
  ['your own backup', {}, /What changed since then is lost: 2 changes\./, false],
  [
    'a backup of other data',
    { FAKE_WHOSE: 'other_data', FAKE_CHANGES: 'unknown' },
    /This backup holds other data than Filamentry has now\. Everything in Filamentry now is replaced\./,
    true,
  ],
  [
    'a backup from before a restore',
    { FAKE_WHOSE: 'before_restore', FAKE_CHANGES: 'unknown', FAKE_RESTORED_AT: '15 January, 18:05' },
    /before the restore of 15 January, 18:05\. Everything since that restore is lost\./,
    false,
  ],
]) {
  test(`before a restore the owner hears what is lost: ${title}`, () => {
    return withFolder((folder) => {
      const done = restore(folder, answer)

      assert.equal(done.status, 0, done.output)
      assert.match(done.output, expected)
      assert.match(done.output, PASSWORD_COMES_BACK)
      assert.equal(/prepare-database .* --replaces-other-data/.test(calls(folder)), other)

      // The app compares the mark, and nobody ever sees it.
      assert.match(calls(folder), new RegExp(`describe ${NAME} .* 3 --mark ${MARK}`))
      assert.ok(!done.output.includes(MARK), done.output)
    })
  })
}

// The app's side of the same case, with these numbers: test_storage_other_data.py.
test('a backup of another Filamentry with 40 entries, where this one has 100, is never 60 changes', () => {
  return withFolder((folder) => {
    const otherMark = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee'
    writeBackup(folder, { mark: otherMark, entries: 40 })

    const asked = runScript(folder, 'restore', [NAME], {
      input: 'no\n',
      FAKE_WHOSE: 'other_data',
      FAKE_CHANGES: 'unknown',
    })

    assert.equal(asked.status, 0, asked.output)
    assert.match(calls(folder), new RegExp(`describe ${NAME} \\S+ 40 --mark ${otherMark}$`, 'm'))
    assert.ok(
      asked.output.includes(
        'This backup holds other data than Filamentry has now. Everything in Filamentry now is replaced.\n',
      ),
      asked.output,
    )
    assert.doesNotMatch(asked.output, /changed since then|\d+ changes?/)
    assert.match(asked.output, /Nothing was changed\./)
    assert.deepEqual(databasesOf(folder), PRESENT)
  })
})

test('nothing is lost in a Filamentry that is not set up yet', () => {
  return withFolder((folder) => {
    const answer = { FAKE_WHOSE: 'other_data', FAKE_CHANGES: 'unknown', FAKE_IS_SET_UP: 'no' }
    const done = restore(folder, answer)

    assert.equal(done.status, 0, done.output)
    assert.match(done.output, /the backup of 15 January, 03:00\.\nNothing is lost: this Filamentry isn't set up yet\.\n/)
    assert.doesNotMatch(done.output, PASSWORD_COMES_BACK)
    assert.doesNotMatch(done.output, /other data/)
    assert.doesNotMatch(calls(folder), /--replaces-other-data/)
  })
})

// --- A run after one that broke off ---------------------------------------------------------------

test('a new restore never starts on top when the database does not answer', () => {
  return withFolder((folder) => {
    setDatabases(folder, SWITCHED)

    const refused = restore(folder, { FAKE_FAIL: 'psql' })

    assert.equal(refused.status, 1)
    assert.deepEqual(databasesOf(folder), SWITCHED)
    assert.doesNotMatch(calls(folder), /^(stop|start) /m)
  })
})

test('"finish" goes on with the backup that is in use', () => {
  return withFolder((folder) => {
    const done = resume(folder, 'finish')

    assert.equal(done.status, 0, done.output)
    assert.deepEqual(databasesOf(folder), { own: 'backup', _before_: 'present' })
  })
})

test('"back" tells how much was changed since, and keeps that too', () => {
  return withFolder((folder) => {
    const back = resume(folder, 'back')

    assert.equal(back.status, 0, back.output)
    assert.match(back.output, /2 changes/)
    assert.deepEqual(databasesOf(folder), { own: 'present', _before_: 'backup' })
    assert.deepEqual(runningIn(folder), ALL)

    // The worker deletes what its database doesn't name, so the pictures are protected before that.
    const all = calls(folder)
    assert.ok(all.indexOf('keep-pictures') < all.search(/started .*worker with present/), all)
    assert.notEqual(all.indexOf('keep-pictures'), -1)
  })
})

test('"finish" that fails days later keeps what was changed since', () => {
  return withFolder((folder) => {
    const failed = resume(folder, 'finish', { FAKE_NOT_READY_WITH: 'backup' })

    assert.equal(failed.status, 1)
    assert.deepEqual(databasesOf(folder), { own: 'present', _before_: 'backup' })
  })
})

test('"back" works beside a half copy of another restore', () => {
  return withFolder((folder) => {
    setDatabases(folder, { _restoring: 'half' })

    const back = resume(folder, 'back')

    assert.equal(back.status, 0, back.output)
    assert.deepEqual(databasesOf(folder), { own: 'present', _before_: 'backup' })
  })
})

test('"back" that breaks off can be asked again', () => {
  return withFolder((folder) => {
    const failed = resume(folder, 'back', { FAKE_FAIL: SWAP_BACK })

    assert.equal(failed.status, 1)
    assert.doesNotMatch(failed.output, /runs with the data it had/)
    assert.deepEqual(databasesOf(folder), SWITCHED)

    assert.equal(runScript(folder, 'restore', [], { input: 'back\n' }).status, 0)
    assert.deepEqual(databasesOf(folder), { own: 'present', _before_: 'backup' })
  })
})

for (const [answer, expected] of [
  ['back', PRESENT],
  ['finish\nyes', { own: 'backup', _before_: 'present' }],
  ['', { own: 'present', _restoring: 'half' }],
]) {
  test(`a half copy, answered with ${JSON.stringify(answer)}`, () => {
    return withFolder((folder) => {
      writeBackup(folder)
      setDatabases(folder, { _restoring: 'half' })

      const ended = runScript(folder, 'restore', [], { input: `${answer}\n` })

      assert.equal(ended.status, 0, ended.output)
      assert.deepEqual(databasesOf(folder), expected)
    })
  })
}
