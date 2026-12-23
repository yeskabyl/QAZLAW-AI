#!/bin/bash
# Saves the platform into a folder and brings it back. Runs in the container "backup":
#
#   docker compose run --rm backup                 save the database and the contracts
#   docker compose run --rm backup list            show what was saved
#   docker compose run --rm backup restore NAME    bring it back, into an installation without users
#
# docs/deployment.md explains what else is needed, above all the encryption key.
set -euo pipefail
umask 077

readonly backups=/backups contracts=/data/documents secrets=/run/qazlaw
readonly name_of_a_backup='20[0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]-[0-9][0-9]-[0-9][0-9]Z'
PGPASSWORD="$(cat "$secrets/qazlaw_database_password")"
export PGPASSWORD PGCONNECT_TIMEOUT=10

fail() {
  echo "$*" >&2
  exit 1
}

query() {
  psql --no-psqlrc --quiet --tuples-only --no-align --command "$1"
}

# Shows whether two installations have the same key, and nothing about the key itself.
key_mark() {
  sha256sum < "$secrets/qazlaw_encryption_key" | cut -d ' ' -f 1
}

save() {
  local name part status=0
  name="$(date -u +%Y-%m-%dT%H-%M-%SZ)"
  part="$backups/.$name.part"
  mkdir "$part"
  trap 'rm -rf "$part"' EXIT
  # The database first. A contract that its owner deletes in between is then missing from the files, which is
  # what the owner wanted. The other way round a new contract would have no file.
  pg_dump --format=custom --file="$part/database.dump"
  tar --create --file="$part/contracts.tar" --directory="$contracts" --exclude='*.half' . || status=$?
  [ "$status" -le 1 ] || fail "The contracts could not be read." # 1: a file went away while tar was working
  key_mark > "$part/key.sha256"
  (cd "$part" && sha256sum database.dump contracts.tar key.sha256 > SHA256SUMS)
  mv "$part" "$backups/$name"
  trap - EXIT
  echo "Saved $name ($(du -sh "$backups/$name" | cut -f 1))."
  if [ "${KEEP_DAYS:-0}" -gt 0 ]; then
    find "$backups" -mindepth 1 -maxdepth 1 -type d -name "$name_of_a_backup" -mtime "+$KEEP_DAYS" \
      -print -exec rm -rf {} + | sed 's|.*/|Deleted the old backup |'
  fi
}

list() {
  find "$backups" -mindepth 1 -maxdepth 1 -type d -name "$name_of_a_backup" -printf '%f\n' | sort
}

restore() {
  local from="$backups/${1:?Which one? Look with: docker compose run --rm backup list}" users=0
  [ -f "$from/SHA256SUMS" ] || fail "There is no backup with the name $1."
  (cd "$from" && sha256sum --check --quiet --strict SHA256SUMS) || fail "This backup is damaged."
  [ "$(cat "$from/key.sha256")" = "$(key_mark)" ] ||
    fail "This backup was made with another encryption key, and nobody could read the contracts in it." \
      "Bring the old key into an empty installation first, see docs/deployment.md."
  [ "$(query "select count(*) from pg_stat_activity where datname = current_database()
    and backend_type = 'client backend' and pid <> pg_backend_pid()")" = 0 ] ||
    fail "The platform is running. Stop it first: docker compose stop api worker"
  [ "$(query "select to_regclass('users') is null")" = t ] || users="$(query "select count(*) from users")"
  [ "$users" = 0 ] || fail "This installation has users. A backup is only brought back into an empty one."

  # Everything is prepared beside the old database. The last command puts it into its place.
  dropdb --if-exists restored
  createdb restored
  pg_restore --exit-on-error --no-owner --dbname=restored "$from/database.dump"
  tar --extract --file="$from/contracts.tar" --directory="$contracts" --same-owner
  psql --no-psqlrc --quiet --dbname=postgres --set=ON_ERROR_STOP=1 \
    --command "drop database \"$PGDATABASE\"" --command "alter database restored rename to \"$PGDATABASE\""
  echo "Restored $1. Start the platform again: docker compose up -d --wait"
}

case "${1:-save}" in
  save) save ;;
  list) list ;;
  restore) restore "${2:-}" ;;
  *) fail "Use: save, list or restore NAME" ;;
esac
