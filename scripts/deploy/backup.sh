# shellcheck shell=bash
# Backup, restore and restore test for scripts/deploy/backend.sh, which sources this file. So does the backup container
# (compose/production/backup/s3-backup.sh), for the functions that only read the files of a backup.
# How to use it and what it does not cover: scripts/deploy/README.md "Backup and restore".
#
# $LABMANGO_DATA_DIR/<workspace>/backups/<workspace>-<UTC time>-<kind>/
#   manifest       what is in the backup, the release that was running, and the one being deployed
#   database.dump  pg_dump custom format (bundled database only)
#   uploads.tar    the media folder (USE_MINIO=False only)
#   SHA256SUMS     checksums of the files above

backup_kinds=(regular before-deploy before-restore)
backup_id=          # set by create_backup
protected_backup=   # never deleted by prune_backups: the one being restored
partial_dir=        # unfinished backup
test_container=     # throwaway database of restore-test

# What an aborted restore has to do. prepare: only remove the copies. stopped: also swap back what was swapped and
# start the app. live: the restored data stays, start the app.
restore_stage=
restore_name=; restore_id=; restore_stamp=; restore_db=; restore_uploads=
app_services=(django celeryworker celerybeat)

# --- Cleanup: every failure and signal ends here ------------------------------------------------------------
cleanup() {
  local rc=$?
  trap - EXIT
  trap '' INT TERM HUP PIPE   # a second Ctrl-C, a closed terminal or a closed pipe must not cut this short
  set +e
  [ -z "$restore_stage" ] || insulated=yes
  [ "$rc" -eq 0 ] || remove_helpers
  [ -z "$partial_dir" ] || rm -rf -- "$partial_dir"
  [ -z "$test_container" ] || remove_test_container "$test_container"
  if [ -n "$restore_stage" ]; then
    if [ "$restore_stage" = live ]; then finish_restored; else undo_restore; fi
  fi
  exit "$rc"
}
on_signal() { trap '' INT TERM HUP PIPE; exit "$1"; }
trap cleanup EXIT
trap 'on_signal 130' INT
trap 'on_signal 143' TERM HUP PIPE

# --- Backups on this server ---------------------------------------------------------------------------------
backups_dir() { printf '%s/backups' "$(state_dir "$1")"; }
manifest_value() { sed -n "s/^$2=//p" "$1/manifest" | tail -n 1; }

# Backups this script made for the workspace, newest first; optionally of one kind only.
list_backups() {
  local name=$1 kind=${2:-} d id
  for d in "$(backups_dir "$name")"/*/; do
    d=${d%/}; id=${d##*/}
    if [ -L "$d" ] || [ ! -f "$d/SHA256SUMS" ] || [ ! -f "$d/manifest" ]; then continue; fi
    [[ "$id" =~ ^"$name"-([0-9]{8}T[0-9]{6}Z)-(regular|before-deploy|before-restore)$ ]] || continue
    [ -z "$kind" ] || [ "${BASH_REMATCH[2]}" = "$kind" ] || continue
    [ "$(manifest_value "$d" workspace)" = "$name" ] || continue
    printf '%s %s\n' "${BASH_REMATCH[1]}" "$id"
  done | sort -r | cut -d ' ' -f 2
}

newest_database_backup() {
  local id
  while read -r id; do
    if [ -f "$(backups_dir "$1")/$id/database.dump" ]; then printf '%s' "$id"; return 0; fi
  done < <(list_backups "$1")
}

require_backup() {
  local name=$1 id=$2
  grep -qxF -- "$id" <<<"$(list_backups "$name")" \
    || die "no backup '$id' in $(backups_dir "$name"); list them with: scripts/deploy/backend.sh backups $name"
}

cmd_backups() {
  local name=$1 id dir deploying; validate_name "$name"
  while read -r id; do
    dir=$(backups_dir "$name")/$id; deploying=$(manifest_value "$dir" deploying)
    printf '%s  %s  release %s%s\n' "$id" "$(du -sh "$dir" | cut -f 1)" "$(manifest_value "$dir" release)" \
      "${deploying:+, before deploying $deploying}"
  done < <(list_backups "$name")
}

# How many backups of a kind to keep.
backup_keep() {
  local key=BACKUP_KEEP_AUTOMATIC v
  [ "$1" != regular ] || key=BACKUP_KEEP
  v=$(config_value x-backend-sh "$key")
  [[ "$v" =~ ^[1-9][0-9]{0,3}$ ]] || die "$key must be a whole number from 1 to 9999"
  printf '%s' "$v"
}

