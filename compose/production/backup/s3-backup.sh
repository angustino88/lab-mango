#!/usr/bin/env bash
# Scheduled backups of one workspace to a bucket of MinIO or another S3 storage: the "backup" service of
# docker-compose.prod.yml. How to use it: scripts/deploy/README.md "Backups in a bucket".
#
#   schedule          at the times of BACKUP_SCHEDULE, for ever
#   now               one backup at once. Exit code 3: the backup is complete, but old ones could not be deleted
#   list              "<id> <bytes>" of the complete backups in the bucket, newest first
#   cat <id> <file>   one file of a backup
#   check             only check the settings; backend.sh runs this on the server before a deploy
#   (run, save and prune are the steps of "now", each with its own time limit)
#
# In the bucket: <workspace>/<id>/{manifest,database.dump,uploads.tar,SHA256SUMS}, the format of
# scripts/deploy/backup.sh. SHA256SUMS comes last, so a folder without it is not complete.
set -euo pipefail

script=$(readlink -f "${BASH_SOURCE[0]}")
workspace_dir=${BACKUP_WORKSPACE_DIR:-/workspace}   # holds media/ and .lock of the workspace, read-only
staging=${BACKUP_STAGING_DIR:-/staging}
# The container is unhealthy while one of these exists: the last backup failed; the bucket did not answer at the start.
failed=$staging/failed
unreadable=$staging/unreadable
uploading=$staging/uploading   # the id of a backup whose upload has begun and is not complete
complete=$staging/complete     # this run has put a new backup into the bucket
keep_newest=3                  # never deleted, however old
retry_first=900; retry_most=14400
start_delay=300
# Only tests shorten these two.
read_seconds=${BACKUP_READ_SECONDS:-3600}   # with the lock of the workspace, for which a deploy waits
mountinfo=${BACKUP_MOUNTINFO:-/proc/self/mountinfo}

info() { printf '%s %s\n' "$(date '+%F %T')" "$*" >&2; }
die() { info "ERROR: $*"; exit 1; }

# For manifest_value, verify_backup_files, count_files and require_space. Its traps belong to backend.sh.
# shellcheck source=scripts/deploy/backup.sh
. "${script%/*}/../../../scripts/deploy/backup.sh"
trap - EXIT INT TERM HUP PIPE

