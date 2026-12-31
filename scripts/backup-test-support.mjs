// Shared by the tests of scripts/backup and scripts/restore: a stand-in for Docker and a folder to
// run them in. Holds no tests itself.

import { spawnSync } from 'node:child_process'
import {
  chmodSync,
  closeSync,
  mkdirSync,
  mkdtempSync,
  openSync,
  readFileSync,
  readdirSync,
  rmSync,
  writeFileSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import { delimiter, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const scripts = fileURLToPath(new URL('.', import.meta.url))
export const NAME = '2026-01-15-0300'
const SCRIPTS = [
  'backup',
  'restore',
  'backup-tools.sh',
  'restore-databases.sh',
  'make-backups-folder',
  'up-dev',
  'wt.mjs',
]
export const MARK = '0f0e0d0c-0b0a-4908-8706-050403020100'
const EMPTY_SHA256 = 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'

// Stands in for Docker: three containers, databases that can be renamed, and an app that notes what
// it was asked. "databases/" has one file per database, named by its suffix ("own" for the one of the
// app), with what it holds. "running/" has one file per running container.
//   FAKE_FAIL       a call that matches fails
//   FAKE_STOP_AT    a call that matches is done, and then everybody gets the signal of a closed terminal
//   FAKE_STOP_DURING  the same signal comes while the first call that matches is under way. Its work
//                   isn't done yet, and goes on without the command that asked for it
//   FAKE_STOP_TIMES how often that signal comes, one right after the other; once without it
//   FAKE_FIRST      the first and only line of the app about a backup, in place of its facts
//   FAKE_AWAY_AT    a call that matches is done, but PostgreSQL goes away before it answers
//   FAKE_AWAY_FOR   after so many questions PostgreSQL is back; without it, it stays away
const FAKE_DOCKER = `#!/usr/bin/env bash
arguments="$*"
input=''
databases="$FAKE_FOLDER/databases"
printf '%s\\n' "$arguments" >>"$FAKE_FOLDER/calls"

matches() {
  [[ -n "$1" && "$arguments" =~ $1 ]]
}

rename() {
  [[ -e "$databases/$1" && ! -e "$databases/$2" ]] && mv "$databases/$1" "$databases/$2"
}

value_of() {
  sed -n "s/.*--set $1=\\([^ ]*\\).*/\\1/p" <<<"$arguments"
}

postgres_is_away() {
  [[ -e "$FAKE_FOLDER/away" ]] || return 1
  echo >>"$FAKE_FOLDER/away"
  [[ -z "\${FAKE_AWAY_FOR:-}" ]] || (("$(wc -l <"$FAKE_FOLDER/away")" <= FAKE_AWAY_FOR))
}

query() {
  input="$(cat)"
  postgres_is_away && exit 2

  case "$input" in
    *FILTER*)
      printf '%s|%s\\n' "$(ls "$databases" | grep -c '^_previous$')" "$(ls "$databases" | grep -c '^_restoring$')"
      ;;
    *pg_terminate_backend*)
      # Both renames or none.
      [[ -e "$databases/$(value_of coming)" ]] || exit 3
      rename own "$(value_of leaving)" && rename "$(value_of coming)" own || exit 3
      ;;
    *'DROP DATABASE IF EXISTS'*)
      # It waits for a rename that is under way, but doesn't see a database that is still being made.
      while grep -qs 'leaving=' "$FAKE_FOLDER/under-way"; do sleep 0.05; done
      rm -f "$databases/$(value_of suffix)"
      ;;
    *'CREATE DATABASE'*) echo backup >"$databases/_restoring" ;;
    *shobj_description*) echo '${NAME} 2026-01-15T02:00:00+00:00' ;;
    *"AS old_name"*)
      rename _previous "$(value_of kept)" || exit 3
      echo "app$(value_of kept)"
      ;;
    *"SELECT :'db'"*) echo app ;;
  esac
}

# To the script and what it started, as from a terminal. Not to what has a session of its own.
send_stop() {
  local time

  for ((time = 0; time < \${FAKE_STOP_TIMES:-1}; time++)); do kill -HUP -- "-$FAKE_TERMINAL"; done
}

if matches "\${FAKE_FAIL:-}"; then
  exit 1
fi

if matches "\${FAKE_STOP_DURING:-}" && [[ ! -e "$FAKE_FOLDER/stopped" ]]; then
  : >"$FAKE_FOLDER/stopped"
  [[ "$arguments" != *--interactive* ]] || input="$(cat)"

  FAKE_STOP_DURING='' setsid bash -c \\
    'echo "$*" >"$FAKE_FOLDER/under-way"; sleep 1; "$0" "$@"; status=$?; rm "$FAKE_FOLDER/under-way"; exit "$status"' \\
    "$0" "$@" <<<"$input" &
  work=$!

  until [[ -e "$FAKE_FOLDER/under-way" ]]; do sleep 0.05; done

  send_stop
  # Only a command that the signal didn't end comes here.
  wait "$work"
  exit
fi

case "$arguments" in
  ps*service=api*) echo api ;;
  ps*service=worker*) echo worker ;;
  ps*service=postgres*) echo postgres ;;
  inspect*Running*) [[ -e "$FAKE_FOLDER/running/\${!#}" ]] && echo true || echo false ;;
  inspect*Mounts*) echo "$FAKE_FOLDER/backups" ;;
  inspect*project*postgres) echo "\${FAKE_POSTGRES_PROJECT:-synthetic-project}" ;;
  inspect*) echo synthetic-project ;;
  stop*)
    for name in api worker; do [[ "$arguments" != *$name* ]] || rm -f "$FAKE_FOLDER/running/$name"; done
    ;;
  start*)
    for name in api worker; do [[ "$arguments" != *$name* ]] || touch "$FAKE_FOLDER/running/$name"; done
    # What was in use at that moment, to see who worked with which data.
    printf 'started %s with %s\\n' "\${arguments#start }" "$(cat "$databases/own")" >>"$FAKE_FOLDER/calls"
    ;;
  *health/ready*)
    [[ -e "$FAKE_FOLDER/running/api" ]] || exit 1
    [[ -z "\${FAKE_NOT_READY_WITH:-}" || "$(cat "$databases/own")" != "$FAKE_NOT_READY_WITH" ]] || exit 1
    ;;
  *backup_copy*)
    if [[ -n "\${FAKE_FIRST:-}" ]]; then
      printf '%s\\n' "\$FAKE_FIRST"
      exit 1
    fi

    printf '%s\\n' "snapshot 1-1" "name ${NAME}" "mark ${MARK}" "at 2026-01-15T02:00:00+00:00" "entries 3" \\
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
  *'server_steps describe'*)
    printf '%s\\n' 'when 15 January, 03:00' "whose \${FAKE_WHOSE:-yours}" "changes \${FAKE_CHANGES:-2}" \\
      "restored_at \${FAKE_RESTORED_AT:-}" "is_set_up \${FAKE_IS_SET_UP:-yes}"
    ;;
  *has-room* | *put-back-files* | *pg_restore*) cat >/dev/null ;;
  *'command ANALYZE'*) ;;
  *psql*) query ;;
  *'df --block'*) printf 'Avail\\n999999999999\\n' ;;
esac

status=$?

if matches "\${FAKE_AWAY_AT:-}" && [[ ! -e "$FAKE_FOLDER/away" ]]; then
  : >"$FAKE_FOLDER/away"
  exit 2
fi

if matches "\${FAKE_STOP_AT:-}"; then
  send_stop
fi

exit "$status"
`

/** A folder with an own copy of the scripts, because they look for the stack of their own folder. */
export async function withFolder(run) {
  const folder = mkdtempSync(join(tmpdir(), 'filamentry-backup-'))

  try {
    mkdirSync(join(folder, 'scripts'))
    mkdirSync(join(folder, 'bin'))
    mkdirSync(join(folder, 'backups'))
    mkdirSync(join(folder, 'databases'))
    mkdirSync(join(folder, 'running'))
    setDatabases(folder, { own: 'present' })

    for (const name of ['api', 'worker', 'postgres']) writeFileSync(join(folder, 'running', name), '')

    for (const name of SCRIPTS) {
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

export function environment(folder, extra = {}) {
  const PATH = `${join(folder, 'bin')}${delimiter}${process.env.PATH}`

  return { PATH, HOME: folder, FAKE_FOLDER: folder, FILAMENTRY_START_TIMEOUT_S: '2', ...extra }
}

// In a session of its own, so that a signal to all of it doesn't reach the tests.
const IN_OWN_TERMINAL = 'export FAKE_TERMINAL=$$; exec "$0" "$@"'
// As "| tee log": the reader ends at the signal, and the shell waits for the script.
const THROUGH_PIPE =
  'export FAKE_TERMINAL=$$; trap : HUP; "$0" "$@" 2>&1 | cat; exit "${PIPESTATUS[0]}"'

/**
 * With isUnread nothing that the script writes arrives, as after its terminal was closed. With
 * isPiped another command reads it, which the signal of a closed terminal ends.
 */
export function runScript(
  folder,
  name,
  args = [],
  { input = '', isUnread = false, isPiped = false, ...extra } = {},
) {
  const inOwnTerminal = isPiped ? THROUGH_PIPE : IN_OWN_TERMINAL
  const command = ['--wait', 'bash', '-c', inOwnTerminal, join(folder, 'scripts', name), ...args]
  const closed = isUnread ? openSync('/dev/full', 'w') : null
  const output = closed ?? 'pipe'

  const result = spawnSync('setsid', command, {
    encoding: 'utf8',
    timeout: 60_000,
    env: environment(folder, extra),
    input,
    stdio: ['pipe', output, output],
  })

  if (closed !== null) closeSync(closed)

  return { status: result.status, output: `${result.stdout ?? ''}${result.stderr ?? ''}` }
}

export const calls = (folder) => readFileSync(join(folder, 'calls'), 'utf8')
export const resultOf = (folder, name = NAME) =>
  JSON.parse(readFileSync(join(folder, 'backups', name, 'result.json'), 'utf8'))

/** A small good backup, whose list has the checksums of its files. */
export function writeBackup(folder, { state = 'good', content = '', mark = MARK, entries = 3 } = {}) {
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
    mark,
    revision: '0011',
    checksums_sha256: sha256,
    entries,
    originals: 0,
    database_bytes: 10,
    size_bytes: 10,
  }
  writeFileSync(join(backup, 'result.json'), `${JSON.stringify(result, null, 2)}\n`)
}

/** Which databases there are, by suffix, and what they hold. */
export function setDatabases(folder, databases) {
  for (const [suffix, content] of Object.entries(databases)) {
    writeFileSync(join(folder, 'databases', suffix), `${content}\n`)
  }
}

/** The same, with the moment in the name of a kept database left out. */
export const databasesOf = (folder) =>
  Object.fromEntries(
    readdirSync(join(folder, 'databases')).map((suffix) => [
      suffix.replace(/^_before_\d{8}_\d{6}$/, '_before_'),
      readFileSync(join(folder, 'databases', suffix), 'utf8').trim(),
    ]),
  )

export const runningIn = (folder) => readdirSync(join(folder, 'running')).sort()