# Delete old backups, by count and per kind. Runs only after a new backup was verified, so the newest good one
# always stays; the newest one with a database stays too, even when newer ones hold uploads only.
# Deploying the same release again does not count: retries of a bad release must not push out the backup that was
# taken when the good one was still running. Of those repeats the newest two stay.
prune_backups() {
  local name=$1 dir kind keep id newest_db kept repeats
  dir=$(backups_dir "$name")
  newest_db=$(newest_database_backup "$name")
  for kind in "${backup_kinds[@]}"; do
    keep=$(backup_keep "$kind") || exit 1
    kept=0; repeats=0
    while read -r id; do
      [ -n "$id" ] || continue
      if [ "$kind" = before-deploy ] \
        && [ "$(manifest_value "$dir/$id" release)" = "$(manifest_value "$dir/$id" deploying)" ]; then
        repeats=$((repeats + 1)); [ "$repeats" -gt 2 ] || continue
      else
        kept=$((kept + 1)); [ "$kept" -gt "$keep" ] || continue
      fi
      case "$id" in "$newest_db"|"$protected_backup"|"$backup_id") continue ;; esac
      rm -rf -- "${dir:?}/$id" || die "cannot delete old backup $id"
      info "Deleted old backup $id"
    done <<<"$(list_backups "$name" "$kind")"
  done
}

# --- Disk space: the disk is usually shared with the live database, and filling it would stop the workspace ---
free_kb() { df -Pk "$1" | awk 'NR == 2 { print $4 }'; }

require_space() {   # what for, needed KB, free KB; 1 GB must stay free
  local need=$(($2 + 1048576))
  [ "$3" -gt "$need" ] \
    || die "not enough disk space $1: $((need / 1024)) MB needed, $(($3 / 1024)) MB free"
}

# Loading a dump needs the size of the database again, plus its write-ahead log (max_wal_size 2 GB).
check_load_space() {   # what for, container that gets the database, size in bytes, KB needed in the state folder, workspace
  local database_kb=$(($3 / 1024)) uploads_kb=$4 state docker_free docker_disk state_disk
  database_kb=$((database_kb + (database_kb < 2097152 ? database_kb : 2097152)))
  state=$(state_dir "$5")
  docker_free=$(docker exec "$2" df -Pk /var/lib/postgresql </dev/null | awk 'NR == 2 { print $4 }')
  [ -n "$docker_free" ] || die "cannot read the free space for the database"
  # One at a time: in bash 5.2 two command substitutions in one test can lose a signal.
  docker_disk=$(docker exec "$2" stat -c %d /var/lib/postgresql </dev/null)
  state_disk=$(stat -c %d "$state")
  if [ "$docker_disk" = "$state_disk" ]; then
    require_space "$1" $((database_kb + uploads_kb)) "$docker_free"
  else
    require_space "$1 (Docker's disk)" "$database_kb" "$docker_free"
    require_space "$1 ($state)" "$uploads_kb" "$(free_kb "$state")"
  fi
}

# --- Backup -------------------------------------------------------------------------------------------------
# Read a dump completely: --list alone reads only the table of contents and misses a cut-off file.
check_dump() {
  local container=$1 file=$2 toc
  toc=$(docker exec -i "$container" pg_restore --list <"$file") || return 1
  grep -q 'TABLE DATA .* django_migrations ' <<<"$toc" || return 1
  docker exec -i "$container" pg_restore --file=/dev/null <"$file"
}

# Archive the media folder. Uploads are written once under unique names; tar answers 1 when a file came or went
# while it read, so try again and give up rather than keep an archive that may miss a file.
archive_uploads() {
  local name=$1 file=$2 attempt rc
  for attempt in 1 2 3; do
    rc=0
    state_sh "$name" 'exec tar --create --file=- --numeric-owner --directory=/state media' >"$file" </dev/null || rc=$?
    [ "$rc" -ne 0 ] || return 0
    [ "$rc" -eq 1 ] || return 1
    info "Uploads changed while they were archived (attempt $attempt of 3)"
    sleep 2
  done
  return 1
}

count_files() { tar --list --file="$1" | awk '!/\/$/ { n++ } END { print n + 0 }'; }

# The release that is running now; during a deploy the checkout is already the new one.
running_release() {
  local release
  release=$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "labmango-$1-django" 2>/dev/null \
    | sed -n 's/^SENTRY_RELEASE=//p') || release=
  [ -n "$release" ] || release=$(cat "$(state_dir "$1")/.release" 2>/dev/null) || release=
  printf '%s' "${release:-unknown}"
}