# --- Settings -----------------------------------------------------------------------------------------------
read_settings() {
  local key
  for key in BACKUP_S3_ENDPOINT BACKUP_S3_BUCKET BACKUP_S3_ACCESS_KEY BACKUP_S3_SECRET_KEY; do
    [ -n "${!key:-}" ] || die "$key is not set in .backend"
  done
  # No user:password@ either: rclone writes the address into its messages.
  [[ "$BACKUP_S3_ENDPOINT" =~ ^https?://[A-Za-z0-9._:-]+/?$|^https?://\[[0-9a-fA-F:]+\](:[0-9]+)?/?$ ]] \
    || die "BACKUP_S3_ENDPOINT must be the address of the S3 API, like https://minio.example.com:9000"
  [[ "$BACKUP_S3_BUCKET" =~ ^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$ ]] || die "BACKUP_S3_BUCKET is not a bucket name"
  [[ "${BACKUP_S3_KEEP_DAYS:=14}" =~ ^(0|[1-9][0-9]{0,3})$ ]] \
    || die "BACKUP_S3_KEEP_DAYS must be a whole number of days from 1 to 9999, or 0 to delete nothing"
  [[ "${BACKUP_S3_MAX_HOURS:=6}" =~ ^[1-9][0-9]{0,2}$ ]] || die "BACKUP_S3_MAX_HOURS must be a whole number of hours from 1 to 999"
  max_seconds=${BACKUP_MAX_SECONDS:-$((BACKUP_S3_MAX_HOURS * 3600))}   # only tests set the first one
  # The server may have no time zone files; the image has them.
  if [[ ! "${TZ:=UTC}" =~ ^[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*$ ]] \
    || { [ -d /usr/share/zoneinfo ] && [ ! -f "/usr/share/zoneinfo/$TZ" ]; }; then
    die "BACKUP_TIMEZONE is not known: $TZ. An example is Europe/Berlin"
  fi
  export TZ
  schedule_text=${BACKUP_SCHEDULE:-30 3 * * *}
  read_schedule
  [[ "${BACKEND_NAME:-}" =~ ^[a-z0-9][a-z0-9_-]{0,39}$ ]] || die "BACKEND_NAME is missing"
  [[ "${BACKUP_DATABASE:-}" =~ ^(included|external)$ && "${BACKUP_UPLOADS:-}" =~ ^(included|minio)$ ]] \
    || die "BACKUP_DATABASE and BACKUP_UPLOADS are not set: start this container with scripts/deploy/backend.sh deploy"
  [ "$BACKUP_DATABASE$BACKUP_UPLOADS" != externalminio ] \
    || die "nothing to back up here: $BACKEND_NAME uses an external database and MinIO; back those up where they run"
}

# rclone gets everything through the environment, so that the keys are in no file and no command line.
use_bucket() {
  export RCLONE_CONFIG=/dev/null RCLONE_CONFIG_STORE_TYPE=s3 RCLONE_CONFIG_STORE_PROVIDER=Minio
  export RCLONE_CONFIG_STORE_ENDPOINT=$BACKUP_S3_ENDPOINT RCLONE_CONFIG_STORE_REGION=${BACKUP_S3_REGION:-us-east-1}
  export RCLONE_CONFIG_STORE_ACCESS_KEY_ID=$BACKUP_S3_ACCESS_KEY
  export RCLONE_CONFIG_STORE_SECRET_ACCESS_KEY=$BACKUP_S3_SECRET_KEY
  export RCLONE_CONFIG_STORE_NO_CHECK_BUCKET=true   # the key needs no right to create buckets
  # With a slash at the end rclone does not look outside this folder, for which the key may have no rights.
  store=store:$BACKUP_S3_BUCKET/$BACKEND_NAME/
}

url_decode() {
  local text=$1
  [[ ! "$text" =~ %([^0-9A-Fa-f]|.[^0-9A-Fa-f]|.?$) ]] || return 1
  text=${text//\\/\\\\}
  printf '%b' "${text//%/\\x}"
}

# libpq's variables from DATABASE_URL, as Django reads it.
use_database() {
  local rest=${DATABASE_URL:-} login address
  [[ "$rest" =~ ^[a-z0-9+]+://[^/?#]*@[^/?#]+/[^/?#]+ ]] || die "DATABASE_URL in .postgres is missing or not complete"
  rest=${rest#*://}; rest=${rest%%[?#]*}
  address=${rest%%/*}; login=${address%@*}; address=${address##*@}
  PGDATABASE=$(url_decode "${rest#*/}") || die "DATABASE_URL has a wrong % code"
  PGUSER=$(url_decode "${login%%:*}") || die "DATABASE_URL has a wrong % code"
  PGPASSWORD=
  [[ "$login" != *:* ]] || PGPASSWORD=$(url_decode "${login#*:}") || die "DATABASE_URL has a wrong % code"
  PGPORT=5432
  [[ ! "$address" =~ :([0-9]+)$ ]] || { PGPORT=${BASH_REMATCH[1]}; address=${address%:*}; }
  PGHOST=${address#[}; PGHOST=${PGHOST%]}
  PGCONNECT_TIMEOUT=10
  # As in backend.sh: no time limit for a long dump, and a search_path that beats one stored in the database.
  PGOPTIONS='-cstatement_timeout=0 -csearch_path=pg_catalog,pg_temp'
  export PGDATABASE PGUSER PGPASSWORD PGPORT PGHOST PGCONNECT_TIMEOUT PGOPTIONS
}

# --- The bucket ---------------------------------------------------------------------------------------------
# "<id> <complete|incomplete> <bytes> <database|->" for each backup of this workspace, newest first. Anything else in the
# bucket is not ours and is never listed or deleted. A bucket that cannot be read is an error, not an empty list, and
# soon: with all its usual tries rclone needs minutes for it.
remote_backups() {
  local found bytes path id file
  local -A size=() sums=() database=()
  found=$(rclone lsf "$store" --recursive --files-only --fast-list --format sp --separator ';' \
    --contimeout 10s --timeout 1m --low-level-retries 2 --retries 1) || return 1
  while IFS=';' read -r bytes path; do
    [[ "$path" =~ ^("$BACKEND_NAME"-[0-9]{8}T[0-9]{6}Z-regular)/(manifest|database\.dump|uploads\.tar|SHA256SUMS)$ ]] || continue
    id=${BASH_REMATCH[1]}; file=${BASH_REMATCH[2]}
    # Bash would run code that it finds in a number.
    [[ "$bytes" =~ ^[0-9]{1,18}$ ]] || { info "ERROR: the bucket names no size for $path"; return 1; }
    size[$id]=$((${size[$id]:-0} + 10#$bytes))
    case "$file" in SHA256SUMS) sums[$id]=yes ;; database.dump) database[$id]=yes ;; esac
  done <<<"$found"
  for id in "${!size[@]}"; do
    printf '%s %s %s %s\n' "$id" "$([ -n "${sums[$id]:-}" ] && echo complete || echo incomplete)" "${size[$id]}" \
      "$([ -n "${database[$id]:-}" ] && echo database || echo -)"
  done | sort -r
}

backup_time() { local time=${1%-regular}; printf '%s' "${time##*-}"; }

# Delete what is older than BACKUP_S3_KEEP_DAYS, unfinished uploads too, but never the newest complete backups, nor the
# newest one with a database: newer ones may hold uploads only. Without SHA256SUMS, which goes first, a half-deleted
# backup is not taken for a good one.
prune() {
  local state oldest id status content kept=0 database_kept=''
  [ "$BACKUP_S3_KEEP_DAYS" != 0 ] || return 0
  oldest=$(date -u -d "@$(($(date +%s) - BACKUP_S3_KEEP_DAYS * 86400))" +%Y%m%dT%H%M%SZ) || return 1
  state=$(remote_backups) || return 1
  while read -r id status _ content; do
    [ -n "$id" ] || continue
    if [ "$status" = complete ]; then
      kept=$((kept + 1))
      if [ "$content" = database ] && [ -z "$database_kept" ]; then database_kept=yes; continue; fi
      [ "$kept" -gt "$keep_newest" ] || continue
    fi
    [[ "$(backup_time "$id")" < "$oldest" ]] || continue
    [ "$status" != complete ] || rclone deletefile "$store$id/SHA256SUMS" || return 1
    # By name: a file that is not ours stays.
    rclone delete "$store$id/" --include '/{manifest,database.dump,uploads.tar}' || return 1
    info "Deleted old backup $id ($status)"
  done <<<"$state"
}

# Delete what an upload without an end has left in the bucket; else every new try would leave one more. This cannot work
# when the bucket does not answer or the key may not delete, so nothing depends on it, and the next run tries again.
discard_upload() {
  local id found quick=(--contimeout 5s --timeout 5s --low-level-retries 1 --retries 1)
  [ -e "$uploading" ] || return 0
  id=$(cat "$uploading") || id=
  if [[ ! "$id" =~ ^"$BACKEND_NAME"-[0-9]{8}T[0-9]{6}Z-regular$ ]]; then rm -f -- "$uploading"; return 0; fi
  # Look first: with SHA256SUMS the upload was complete, and only the end of the run was not noted.
  if found=$(timeout --kill-after=2s 10s rclone lsf "$store$id/" --files-only "${quick[@]}" 2>/dev/null); then
    if grep -qx SHA256SUMS <<<"$found"; then
      info "Backup $id is complete after all and stays"
      rm -f -- "$uploading"
      return 0
    fi
    if timeout --kill-after=2s 10s rclone delete "$store$id/" --include '/{manifest,database.dump,uploads.tar}' \
      "${quick[@]}" 2>/dev/null; then
      info "Deleted the unfinished $id from the bucket"
      rm -f -- "$uploading"
      return 0
    fi
  fi
  info "WARNING: the unfinished $id may still be in the bucket. The next run tries to delete it, and it is deleted when it" \
    "is older than BACKUP_S3_KEEP_DAYS"
}

# --- One backup ---------------------------------------------------------------------------------------------
sql() { psql -X -q -A -t -v ON_ERROR_STOP=1 -c "$1" </dev/null; }

# A new server has an empty database, or no uploads. Its backup must not become the newest one: after some days the
# good ones would be deleted. Answers 0 when there is something to back up.
has_data() {
  local answer
  if [ "$BACKUP_DATABASE" = included ]; then
    answer=$(sql "SELECT to_regclass('public.django_migrations') IS NOT NULL AND to_regclass('public.users_user') IS NOT NULL") \
      || die "cannot read the database"
    [ "$answer" = t ] || return 1
    answer=$(sql "SELECT EXISTS (SELECT FROM public.django_migrations) AND EXISTS (SELECT FROM public.users_user)") \
      || die "cannot read the database"
    [ "$answer" = t ]
  else
    answer=$(find "$workspace_dir/media" -type f -print -quit) || die "cannot read the uploads"
    [ -n "$answer" ]
  fi
}

# The copy in the staging volume, in the format of create_backup in scripts/deploy/backup.sh.
dump_database() {
  local file=$1 toc server own
  server=$(sql "SHOW server_version_num") || die "cannot read the version of the database"
  own=$(pg_dump --version) || die "pg_dump does not run"
  [[ "$own" =~ \)\ ([0-9]+) ]] && [ "$((server / 10000))" = "${BASH_REMATCH[1]}" ] \
    || die "the database has PostgreSQL $((server / 10000)), this image has $own. Set BACKUP_BASE_IMAGE in .backend to the same major version"
  pg_dump --no-password --format=custom --lock-wait-timeout=10min --file="$file" || die "pg_dump failed; no backup was made"
  # Read it completely: --list alone reads only the table of contents and misses a cut-off file.
  if ! toc=$(pg_restore --list "$file") || ! grep -q 'TABLE DATA .* django_migrations ' <<<"$toc" \
    || ! pg_restore --file=/dev/null "$file"; then
    die "the database dump is not usable; no backup was made"
  fi
}

archive_media() {
  local file=$1 attempt rc
  for attempt in 1 2 3; do
    rc=0
    tar --create --file="$file" --numeric-owner --directory="$workspace_dir" media || rc=$?
    [ "$rc" -ne 0 ] || return 0
    [ "$rc" -eq 1 ] || break   # 1: a file came or went meanwhile
    info "Uploads changed while they were archived (attempt $attempt of 3)"
    sleep 2
  done
  die "cannot archive the uploads; no backup was made"
}

lock_fd=
lock_workspace_files() {
  exec {lock_fd}<"$workspace_dir/.lock" || die "cannot read $workspace_dir/.lock"
  flock --nonblock "$lock_fd" && return 0
  info "Waiting for a deploy, backup or restore of $BACKEND_NAME"
  flock --wait "${LABMANGO_LOCK_WAIT:-3600}" "$lock_fd" || die "another command for $BACKEND_NAME is still running; no backup was made"
}

# After a restore the folder that was mounted is media.old-<time>, or deleted. backend.sh stops this container before, so
# this only catches one that somebody started by hand.
media_is_live() {
  local source
  source=$(awk -v mount="$workspace_dir/media" '$5 == mount { print $4 }' "$mountinfo") || return 1
  [[ ! "$source" =~ (/media\.(old|new)-[^/]*|//deleted)$ ]]
}

# Run one step of this script with a time limit. At the limit, or when this process gets TERM, everything that the step
# has started is told to stop, and is killed when it does not.
limited() {   # seconds, seconds until the kill, arguments
  local rc=0 pid
  timeout --kill-after="$2" "$1" "$script" "${@:3}" &
  pid=$!
  trap 'kill -TERM "$pid" 2>/dev/null || true' TERM INT
  # A signal ends "wait", but not the step.
  until wait "$pid"; rc=$?; ! kill -0 "$pid" 2>/dev/null; do :; done
  trap - TERM INT
  # "timeout" looks only at the step itself. A pg_dump whose database hangs outlives it, and would keep the lock.
  if [ "$rc" -ne 0 ] && kill -0 -- "-$pid" 2>/dev/null; then
    sleep 3
    kill -KILL -- "-$pid" 2>/dev/null || true
  fi
  return "$rc"
}

# Step 2 of a backup: read the data into <dir>. "run" holds the lock of the workspace meanwhile. Without data there is no
# manifest afterwards.
save() {   # dir, yes when the bucket has complete backups
  local dir=$1 db_bytes=0 uploads_kb=0 owner='' image=''
  [ -d "$workspace_dir/media" ] || die "$workspace_dir/media not found"
  media_is_live || die "a restore has replaced the uploads folder since this container started. No backup was made." \
    "Deploy $BACKEND_NAME again"
  if ! has_data; then
    [ "$2" != yes ] || die "this server has no data of $BACKEND_NAME yet, but the bucket has backups of it. Restore first:" \
      "see scripts/deploy/README.md \"Restore on a new server\". No backup was made"
    info "$BACKEND_NAME has no data yet: nothing to back up until the next time"
    return 0
  fi

  if [ "$BACKUP_DATABASE" = included ]; then
    db_bytes=$(sql "SELECT pg_database_size(current_database())") || die "cannot read the size of the database"
    owner=$(sql "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = current_database()") \
      || die "cannot read the owner of the database"
    image=${BACKUP_POSTGRES_IMAGE:?}
  fi
  if [ "$BACKUP_UPLOADS" = included ]; then
    uploads_kb=$(du -sk "$workspace_dir/media") || die "cannot read all uploads; no backup was made"
    uploads_kb=${uploads_kb%%[[:space:]]*}
  fi
  require_space "for a backup of $BACKEND_NAME" $((db_bytes / 1024 + uploads_kb)) "$(free_kb "$staging")"

  info "Backing up $BACKEND_NAME-${dir##*.}-regular"
  # The database first: a file uploaded after the dump is only extra, never missing.
  if [ "$BACKUP_DATABASE" = included ]; then
    dump_database "$dir/database.dump"
  else
    info "WARNING: the database of $BACKEND_NAME is external and is NOT in this backup; back it up where it runs"
  fi
  if [ "$BACKUP_UPLOADS" = included ]; then
    archive_media "$dir/uploads.tar"
  else
    info "WARNING: the uploads of $BACKEND_NAME are in MinIO and are NOT in this backup; back them up there"
  fi
  printf '%s\n' format=1 "workspace=$BACKEND_NAME" kind=regular "created=${dir##*.}" "release=${BACKUP_RELEASE:-unknown}" \
    deploying= "database=$BACKUP_DATABASE" "database_bytes=$db_bytes" "database_owner=$owner" "postgres_image=$image" \
    "uploads=$BACKUP_UPLOADS" >"$dir/manifest"
}

# Step 1: one backup, as a process of its own, so that "now" can end all of it.
run() {
  local state id stamp dir rc=0 files=0 has_backups=no contents=(manifest)
  # First, so that a bucket that is down does not cost a dump with every try.
  state=$(remote_backups) || die "cannot read the bucket: check BACKUP_S3_* in .backend, and whether the storage runs"
  [[ "$state" != *" complete "* ]] || has_backups=yes
  lock_workspace_files
  stamp=$(date -u +%Y%m%dT%H%M%SZ)
  while [[ "$state" == *"-$stamp-regular "* ]]; do sleep 1; stamp=$(date -u +%Y%m%dT%H%M%SZ); done
  id=$BACKEND_NAME-$stamp-regular
  dir=$staging/run.$stamp
  mkdir "$dir"
  limited "$read_seconds" 10 save "$dir" "$has_backups" || rc=$?
  case "$rc" in
    0) ;;
    124) die "reading the data took longer than $((read_seconds / 60)) minutes and was stopped; no backup was made" ;;
    137) die "reading the data was killed: it took longer than $((read_seconds / 60)) minutes, or memory ran out; no backup was made" ;;
    *) die "the data could not be saved" ;;
  esac
  exec {lock_fd}<&-   # a slow bucket must not hold up a deploy
  [ -e "$dir/manifest" ] || return 0

  [ "$BACKUP_DATABASE" != included ] || contents+=(database.dump)
  if [ "$BACKUP_UPLOADS" = included ]; then
    contents+=(uploads.tar)
    files=$(count_files "$dir/uploads.tar") || die "the uploads archive is not readable"
  fi
  echo "uploads_files=$files" >>"$dir/manifest"
  (cd "$dir" && sha256sum "${contents[@]}" >SHA256SUMS) || die "cannot write checksums"
  verify_backup_files "$dir" "$BACKEND_NAME"

  info "Uploading $id ($(du -sh "$dir" | cut -f 1))"
  echo "$id" >"$uploading"
  rclone copy "$dir" "$store$id/" --exclude /SHA256SUMS --low-level-retries 5 --retries 2 \
    --stats 5m --stats-one-line --stats-log-level NOTICE || die "the upload failed"
  rclone copyto "$dir/SHA256SUMS" "$store$id/SHA256SUMS" || die "the upload failed"
  mv "$uploading" "$complete"
  info "Backup $id is complete after $SECONDS s (database: $BACKUP_DATABASE, uploads: $BACKUP_UPLOADS)"
}

now() {
  local rc=0
  exec 9>"$staging/lock" || die "cannot write $staging"
  flock --nonblock 9 || die "another backup to the bucket is running"
  # Left by a run that was killed; the run lock is ours.
  discard_upload
  rm -rf -- "$staging"/run.* "$complete"
  limited "$max_seconds" 30 run || rc=$?
  rm -rf -- "$staging"/run.*
  if [ "$rc" -ne 0 ]; then
    touch "$failed"
    case "$rc" in
      124) info "ERROR: the backup was stopped, because it took longer than $((max_seconds / 60)) minutes" ;;
      137) info "ERROR: the backup was killed: it took longer than $((max_seconds / 60)) minutes, or memory ran out" ;;
    esac
    info "ERROR: no new backup in the bucket"
    discard_upload
    exit 1
  fi
  if [ -e "$complete" ] && ! limited 1800 30 prune; then
    # Not a failed backup: trying again at once would only add more full copies.
    touch "$failed"
    info "ERROR: old backups could not be deleted. Check the rights of the key, or set BACKUP_S3_KEEP_DAYS=0"
    exit 3
  fi
  rm -f -- "$failed" "$unreadable" "$complete"
}

# --- Schedule (from infra/backup.sh of meas-viewer, same owner) ------------------------------------------------
# One field of a cron expression: expand <array> <text> <lowest> <highest>. Sets array[x]=1 for each x that is meant.
# shellcheck disable=SC2034  # a reference to the array of the caller
expand() {
  local -n chosen=$1
  local text=$2 low=$3 high=$4 part from to step i parts
  chosen=()
  [[ "$text" =~ ^[^,]+(,[^,]+)*$ ]] || return 1
  IFS=, read -ra parts <<<"$text"
  for part in "${parts[@]}"; do
    [[ "$part" =~ ^(\*|([0-9]{1,2})(-([0-9]{1,2}))?)(/([0-9]{1,2}))?$ ]] || return 1
    from=${BASH_REMATCH[2]:-$low}; to=${BASH_REMATCH[4]}; step=${BASH_REMATCH[6]:-1}
    # 5 is only 5, but 5/10 begins at 5 and goes on to the end
    [[ -n "$to" ]] || if [[ "$part" == */* || "$part" == '*' ]]; then to=$high; else to=$from; fi
    from=$((10#$from)); to=$((10#$to)); step=$((10#$step))
    ((from >= low && to <= high && from <= to && step >= 1)) || return 1
    for ((i = from; i <= to; i += step)); do chosen[i]=1; done
  done
}

read_schedule() {
  local fields
  read -ra fields <<<"$schedule_text"
  { [[ ${#fields[@]} = 5 ]] && expand minutes "${fields[0]}" 0 59 && expand hours "${fields[1]}" 0 23 \
    && expand days "${fields[2]}" 1 31 && expand months "${fields[3]}" 1 12 && expand weekdays "${fields[4]}" 0 7; } \
    || die "BACKUP_SCHEDULE is not a cron expression: $schedule_text. An example for every 2 hours is 0 */2 * * *"
  [[ -z "${weekdays[7]:-}" ]] || weekdays[0]=1   # both are Sunday
  # As in cron: with a day of the month and a day of the week, one of them is enough.
  either_day=
  if [[ "${fields[2]}" != \** && "${fields[4]}" != \** ]]; then either_day=1; fi
}

# Whether the schedule has a backup in this minute, in seconds since 1970
is_time() {
  local time minute hour day month weekday
  printf -v time '%(%M %H %d %m %w)T' "$1"
  read -r minute hour day month weekday <<<"$time"
  [[ -n "${minutes[10#$minute]:-}" && -n "${hours[10#$hour]:-}" && -n "${months[10#$month]:-}" ]] || return 1
  if [[ -n "$either_day" ]]; then
    [[ -n "${days[10#$day]:-}${weekdays[weekday]:-}" ]]
  else
    [[ -n "${days[10#$day]:-}" && -n "${weekdays[weekday]:-}" ]]
  fi
}

# The first time of the schedule after $1 and not after $2, in next_time. Both are full minutes.
find_time() {
  for ((next_time = $1 + 60; next_time <= $2; next_time += 60)); do
    if is_time "$next_time"; then return 0; fi
  done
  return 1
}

this_minute() { echo $(($(date +%s) / 60 * 60)); }

log_next() {
  local from; from=$(this_minute)
  if find_time "$from" $((from + 31 * 86400)); then
    info "Next backup: $(date -d "@$next_time" '+%F %H:%M') $TZ"
  else
    info "WARNING: the schedule has no backup in the next 31 days. Check BACKUP_SCHEDULE"
  fi
}

pause() { sleep "$1" & wait $!; }

schedule() {
  local state last done_until=0 minute delay=$start_delay retry=$retry_first rc run=
  # Ends a running dump or upload too. Without SHA256SUMS nobody takes the rest in the bucket for a backup.
  trap '[ -z "$run" ] || { kill -TERM -- "-$run"; wait "$run"; } 2>/dev/null || true; exit 0' TERM INT
  info "Schedule of $BACKEND_NAME: $schedule_text ($TZ), kept for $BACKUP_S3_KEEP_DAYS days (0 = always)"

  # The bucket knows the last backup, so one that was missed while the server was off is made up for.
  until state=$(remote_backups); do
    touch "$unreadable"
    info "ERROR: cannot read the bucket: check BACKUP_S3_* in .backend, and whether the storage runs. Next try in 15 minutes"
    pause "$retry_first"
  done
  rm -f -- "$unreadable"   # but not $failed: only a good backup ends that
  last=$(awk '$2 == "complete" { print $1; exit }' <<<"$state")
  if [ -n "$last" ]; then
    last=$(backup_time "$last")
    done_until=$(date -u -d "${last:0:4}-${last:4:2}-${last:6:2} ${last:9:2}:${last:11:2}:00" +%s)
  fi
  # The first backup, and one after a long time, do not wait for the schedule.
  if ((done_until < $(this_minute) - 31 * 86400)); then done_until=0; info "No backup of the last 31 days"; else log_next; fi

  while true; do
    minute=$(this_minute)   # once: a minute that begins between two looks at the clock would be lost
    if ((done_until == 0)) || find_time "$done_until" "$minute"; then
      # A deploy starts the app at the same time, and a dump would hold up its migrations.
      if ((delay > 0)); then info "A backup is due; it starts in $((delay / 60)) minutes"; pause "$delay"; delay=0; fi
      rc=0
      setsid "$script" now & run=$!   # a process group of its own, for the trap
      wait "$run" || rc=$?
      run=
      if ((rc != 0 && rc != 3)); then
        info "Next try in $((retry / 60)) minutes"
        pause "$retry"
        retry=$((retry * 2 < retry_most ? retry * 2 : retry_most))
        continue
      fi
      retry=$retry_first
      log_next
      minute=$(this_minute)   # what the schedule wanted during a long backup is left out
    fi
    delay=0
    done_until=$minute
    pause 20
  done
}

# ------------------------------------------------------------------------------------------------------------
umask 077
case "${1:-}" in
  check) read_settings ;;
  schedule|list) read_settings; use_bucket
    if [ "$1" = schedule ]; then
      [ -w "$staging" ] || die "user $(id -u) cannot write $staging. Deploy $BACKEND_NAME again: that repairs it"
      schedule
      exit
    fi
    state=$(remote_backups) || die "cannot read the bucket: check BACKUP_S3_* in .backend, and whether the storage runs"
    awk '$2 == "complete" { print $1, $3 }' <<<"$state" ;;
  now|run|prune) read_settings; use_bucket; "$1" ;;
  save) read_settings; [ "$BACKUP_DATABASE" = external ] || use_database; save "$2" "$3" ;;
  cat)
    read_settings; use_bucket
    [[ "${2:-}" =~ ^"$BACKEND_NAME"-[0-9]{8}T[0-9]{6}Z-regular$ && "${3:-}" =~ ^(manifest|database\.dump|uploads\.tar|SHA256SUMS)$ ]] \
      || die "use: cat <id> <manifest|database.dump|uploads.tar|SHA256SUMS>"
    rclone cat "$store$2/$3" ;;
  *) echo "Use: schedule, now, list, cat <id> <file>, or check" >&2; exit 2 ;;
esac
