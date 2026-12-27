# shellcheck shell=bash
# Shared by scripts/backup and scripts/restore. Sourced, never run by itself.
#
# Both work on the Filamentry that was started from this folder. They only use its containers, so
# they never read .env, and no password appears on a command line.

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"

BACKUP_NAME='^[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{4}(-[0-9]{1,3})?$'
# Which set of data a backup is of: whose.py in the app compares it. Never say it.
DATA_MARK='^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$'
INSTANT='^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.]+(\+00:00|Z)$'

# Nobody may be there to read it: after its terminal was closed, a script still has to clean up.
say() {
  printf '%s\n' "$*" 2>/dev/null || true
}

size_text() {
  if (($1 < 1000000)); then
    printf 'less than 1 MB'
  else
    printf '%s MB' "$((($1 + 500000) / 1000000))"
  fi
}

complain() {
  say "$*" >&2
}

# ---------------------------------------------------------------- the containers

find_container() {
  local service="$1"
  local filters=(
    --filter "label=com.docker.compose.project.working_dir=$root"
    --filter "label=com.docker.compose.service=$service"
    --filter "label=com.docker.compose.oneoff=False"
  )

  if [[ -n "${COMPOSE_PROJECT_NAME:-}" ]]; then
    filters+=(--filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME")
  fi

  docker ps --all --quiet --no-trunc "${filters[@]}"
}

label_of() {
  docker inspect --format "{{index .Config.Labels \"$2\"}}" "$1"
}

is_running() {
  [[ "$(docker inspect --format '{{.State.Running}}' "$1")" == true ]]
}

refuse_more_than_one() {
  complain "More than one Filamentry was started from this folder. Say which one, for example:"
  complain "  COMPOSE_PROJECT_NAME=filamentry $0"
  exit 1
}

# Sets project, api, worker, postgres and backups_dir.
find_filamentry() {
  local name container

  for name in docker flock setsid sha256sum tar; do
    if ! command -v "$name" >/dev/null; then
      complain "This needs the command \"$name\", which isn't installed."
      exit 1
    fi
  done

  api="$(find_container api)"
  worker="$(find_container worker)"
  postgres="$(find_container postgres)"

  if [[ -z "$api" || -z "$worker" || -z "$postgres" ]]; then
    complain "No Filamentry was started from this folder ($root). Start it first."
    exit 1
  fi

  if [[ "$api$worker$postgres" == *$'\n'* ]]; then
    refuse_more_than_one
  fi

  project="$(label_of "$api" com.docker.compose.project)"

  # One container of each can still be of two that were partly removed.
  for container in "$worker" "$postgres"; do
    if [[ "$(label_of "$container" com.docker.compose.project)" != "$project" ]]; then
      refuse_more_than_one
    fi
  done

  backups_dir="$(docker inspect \
    --format '{{range .Mounts}}{{if and (eq .Destination "/data/backups") (eq .Type "bind")}}{{.Source}}{{end}}{{end}}' \
    "$api")"

  # Docker Desktop names folders as its virtual machine sees them.
  if [[ ! -d "$backups_dir" && -d "${backups_dir#/host_mnt}" ]]; then
    backups_dir="${backups_dir#/host_mnt}"
  fi

  if [[ -z "$backups_dir" ]]; then
    complain "FILAMENTRY_BACKUPS_PATH isn't a folder on this server, or Filamentry is from before"
    complain "backups existed. Set it to a folder and start Filamentry again."
    exit 1
  fi
}

# ---------------------------------------------------------------- the backups folder

# Docker makes the folder itself when Filamentry starts, and then it belongs to root.
own_new_backups_folder() {
  if [[ -w "$backups_dir" ]]; then
    return
  fi

  if [[ -d "$backups_dir" && "$(stat --format %u "$backups_dir")" == 0 && -z "$(ls -A "$backups_dir")" ]]; then
    docker run --rm --network none --volume "$backups_dir:/backups" --entrypoint chown \
      "$(docker inspect --format '{{.Image}}' "$postgres")" "$(id -u):$(id -g)" /backups >/dev/null || true
  fi

  if [[ ! -w "$backups_dir" ]]; then
    complain "You can't write in the folder for backups. This gives it to you:"
    complain "  sudo chown \"\$USER\" '$backups_dir'"
    exit 1
  fi
}

# Set by take_lock: what shows the app that this script runs, and whether another one does.
life_pid=''
is_other_running=false

# One script at a time. The lock ends with the script, however that ends.
take_lock() {
  own_new_backups_folder
  exec 9>>"$backups_dir/.lock"

  if ! flock --nonblock 9; then
    is_other_running=true
    complain "A backup or a restore is already running. Try again when it is done."
    exit 1
  fi

  chmod 644 "$backups_dir/.lock"
  show_that_it_runs "$$" 9>&- >/dev/null 2>&1 &
  life_pid=$!
}

# For the app, which can't see the lock (filamentry/storage/backups.py). Ends by itself when the
# script is killed.
show_that_it_runs() {
  while kill -0 "$1"; do
    touch "$backups_dir/.lock"
    sleep 20
  done
}

# The app sees at once that it is over. Call it at the end, also after a failure.
show_that_it_ended() {
  kill "$life_pid" 2>/dev/null || true
  touch --date '1 hour ago' "$backups_dir/.lock" || true
}

# One value of a result.json, which scripts/backup writes with one key per line.
result_value() {
  sed -n "s/^  \"$2\": \"\{0,1\}\([^\",]*\)\"\{0,1\},\{0,1\}\$/\1/p" "$1" | head -n 1
}

# ---------------------------------------------------------------- inside the containers

app_step() {
  docker exec "$api" python -m filamentry.storage.server_steps "$@"
}

app_step_with_input() {
  docker exec --interactive "$api" python -m filamentry.storage.server_steps "$@"
}

# SQL from standard input, in a database that nobody uses. The own database is :"db" there, and
# extra arguments are more variables (name=value).
server_sql() {
  local variables=()
  local variable

  for variable in "$@"; do
    variables+=(--set "$variable")
  done

  # shellcheck disable=SC2016 # expanded inside the container
  docker exec --interactive --env PGOPTIONS=--client-min-messages=warning "$postgres" sh -c \
    'exec psql --username "$POSTGRES_USER" --dbname template1 --no-psqlrc --quiet --tuples-only --no-align --set ON_ERROR_STOP=1 --set db="$POSTGRES_DB" "$@"' \
    psql "${variables[@]}"
}

# The names of the databases that a restore uses, beside that of the app:
#   <db>_restoring        the backup, while it is being put back
#   <db>_previous         the data of before, until the backup turned out to work
#   <db>_before_<moment>  the same data after that, until the next good backup
#
# So these tell how far a restore came. Prints one of:
#   nothing   no restore was left halfway
#   copying   the present data is in use, and there is a copy that may be half
#   switched  the backup is in use, and the present data waits beside it
#   unknown   PostgreSQL doesn't answer. Never take this for "nothing".
restore_state() {
  local found

  found="$(
    server_sql 2>/dev/null <<'SQL'
SELECT count(*) FILTER (WHERE datname = :'db' || '_previous'),
       count(*) FILTER (WHERE datname = :'db' || '_restoring')
  FROM pg_database
SQL
  )" || found=''

  case "$found" in
    '0|0') say nothing ;;
    '0|1') say copying ;;
    '1|0' | '1|1') say switched ;;
    *) say unknown ;;
  esac
}