# create_backup <workspace> <kind>: sets backup_id. Call it as a plain command: inside "if" or "||" bash would
# ignore set -e in here.
create_backup() {
  local name=$1 kind=$2 dir container stamp database=external uploads=minio db_bytes=0 uploads_kb=0 files=0 f
  local deploying='' image='' db_owner=''
  local contents=(manifest)
  dir=$(backups_dir "$name"); container=$(postgres_container "$name")
  [ "$database_mode" != bundled ] || database=included
  uses_minio || uploads=included
  [ "$database$uploads" != externalminio ] \
    || die "nothing to back up here: $name uses an external database and MinIO; back those up where they run"
  for f in "${backup_kinds[@]}"; do backup_keep "$f" >/dev/null || exit 1; done

  (umask 077; mkdir -p "$dir") || die "cannot create $dir"
  chmod 700 "$dir"
  rm -rf -- "$dir"/.partial-*   # left by a killed run; the lock is ours
  if [ "$database" = included ]; then
    is_running "$container" || die "the database container $container is not running"
    db_bytes=$(admin_sql "$container" "SELECT pg_database_size('$db_name')") || die "cannot read database $db_name"
    db_owner=$(database_owner "$container" "$db_name") || die "cannot read the owner of $db_name"
    image=$(docker inspect -f '{{.Config.Image}}' "$container") || die "cannot read the image of $container"
  fi
  if [ "$uploads" = included ]; then
    [ -d "$(state_dir "$name")/media" ] || die "$(state_dir "$name")/media not found; deploy $name first"
    uploads_kb=$(state_sh "$name" 'du -sk /state/media' </dev/null) || die "cannot read the uploads of $name"
    uploads_kb=${uploads_kb%%[[:space:]]*}
  fi
  require_space "for a backup of $name" $((db_bytes / 1024 + uploads_kb)) "$(free_kb "$dir")"

  stamp=$(date -u +%Y%m%dT%H%M%SZ)
  while [ -e "$dir/$name-$stamp-$kind" ]; do sleep 1; stamp=$(date -u +%Y%m%dT%H%M%SZ); done
  partial_dir=$dir/.partial-$stamp
  (umask 077; mkdir "$partial_dir") || die "cannot create $partial_dir"
  info "Backing up $name ($kind)"

  # The database first: a file uploaded after the dump is only extra, never missing.
  if [ "$database" = included ]; then
    (umask 077; pg_admin "$container" pg_dump --format=custom -d "$db_name" >"$partial_dir/database.dump" </dev/null) \
      || die "pg_dump failed; no backup was made"
    check_dump "$container" "$partial_dir/database.dump" || die "the database dump is not usable; no backup was made"
    contents+=(database.dump)
  else
    info "WARNING: the database of $name is external and is NOT in this backup; back it up where it runs"
  fi
  if [ "$uploads" = included ]; then
    (umask 077; : >"$partial_dir/uploads.tar")
    archive_uploads "$name" "$partial_dir/uploads.tar" || die "cannot archive the uploads; no backup was made"
    files=$(count_files "$partial_dir/uploads.tar") || die "the uploads archive is not readable; no backup was made"
    contents+=(uploads.tar)
  else
    info "WARNING: the uploads of $name are in MinIO and are NOT in this backup; back them up there"
  fi
  [ "$kind" != before-deploy ] || deploying=$(checkout_release)
  (umask 077; printf '%s\n' format=1 "workspace=$name" "kind=$kind" "created=$stamp" "release=$(running_release "$name")" \
    "deploying=$deploying" "database=$database" "database_bytes=$db_bytes" "database_owner=$db_owner" \
    "postgres_image=$image" "uploads=$uploads" \
    "uploads_files=$files" >"$partial_dir/manifest") || die "cannot write the manifest"
  (umask 077; cd "$partial_dir" && sha256sum "${contents[@]}" >SHA256SUMS) || die "cannot write checksums"
  sync "$partial_dir"/* || die "cannot write the backup to disk"
  verify_backup_files "$partial_dir" "$name"
  backup_id=$name-$stamp-$kind
  mv -T "$partial_dir" "$dir/$backup_id" || die "cannot finish the backup"
  partial_dir=
  info "Backup $dir/$backup_id ($(du -sh "$dir/$backup_id" | cut -f 1), database: $database, uploads: $uploads)"
  prune_backups "$name"
}

# Die unless the folder holds a complete backup of the workspace and every checksum matches.
verify_backup_files() {
  local dir=$1 name=$2 listed expected=manifest
  [ -f "$dir/manifest" ] && [ -f "$dir/SHA256SUMS" ] || die "$dir is not a complete backup"
  [ "$(manifest_value "$dir" format)" = 1 ] || die "$dir has an unknown backup format"
  [ "$(manifest_value "$dir" workspace)" = "$name" ] || die "$dir is not a backup of $name"
  [ "$(manifest_value "$dir" database)" != included ] || expected+=" database.dump"
  [ "$(manifest_value "$dir" uploads)" != included ] || expected+=" uploads.tar"
  listed=$(sed 's/^[0-9a-f]* [ *]//' "$dir/SHA256SUMS" | tr '\n' ' ')
  [ "$listed" = "$expected " ] || die "$dir/SHA256SUMS does not list exactly: $expected"
  (cd "$dir" && sha256sum --check --strict --quiet SHA256SUMS >&2) || die "checksum mismatch: $dir is damaged"
  [[ "$(manifest_value "$dir" database_bytes)" =~ ^[0-9]+$ ]] || die "$dir/manifest has no database size"
}

# Copy to BACKUP_COPY_TO: a folder on a mounted share, or [user@]host:/folder over SSH. SHA256SUMS goes last, so an
# interrupted copy is not a valid backup.
copy_marker=.labmango-backups
copy_backup() {
  local name=$1 id=$2 target source not_copied
  not_copied="backup $id is on this server but was NOT copied"
  target=$(config_value x-backend-sh BACKUP_COPY_TO); target=${target%/}
  # Compose already replaced an unquoted $NAME, usually with nothing, so look for it in the file.
  if [[ "$target" =~ [[:space:]\$] ]] \
    || grep -qE '^[[:space:]]*(export[[:space:]]+)?BACKUP_COPY_TO[[:space:]]*=[^#]*\$' "$(state_dir "$name")/.backend"; then
    die "$not_copied: BACKUP_COPY_TO must not contain spaces or \$"
  fi
  [ -n "$target" ] || return 0
  source=$(backups_dir "$name")/$id
  command -v rsync >/dev/null || die "$not_copied: rsync is not installed"
  case "$target" in
    -*) die "$not_copied: BACKUP_COPY_TO must be a folder or host:/folder" ;;
    *:*) ;;
    # An unmounted share is an ordinary empty folder on this server's own disk. The marker is on the share.
    *) [ -f "$target/$copy_marker" ] \
         || die "$not_copied: $target/$copy_marker not found. Is the share mounted? For a new share: touch it once" ;;
  esac
  local rsync=(rsync --archive --no-owner --no-group --timeout=300 --rsh="ssh -o BatchMode=yes -o ConnectTimeout=20")
  if ! "${rsync[@]}" --exclude=SHA256SUMS "$source" "$target/" \
    || ! "${rsync[@]}" "$source/SHA256SUMS" "$target/$id/"; then
    die "$not_copied to BACKUP_COPY_TO"
  fi
  info "Copied $id to BACKUP_COPY_TO"
}

cmd_backup() {
  local name=$1; require_state "$name"
  lock_workspace "$name"
  refuse_unfinished_restore "$name"
  load_config "$name"
  create_backup "$name" regular
  copy_backup "$name" "$backup_id"
}

# --- Backups in a bucket, made by the backup container (compose/production/backup/s3-backup.sh) ------------------
require_backup_container() {
  local container; container=$(backup_container "$1")
  refuse_unfinished_restore "$1"
  is_running "$container" || die "$container is not running: put backup into COMPOSE_PROFILES in .backend and deploy $1;" \
    "then see: scripts/deploy/backend.sh logs $1 backup"
}

# Without the lock: the container takes it itself, and only while it reads the data.
cmd_backup_now() {
  local name=$1; require_state "$name"
  require_backup_container "$name"
  local rc=0
  docker exec "$(backup_container "$name")" s3-backup now </dev/null || rc=$?
  [ "$rc" -ne 3 ] || die "the new backup of $name is complete and in the bucket, but old ones could not be deleted"
  [ "$rc" -eq 0 ] || die "the backup of $name to the bucket failed"
}

cmd_remote_backups() {
  local name=$1 remote id bytes; require_state "$name"
  require_backup_container "$name"
  remote=$(docker exec "$(backup_container "$name")" s3-backup list </dev/null) || die "cannot list the bucket of $name"
  while read -r id bytes; do
    [ -z "$id" ] || printf '%s  %s\n' "$id" "$(numfmt --to=iec "$bytes")"
  done <<<"$remote"
}

cmd_fetch() {
  local name=$1 id=$2 container dir remote bytes f files=(manifest)
  require_state "$name"
  [[ "$id" =~ ^"$name"-[0-9]{8}T[0-9]{6}Z-regular$ ]] \
    || die "'$id' is not a backup of $name in the bucket; list them with: scripts/deploy/backend.sh remote-backups $name"
  lock_workspace "$name"
  require_backup_container "$name"
  container=$(backup_container "$name"); dir=$(backups_dir "$name")
  [ ! -e "$dir/$id" ] && [ ! -L "$dir/$id" ] || die "$dir/$id already exists"
  remote=$(docker exec "$container" s3-backup list </dev/null) || die "cannot list the bucket of $name"
  bytes=$(awk -v id="$id" '$1 == id { print $2 }' <<<"$remote")
  [ -n "$bytes" ] || die "no complete backup '$id' in the bucket; list them with: scripts/deploy/backend.sh remote-backups $name"
  (umask 077; mkdir -p "$dir") || die "cannot create $dir"
  chmod 700 "$dir"
  rm -rf -- "$dir"/.partial-*   # left by a killed run; the lock is ours
  require_space "to fetch $id" $((bytes / 1024)) "$(free_kb "$dir")"
  partial_dir=$dir/.partial-$id
  (umask 077; mkdir "$partial_dir") || die "cannot create $partial_dir"
  info "Downloading $id ($(numfmt --to=iec "$bytes"))"
  fetch_file() {
    (umask 077; docker exec "$container" s3-backup cat "$id" "$1" >"$partial_dir/$1" </dev/null) || die "cannot download $1 of $id"
  }
  fetch_file manifest
  [ "$(manifest_value "$partial_dir" database)" != included ] || files+=(database.dump)
  [ "$(manifest_value "$partial_dir" uploads)" != included ] || files+=(uploads.tar)
  for f in "${files[@]:1}" SHA256SUMS; do fetch_file "$f"; done
  verify_backup_files "$partial_dir" "$name"
  sync "$partial_dir"/* || die "cannot write the backup to disk"
  mv -T "$partial_dir" "$dir/$id" || die "cannot finish the download"
  partial_dir=
  info "Fetched $dir/$id. Next: scripts/deploy/backend.sh restore-test $name $id, and restore"
}

# Before migrations change an existing bundled database. An external one is backed up where it runs; its uploads are here.
backup_before_deploy() {
  local name=$1 container migrated owner upload
  if [ "$database_mode" = external ]; then
    if uses_minio; then info "External database and MinIO: nothing on this server to back up"; return 0; fi
    upload=$(state_sh "$name" 'exec find /state/media -type f -print -quit' </dev/null) \
      || die "cannot read the uploads of $name; not deploying"
    if [ -z "$upload" ]; then info "External database and no uploads yet: nothing to back up"; return 0; fi
    create_backup "$name" before-deploy
    return 0
  fi
  container=$(postgres_container "$name")
  if ! is_running "$container"; then
    volume_exists "labmango-${name}_postgres_data" || return 0   # first start
    compose "$name" up -d --wait postgres || die "the database of $name does not start; not deploying"
  fi
  owner=$(database_owner "$container" "$db_name")
  [ -n "$owner" ] || die "database $db_name does not exist in $container; not deploying"
  migrated=$(owner_sql "$container" "$owner" "$db_name" "SELECT to_regclass('public.django_migrations') IS NOT NULL") \
    || die "cannot read database $db_name; not deploying"
  if [ "$migrated" != t ]; then info "Database $db_name is still empty: nothing to back up"; return 0; fi
  [ "$(admin_sql "$container" "SELECT rolsuper FROM pg_roles WHERE rolname = '${owner//\'/\'\'}'")" != t ] \
    || info "WARNING: the app is a PostgreSQL superuser; see README.md \"A database from the first version\""
  create_backup "$name" before-deploy
}

# --- Restore ------------------------------------------------------------------------------------------------
quote_name() { printf '"%s"' "${1//\"/\"\"}"; }

# load_dump <container> <role> <empty database of that role> <dump>. As that role, never as the administrator: loading
# runs functions of the dump, and SET ROLE would not hold them back. Everything, extensions included, then belongs to it.
# The grants come afterwards, one by one: a grant to a role that does not exist here, for example a read-only one for
# Grafana, must not stop a restore. Sets missing_roles.
missing_roles=
load_dump() {
  local container=$1 role=$2 database=$3 file=$4 grants errors other failed=''
  missing_roles=
  pg_owner "$container" "$role" pg_restore --exit-on-error --no-owner --no-privileges -d "$database" <"$file" \
    || die "pg_restore of $file failed"
  grants=$(docker exec -i "$container" pg_restore --list <"$file") || die "cannot read $file"
  grants=$(grep -E '^[0-9]+; [0-9]+ [0-9]+ (DEFAULT )?ACL ' <<<"$grants") || return 0
  docker exec -i "$container" sh -c 'cat >/tmp/labmango-grants' <<<"$grants" || die "cannot write to $container"
  # shellcheck disable=SC2016  # expanded by the container's shell
  errors=$(docker exec -i -e PGOPTIONS="$pg_options" "$container" sh -c '
    pg_restore --no-owner --use-list=/tmp/labmango-grants --file=/tmp/labmango-grants.sql \
      && psql -X -q -U "$1" -d "$2" --file=/tmp/labmango-grants.sql 2>&1 >/dev/null
    rc=$?; rm -f /tmp/labmango-grants /tmp/labmango-grants.sql; exit "$rc"' sh "$role" "$database" <"$file" 2>&1) || failed=yes
  missing_roles=$(sed -n 's/^.*ERROR:  role "\(.*\)" does not exist$/\1/p' <<<"$errors" | sort -u | paste -s -d ,)
  # psql answers 0 when single grants fail; anything else means that not even that many were tried.
  [ -z "$failed" ] || info "WARNING: the grants could not be restored, so extra roles have no access: ${errors:-no message}"
  other=$(grep -E 'ERROR|error:|FATAL|WARNING' <<<"$errors" | grep -vE 'role ".*" does not exist$' | sort -u) || return 0
  info "WARNING: some grants could not be restored: $other"
}

# The backup is loaded into a second database and a second folder while the app keeps running. Only then the app
# stops and both are swapped in by renaming. Until the app is ready again the old data stays under
# <database>_old_<time> and media.old-<time>.
rename_databases() {   # container, from, to, from, to: both or none
  admin_sql "$1" "SELECT count(pg_terminate_backend(pid, 5000)) FROM pg_stat_activity
    WHERE datname IN ('$2', '$4') AND pid <> pg_backend_pid()" >/dev/null || return 1
  admin_sql "$1" "BEGIN; ALTER DATABASE \"$2\" RENAME TO \"$3\"; ALTER DATABASE \"$4\" RENAME TO \"$5\"; COMMIT"
}

# Starts the stopped containers as they were: no build, no new code or configuration. The backup container apart, because
# compose starts nothing at all when one image is missing, and the app must start without it.
start_app() {
  local services
  # Not a bare "return": in the EXIT trap, where an undone restore calls this, it gives the status from before the trap.
  if ! has_service backup; then compose "$1" up -d --no-build --no-recreate; return $?; fi
  mapfile -t services < <(enabled_services | grep -vx backup)
  compose "$1" up -d --no-build --no-recreate "${services[@]}" || return 1
  compose "$1" up -d --no-build --no-recreate --no-deps backup \
    || info "WARNING: the backup container of $1 does not start, so there are no backups to the bucket. Deploy $1 again"
}

# Delete a copy of the uploads. An interrupted "docker run" may still write to it for a moment.
remove_uploads_copy() {
  # shellcheck disable=SC2016  # expanded by the container's shell
  state_sh "$1" 'for i in 1 2 3 4 5; do rm -rf -- "/state/$1" && exit 0; sleep 1; done; exit 1' "$2" </dev/null
}

old_data() {
  printf 'old data kept: %s%s' "${restore_db:+database ${restore_db}_old_$restore_stamp }" \
    "${restore_uploads:+folder $(state_dir "$restore_name")/media.old-$restore_stamp}"
}

# The database and the uploads belong together again: delete the marker. The renames go to disk first, or a power cut
# could undo them after the marker is gone.
restore_is_consistent() {
  local marker; marker=$(unfinished_restore "$1")
  sync "$(state_dir "$1")" && rm -f -- "$marker" && sync "$(state_dir "$1")" || info "WARNING: cannot delete $marker"
}

# Interrupted after the switch: the restored data is complete and stays.
finish_restored() {
  restore_is_consistent "$restore_name"
  info "$restore_id is live. Starting $restore_name"
  start_app "$restore_name" || info "ERROR: $restore_name is stopped; start it with: scripts/deploy/backend.sh deploy $restore_name"
  info "$restore_id is restored, but nobody checked that $restore_name became ready; $(old_data)"
}

undo_restore() {
  local name=$restore_name stamp=$restore_stamp state container databases='' attempt new="${restore_db}_new_$restore_stamp"
  state=$(state_dir "$name"); container=$(postgres_container "$name")
  info "Restore stopped: putting $name back as it was (details: $log_file)"
  if [ "$restore_stage" = stopped ]; then
    compose "$name" stop "${app_services[@]}"   # an interrupted stop may still be going on
    if [ -n "$restore_db" ]; then
      # Ask the database what happened: the switch may have failed or been interrupted.
      for ((attempt = 0; attempt < 10; attempt++)); do
        databases=$(admin_sql "$container" "SELECT datname FROM pg_database") && break
        databases=; sleep 3
      done
      if [ -z "$databases" ]; then
        info "ERROR: $container does not answer, so it is unknown which data is live. $name stays stopped; see README.md \"An interrupted restore\""
        return
      fi
      if grep -qxF "${restore_db}_old_$stamp" <<<"$databases" \
        && ! rename_databases "$container" "$restore_db" "$new" "${restore_db}_old_$stamp" "$restore_db"; then
        info "ERROR: the old database is still named ${restore_db}_old_$stamp. $name stays stopped; see README.md \"An interrupted restore\""
        return
      fi
    fi
    if [ -d "$state/media.old-$stamp" ]; then
      [ ! -d "$state/media" ] || mv -T "$state/media" "$state/media.new-$stamp"
      if ! mv -T "$state/media.old-$stamp" "$state/media"; then
        info "ERROR: the old uploads are still in $state/media.old-$stamp. $name stays stopped; see README.md \"An interrupted restore\""
        return
      fi
    fi
  fi
  restore_is_consistent "$name"
  if [ -n "$restore_db" ]; then
    admin_sql "$container" "DROP DATABASE IF EXISTS \"$new\" WITH (FORCE)" \
      || info "WARNING: could not drop the unfinished database $new"
  fi
  [ -z "$restore_uploads" ] || remove_uploads_copy "$name" "media.new-$stamp" \
    || info "WARNING: could not delete $state/media.new-$stamp"
  if [ "$restore_stage" = stopped ]; then
    start_app "$name" || info "ERROR: $name is stopped; start it with: scripts/deploy/backend.sh deploy $name"
  fi
  info "$name has its old data"
}

cmd_restore() {
  local name=$1 id=$2 confirmed=$3 safety=$4 state dir container new='' answer owner tables expected services uploads_kb=0 marker
  require_state "$name"; require_backup "$name" "$id"
  lock_workspace "$name"
  refuse_unfinished_restore "$name"
  load_config "$name"
  state=$(state_dir "$name"); dir=$(backups_dir "$name")/$id; container=$(postgres_container "$name")
  verify_backup_files "$dir" "$name"
  if [ "$(manifest_value "$dir" database)" = included ]; then
    [ "$database_mode" = bundled ] \
      || die "$id contains a database but $name uses an external one; load database.dump there with pg_restore"
    restore_db=$db_name
  elif [ "$database_mode" = bundled ]; then
    info "WARNING: $id has no database: only the uploads are restored"
  fi
  if [ "$(manifest_value "$dir" uploads)" = included ]; then
    ! uses_minio || die "$id contains uploads but $name keeps them in MinIO; copy uploads.tar there"
    # Its two copies are swapped by renaming, and a mount point cannot be renamed.
    ! mountpoint -q "$state/media" \
      || die "$state/media is a mount point of its own, so its content cannot be swapped: see README.md \"Restore\""
    restore_uploads=yes
    uploads_kb=$(($(stat -c %s "$dir/uploads.tar") / 1024))
  fi

  info "This replaces the live data of $name with $id. Everything entered since then is lost."
  if [ -z "$confirmed" ]; then
    printf 'Type the workspace name to continue: ' >&2
    read -r answer || answer=
    confirmed=$answer
  fi
  [ "$confirmed" = "$name" ] || die "not confirmed; nothing was changed"
  log_file=$state/restore.log
  (umask 077; : >"$log_file") || die "cannot write $log_file"

  if [ "$database_mode" = bundled ]; then
    # Redis too: its queue is cleared below, before a worker can run old tasks on the restored data.
    compose "$name" up -d --no-build --no-recreate --wait postgres redis \
      || die "the database or Redis does not start; nothing was changed"
  fi
  if [ "$safety" = yes ]; then
    protected_backup=$id
    create_backup "$name" before-restore
  fi
  if [ -n "$restore_db" ]; then
    check_load_space "to restore $id" "$container" "$(manifest_value "$dir" database_bytes)" "$uploads_kb" "$name"
  else
    require_space "to restore $id" "$uploads_kb" "$(free_kb "$state")"
  fi

  restore_name=$name; restore_id=$id; restore_stamp=$(date -u +%Y%m%dT%H%M%SZ); restore_stage=prepare
  if [ -n "$restore_db" ]; then
    new=${restore_db}_new_$restore_stamp
    info "Loading the database into $new"
    owner=$(database_owner "$container" "$restore_db")
    [ -n "$owner" ] || die "database $restore_db does not exist; deploy $name first"
    admin_sql "$container" "CREATE DATABASE \"$new\" TEMPLATE template0 OWNER $(quote_name "$owner")" || die "cannot create $new"
    load_dump "$container" "$owner" "$new" "$dir/database.dump"
    [ -z "$missing_roles" ] || info "WARNING: these roles do not exist here, so their grants were not restored: $missing_roles." \
      "Create them and grant again: see README.md \"Roles and grants\""
    tables=$(owner_sql "$container" "$owner" "$new" "$count_tables_sql") || die "cannot check $new"
    expected=$(dump_tables "$container" "$dir/database.dump") || die "cannot read the dump"
    [ "$tables" = "$expected" ] || die "$new has $tables tables, the backup has $expected"
    owner_sql "$container" "$owner" "$new" "SET client_min_messages = error; ANALYZE" || die "cannot analyze $new"
  fi
  if [ -n "$restore_uploads" ]; then
    info "Unpacking the uploads"
    # shellcheck disable=SC2016  # expanded by the container's shell
    state_sh "$name" 'set -e; new=/state/media.new-$1; mkdir "$new"
      tar --extract --file="/state/backups/$2/uploads.tar" --directory="$new" --strip-components=1
      for d in "$new/resources" "$new/visual_models"; do
        [ ! -L "$d" ] || { echo "$d is a symbolic link" >&2; exit 1; }
        mkdir -p "$d"
      done
      chown -R django:django "$new"; chmod 755 "$new"' "$restore_stamp" "$id" </dev/null || die "cannot unpack the uploads"
  fi

  info "Stopping $name and switching to the restored data"
  # nginx too: it holds the old upload folders open.
  services=("${app_services[@]}"); ! has_service nginx || services+=(nginx)
  ! has_service agent-command-signer || services+=(agent-command-signer)
  # The backup container would go on with the old uploads folder. It can exist without its profile, and the other way round.
  ! has_service backup || ! container_exists "$(backup_container "$name")" || services+=(backup)
  app_services=("${services[@]}")
  marker=$(unfinished_restore "$name")
  printf 'backup=%s\ntime=%s\n' "$id" "$restore_stamp" >"$marker" && sync "$marker" "$state" || die "cannot write $marker"
  restore_stage=stopped; insulated=yes
  trap '' PIPE   # a closed output is no reason to stop half-way; the messages are in the log file
  remove_unused_backup_service "$name"
  compose "$name" stop "${app_services[@]}" || die "cannot stop $name"
  if [ -n "$restore_db" ]; then
    rename_databases "$container" "$restore_db" "${restore_db}_old_$restore_stamp" "$new" "$restore_db" \
      || die "cannot switch the database"
  fi
  if [ -n "$restore_uploads" ]; then
    if [ -d "$state/media" ]; then
      mv -T "$state/media" "$state/media.old-$restore_stamp" || die "cannot set the old uploads aside"
    fi
    mv -T "$state/media.new-$restore_stamp" "$state/media" || die "cannot switch the uploads"
  fi
  if [ -n "$restore_db" ]; then
    # Cached values and queued tasks describe the replaced data; ids may since mean something else.
    docker exec "labmango-$name-redis" redis-cli FLUSHALL >/dev/null || die "cannot clear Redis"
  fi
  restore_stage=live
  restore_is_consistent "$name"
  start_app "$name" || die "$name does not start; see $log_file"
  info "Waiting for $name to become ready"
  wait_ready "$name" || die "$name is not ready; see: scripts/deploy/backend.sh logs $name django"
  if [ "$safety" = yes ]; then
    if [ -n "$restore_db" ]; then
      admin_sql "$container" "DROP DATABASE \"${restore_db}_old_$restore_stamp\" WITH (FORCE)" || die "cannot drop the old database"
    fi
    if [ -n "$restore_uploads" ] && [ -d "$state/media.old-$restore_stamp" ]; then
      remove_uploads_copy "$name" "media.old-$restore_stamp" || die "cannot delete the old uploads"
    fi
    restore_stage=
    info "Restored $id. To undo it: scripts/deploy/backend.sh restore $name $backup_id"
  else
    restore_stage=
    info "Restored $id; $(old_data)"
  fi
  [ -z "$restore_db" ] \
    || info "Accounts, roles and access tokens that were removed after the backup work again: see README.md \"After a restore\""
}

# --- Restore test -------------------------------------------------------------------------------------------
count_tables_sql="SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE c.relkind IN ('r', 'p') AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg_toast%'"
dump_tables() {
  local toc; toc=$(docker exec -i "$1" pg_restore --list <"$2") || return 1
  awk '$1 ~ /^[0-9]+;$/ && $4 == "TABLE" && $5 != "DATA" && $5 != "ATTACH" { n++ } END { print n + 0 }' <<<"$toc"
}

# Removes a container only when it carries the label that cmd_restore_test sets.
test_label=labmango.restore-test
remove_test_container() {
  local label
  label=$(docker inspect -f "{{index .Config.Labels \"$test_label\"}}" "$1" 2>/dev/null) || return 0   # not there
  [ "$label" = "$1" ] || { info "ERROR: container $1 was not made by restore-test; it was not removed"; return 1; }
  docker rm --force --volumes "$1" >/dev/null
}

cmd_restore_test() {
  local name=$1 id=${2:-} dir image started=$SECONDS files tables expected migrations users attempt created age container owner
  require_state "$name"
  lock_workspace "$name"
  load_config "$name"
  if [ -z "$id" ]; then
    # With an external database the newest backup, even though an old one may still contain a bundled database.
    [ "$database_mode" = external ] || id=$(newest_database_backup "$name")
    [ -n "$id" ] || read -r id <<<"$(list_backups "$name")" || true
    [ -n "$id" ] || die "no backup of $name on this server"
  fi
  require_backup "$name" "$id"
  dir=$(backups_dir "$name")/$id
  verify_backup_files "$dir" "$name"
  created=$(manifest_value "$dir" created)
  created=$(date -u -d "${created:0:8} ${created:9:2}:${created:11:2}:${created:13:2}" +%s) || die "cannot read the time of $id"
  age=$((($(date -u +%s) - created) / 3600))
  info "Checksums of $id match (made $age hours ago)"
  [ "$age" -le 48 ] || info "WARNING: this backup is older than 2 days"
  if [ -f "$dir/uploads.tar" ]; then
    files=$(count_files "$dir/uploads.tar") || die "uploads.tar is not readable"
    [ "$files" = "$(manifest_value "$dir" uploads_files)" ] || die "uploads.tar has $files files, the manifest says otherwise"
    info "Uploads: $files files"
  fi
  if [ ! -f "$dir/database.dump" ]; then
    info "WARNING: $id has no database. Only the uploads were tested"
    return 0
  fi
  image=$(manifest_value "$dir" postgres_image)
  [ -n "$image" ] || die "$dir/manifest does not name the PostgreSQL image"
  container=labmango-$name-restore-test
  remove_test_container "$container" || die "remove it yourself"   # left by a killed run
  test_container=$container
  # No network and no port: nothing can reach it, so it needs no password.
  docker run --detach --name "$container" --label "$test_label=$container" --network none --memory 2g \
    --env POSTGRES_HOST_AUTH_METHOD=trust "$image" >/dev/null || die "cannot start the throwaway database"
  for ((attempt = 0; attempt < 60; attempt++)); do
    ! docker exec "$container" pg_isready -q -h 127.0.0.1 -U postgres || break
    sleep 1
  done
  check_load_space "to test $id" "$container" "$(manifest_value "$dir" database_bytes)" 0 "$name"
  # Like the live one: the app's role owns the database and is no superuser.
  owner=$(manifest_value "$dir" database_owner)
  if [ -z "$owner" ] || [ "$owner" = postgres ]; then owner=app; fi
  admin_sql "$container" "CREATE ROLE $(quote_name "$owner") LOGIN NOSUPERUSER" \
    && admin_sql "$container" "CREATE DATABASE restore_test TEMPLATE template0 OWNER $(quote_name "$owner")" \
    || die "the throwaway database is not ready"
  load_dump "$container" "$owner" restore_test "$dir/database.dump"
  [ -z "$missing_roles" ] || info "This backup has grants for these extra roles: $missing_roles. A server that restores it needs them:" \
    "see README.md \"Roles and grants\""
  tables=$(owner_sql "$container" "$owner" restore_test "$count_tables_sql") || die "cannot check the restored database"
  expected=$(dump_tables "$container" "$dir/database.dump") || die "cannot read the dump"
  [ "$tables" = "$expected" ] || die "the restored database has $tables tables, the backup has $expected"
  migrations=$(owner_sql "$container" "$owner" restore_test "SELECT count(*) FROM public.django_migrations") || die "cannot read django_migrations"
  [ "$migrations" -gt 0 ] || die "the restored database has no applied migrations"
  users=$(owner_sql "$container" "$owner" restore_test "SELECT count(*) FROM public.users_user") || die "cannot read the users table"
  info "Database: $tables tables, $migrations migrations, $users users"
  [ "$database_mode" = bundled ] \
    || info "WARNING: $name now uses an external database, which this backup does NOT cover"
  info "Restore test of $id passed in $((SECONDS - started)) s"
}
