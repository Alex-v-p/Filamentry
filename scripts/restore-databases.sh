# shellcheck shell=bash
# The databases of scripts/restore. Sourced by it, after backup-tools.sh, which tells their names.

# Two renames in one transaction: there is always exactly one database with the name of the app.
# Nobody may be connected to either, so whoever still is gets disconnected first.
swap_databases() {
  local leaving="$1" coming="$2"

  for _ in 1 2 3 4 5; do
    if server_sql leaving="$leaving" coming="$coming" 2>/dev/null <<'SQL'; then
SELECT pg_terminate_backend(pid) IS NULL FROM pg_stat_activity
  WHERE datname IN (:'db', :'db' || :'coming') AND pid <> pg_backend_pid() \g /dev/null
SELECT :'db' || :'leaving' AS leaving_name, :'db' || :'coming' AS coming_name \gset
BEGIN;
ALTER DATABASE :"db" RENAME TO :"leaving_name";
ALTER DATABASE :"coming_name" RENAME TO :"db";
COMMIT;
SQL
      return 0
    fi

    sleep 1
  done

  return 1
}

drop_database() {
  server_sql suffix="$1" <<'SQL'
SELECT :'db' || :'suffix' AS name \gset
DROP DATABASE IF EXISTS :"name" WITH (FORCE);
SQL
}

# Which backup it holds stands with the database itself, for a run that finds it later.
make_database() {
  server_sql about="$backup_name $backup_at" <<'SQL'
SELECT :'db' || '_restoring' AS name \gset
CREATE DATABASE :"name" TEMPLATE template0;
COMMENT ON DATABASE :"name" IS :'about';
SQL
}

backup_in() {
  server_sql suffix="$1" <<<"SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname = :'db' || :'suffix'"
}

# What scripts/backup looks for when it removes replaced data.
new_kept_suffix() {
  date --utc +_before_%Y%m%d_%H%M%S
}

# Makes the restore final. Prints the name that the data of before is kept under.
keep_previous_database() {
  server_sql kept="$(new_kept_suffix)" <<'SQL'
SELECT :'db' || '_previous' AS old_name, :'db' || :'kept' AS new_name \gset
ALTER DATABASE :"old_name" RENAME TO :"new_name";
SELECT :'new_name';
SQL
}

# PostgreSQL may be starting again after a crash, so this gives it time.
wait_for_restore_state() {
  local deadline=$((SECONDS + START_TIMEOUT_S))
  local state

  state="$(restore_state)"

  while [[ "$state" == unknown ]] && ((SECONDS < deadline)); do
    sleep 1
    state="$(restore_state)"
  done

  say "$state"
}

# Puts the data of before back under the name of the app, and the backup under another one.
return_to_previous() {
  local suffix_of_backup="$1"

  # Its name must be free.
  drop_database _restoring || return 1

  if swap_databases "$suffix_of_backup" _previous; then
    return 0
  fi

  # PostgreSQL can have done it, and gone away before it said so.
  case "$(wait_for_restore_state)" in
    nothing | copying) return 0 ;;
    *) return 1 ;;
  esac
}
