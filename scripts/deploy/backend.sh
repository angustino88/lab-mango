#!/usr/bin/env bash
# Deploy and manage LabMango workspace backends with docker-compose.prod.yml.
#
# Committed (all SOPS-encrypted):   .envs/.production/<workspace>/{.backend,.django,.postgres}.enc
# Server state (never committed):   $LABMANGO_DATA_DIR/<workspace>/  (default /srv/labmango/<workspace>)
#   .backend .django .postgres      decrypted on every deploy, mode 600
#   staticfiles/                    collectstatic output
#   media/                          uploaded files (USE_MINIO=False)
#   backups/                        database and uploads, see "backup"
#   ssl/server.crt, ssl/server.key  nginx TLS (profile "nginx")
# Optional extra CA certificates for the image build: $LABMANGO_DATA_DIR/ca-certificates/*.crt
#
# See scripts/deploy/README.md.
set -euo pipefail

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo_root=$(CDPATH= cd -- "$script_dir/../.." && pwd)
cd "$repo_root"

envs_root=.envs/.production
compose_file=docker-compose.prod.yml
config_files=(.backend .django .postgres)
data_dir=${LABMANGO_DATA_DIR:-/srv/labmango}

# The server's age key: default location unless the caller set one.
if [ -z "${SOPS_AGE_KEY:-}" ] && [ -z "${SOPS_AGE_KEY_FILE:-}" ] && [ -r /etc/labmango/age.key ]; then
  export SOPS_AGE_KEY_FILE=/etc/labmango/age.key
fi

usage() {
  cat >&2 <<'EOF'
Usage: scripts/deploy/backend.sh <command> [workspace...]

Configuration (developer machine; files stay encrypted in git):
  list                            Workspaces and their encrypted files
  init <workspace>               Create plaintext .backend/.django/.postgres from the templates
  encrypt <workspace> [--keep]   Encrypt them to *.enc (recipients from .sops.yaml) and delete the plaintext
  edit <workspace> <file>        Edit an encrypted file in place: file is backend, django or postgres
  updatekeys <workspace>         Re-encrypt after recipients changed in .sops.yaml

Deployment (server; needs the server's age key, default /etc/labmango/age.key):
  decrypt <workspace>            Decrypt to the state folder only
  deploy <workspace>...|--all    Decrypt to the state folder, build and start
  down <workspace>               Stop and remove containers (database volumes are kept)
  wait-ready <workspace>          Wait until the app answers /health/ready; fails early when it keeps crashing
  ps|logs|restart|config <workspace> [args]
                                  Pass through to docker compose for that workspace

Backup and restore (server; uses the files of the last deploy, no age key needed):
  backup <workspace>              Back up the bundled database and the uploads, then copy to BACKUP_COPY_TO if set
  backups <workspace>             List the backups on this server, newest first
  restore <workspace> <backup> [--confirm <workspace>] [--no-safety-backup]
                                  Replace the live data; asks for the workspace name unless --confirm gives it
  restore-test <workspace> [backup]
                                  Restore into a throwaway container and check it (default: the newest backup)

Backups in a bucket (server; profile "backup" in .backend):
  backup-now <workspace>          One backup to the bucket at once
  remote-backups <workspace>      List the complete backups in the bucket, newest first
  fetch <workspace> <backup>      Download one into the backups on this server, for restore and restore-test
EOF
  exit 2
}

log_file=   # set by restore: its messages and errors must survive a closed terminal
info() {
  [ -z "$log_file" ] || printf '%s %s\n' "$(date -u +%FT%TZ)" "$*" >>"$log_file" || true
  printf '==> %s\n' "$*" >&2 2>/dev/null || true
}
die() {
  [ -z "$log_file" ] || printf '%s error: %s\n' "$(date -u +%FT%TZ)" "$*" >>"$log_file" || true
  printf 'error: %s\n' "$*" >&2 2>/dev/null || true
  exit 1
}

# Once restore has stopped the app, docker has to finish what it starts: in its own session neither Ctrl-C nor a
# closed terminal reaches it, and it reports to the log file.
insulated=
docker() {
  if [ -n "$insulated" ]; then setsid --wait docker "$@" 2>>"$log_file"; else command docker "$@"; fi
}

validate_name() {
  [[ "$1" =~ ^[a-z0-9][a-z0-9_-]{0,39}$ ]] \
    || die "workspace name '$1' must be lowercase letters, digits, '-' or '_' (max 40 chars)"
}

workspace_dir() { printf '%s/%s' "$envs_root" "$1"; }
state_dir() { printf '%s/%s' "$data_dir" "$1"; }

require_workspace() {
  validate_name "$1"
  local f
  for f in "${config_files[@]}"; do
    [ -f "$(workspace_dir "$1")/$f.enc" ] \
      || die "missing $(workspace_dir "$1")/$f.enc (create with: scripts/deploy/backend.sh init $1)"
  done
}

all_workspaces() {
  local f
  for f in "$envs_root"/*/.backend.enc; do
    [ -f "$f" ] && basename "$(dirname "$f")"
  done
}

require_sops() { command -v sops >/dev/null || die "sops is not installed (scripts/sops/README.md)"; }

# Read KEY from a dotenv file without sourcing it.
env_value() {
  sed -n "s/^[[:space:]]*$2=\\(.*\\)$/\\1/p" "$1" | tail -n 1 | tr -d '"'"'"' \r'
}

sops_dotenv() { sops --input-type dotenv --output-type dotenv "$@"; }

checkout_release() { git -C "$repo_root" rev-parse --short HEAD 2>/dev/null || true; }

compose() {
  local name=$1; shift
  local state; state=$(state_dir "$name")
  [ -f "$state/.backend" ] || die "$state/.backend not found; run: scripts/deploy/backend.sh deploy $name"
  local declared; declared=$(env_value "$state/.backend" BACKEND_NAME)
  [ "$declared" = "$name" ] || die "$name/.backend has BACKEND_NAME=$declared; it must be $name"
  local release app_user; release=$(checkout_release)
  # The backup container runs as the owner of the uploads, who can read all of them. Never as root.
  app_user=$(stat -c %u:%g "$state/media" 2>/dev/null) || app_user=
  [[ "$app_user" != 0:* ]] || app_user=
  BACKEND_NAME=$name LABMANGO_STATE_DIR=$state LABMANGO_RELEASE=$release LABMANGO_APP_USER=$app_user \
    LABMANGO_BACKUP_DATABASE=$backup_database LABMANGO_BACKUP_UPLOADS=$backup_uploads docker compose \
    --project-name "labmango-$name" \
    --file "$compose_file" \
    --env-file "$state/.backend" \
    "$@"
}

# --- Configuration as Compose resolved it ---------------------------------------------------------------------
# Comments, quotes, "export", variables of the calling shell and profiles like "*" change what Compose does. Reading
# the files a second time here could give another answer, for example skip the backup of a database that is in use.
config_text=
backup_database=; backup_uploads=   # for the backup container, which does not get .django: what it has to save
load_config() {
  backup_database=; backup_uploads=
  config_text=$(compose "$1" config) || die "docker compose cannot read the configuration of $1"
  decide_database "$1"
  backup_database=included; [ "$database_mode" = bundled ] || backup_database=external
  backup_uploads=included; ! uses_minio || backup_uploads=minio
}

# config_text holds secrets: it goes through pipes, not here-strings, which bash may put in a temporary file.
has_service() {
  printf '%s\n' "$config_text" | awk -v service="$1:" '/^[^ ]/ { top = $1 }
    top == "services:" && /^  [^ ]/ && $1 == service { found = 1 } END { exit !found }'
}

enabled_services() {
  printf '%s\n' "$config_text" | awk '/^[^ ]/ { top = $1 } top == "services:" && /^  [^ ]/ { sub(/:$/, "", $1); print $1 }'
}

# config_value x-backend-sh KEY: a setting for this script; config_value <service> KEY: an environment variable of it.
config_value() {
  printf '%s\n' "$config_text" | awk -v block="$1:" -v key="$2:" '
    /^[^ ]/ { top = $1; service = section = "" }
    /^  [^ ]/ { service = $1; section = "" }
    /^    [^ ]/ { section = $1 }
    (top == block && /^  [^ ]/ || top == "services:" && service == block && section == "environment:" && /^      [^ ]/) \
      && $1 == key { found = 1; depth = match($0, /[^ ]/); sub(/^ *[^ ]+ ?/, ""); value = $0; next }
    # A long value with spaces continues on the next lines, indented deeper.
    found && match($0, /[^ ]/) > depth { sub(/^ */, ""); value = value " " $0; next }
    { found = 0 }
    END { print value }' \
    | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\\(.*\\)'\$/\\1/" -e 's/\$\$/$/g'   # Compose prints $ as $$
}

is_true() { case "${1,,}" in true|on|ok|y|yes|1) return 0 ;; esac; return 1; }

postgres_container() { printf 'labmango-%s-postgres' "$1"; }
backup_container() { printf 'labmango-%s-backup' "$1"; }
container_exists() {
  local names; names=$(docker ps --all --format '{{.Names}}') || die "docker does not answer"
  grep -qxF -- "$1" <<<"$names"
}
volume_exists() {
  local names; names=$(docker volume ls --quiet) || die "docker does not answer"
  grep -qxF -- "$1" <<<"$names"
}

# Sets database_mode to bundled or external, and db_name when it is bundled. Never prints the URL.
database_mode=; db_name=
decide_database() {
  local name=$1 rest hostport port here=no external=no
  rest=$(config_value django DATABASE_URL)
  [ -n "$rest" ] || die "DATABASE_URL of $name is empty"
  rest=${rest#*://}; rest=${rest%%\?*}
  hostport=${rest%%/*}; hostport=${hostport##*@}
  port=$(config_value x-backend-sh POSTGRES_PORT)
  ! is_true "$(config_value x-backend-sh EXTERNAL_DATABASE)" || external=yes
  if has_service postgres; then
    case "$hostport" in
      "127.0.0.1:$port"|"localhost:$port"|"[::1]:$port") here=yes ;;
      127.0.0.1|localhost|"[::1]") [ "$port" != 5432 ] || here=yes ;;
    esac
  fi
  if [ "$here" = yes ]; then
    [ "$external" = no ] \
      || die "EXTERNAL_DATABASE is set, but DATABASE_URL points to the PostgreSQL container of $name: remove the setting"
    database_mode=bundled; db_name=${rest#*/}
    # Short enough for the suffixes that restore adds (PostgreSQL names have at most 63 characters).
    [[ "$db_name" =~ ^[A-Za-z_][A-Za-z0-9_-]{0,38}$ ]] && [ "$db_name" != postgres ] \
      || die "the database name in DATABASE_URL must be 1 to 39 letters, digits, '_' or '-', and not 'postgres'"
    return 0
  fi
  if [ "$external" = no ] && { has_service postgres || container_exists "$(postgres_container "$name")" \
    || volume_exists "labmango-${name}_postgres_data"; }; then
    # Going on would leave a database without backup, silently.
    die "$name has a PostgreSQL container or volume on this server, but its configuration does not use it. If it should:" \
      "check COMPOSE_PROFILES and POSTGRES_PORT in .backend and DATABASE_URL in .postgres. If the database is external on" \
      "purpose: set EXTERNAL_DATABASE=True in .backend"
  fi
  database_mode=external; db_name=
}

uses_minio() { is_true "$(config_value django USE_MINIO)"; }

cmd_list() {
  local d f
  printf '%-24s %s\n' WORKSPACE FILES
  for d in "$envs_root"/*/; do
    [ -d "$d" ] || continue
    printf '%-24s' "$(basename "$d")"
    for f in "${config_files[@]}"; do
      if [ -f "$d/$f.enc" ]; then printf ' %s.enc' "$f"; else printf ' (missing %s.enc)' "$f"; fi
    done
    printf '\n'
  done
}

cmd_init() {
  local name=$1 dir f; validate_name "$name"; dir=$(workspace_dir "$name")
  mkdir -p "$dir"
  for f in "${config_files[@]}"; do
    [ -e "$dir/$f.enc" ] && die "$dir/$f.enc already exists; use: scripts/deploy/backend.sh edit $name ${f#.}"
  done
  (umask 077
   sed "s/^BACKEND_NAME=.*/BACKEND_NAME=$name/" "$envs_root/.backend.example" > "$dir/.backend"
   cp "$envs_root/.django.example" "$dir/.django"
   cp "$envs_root/.postgres.example" "$dir/.postgres")
  info "Created plaintext $dir/.backend, .django and .postgres (git-ignored)"
  info "Next: fill in every replace-with-* value, then: scripts/deploy/backend.sh encrypt $name"
}

# Encrypt with .sops.yaml rules; SOPS_AGE_RECIPIENT overrides them when set.
encrypt_file() {
  local in=$1 out=$2
  if [ -n "${SOPS_AGE_RECIPIENT:-}" ]; then
    sops_dotenv --encrypt --age "$SOPS_AGE_RECIPIENT" --output "$out" "$in"
  else
    [ -f .sops.yaml ] || die "no .sops.yaml (copy .sops.yaml.example) and SOPS_AGE_RECIPIENT is not set"
    sops_dotenv --encrypt --output "$out" "$in"
  fi
}

cmd_encrypt() {
  local name=$1 keep=${2:-} dir f; validate_name "$name"; dir=$(workspace_dir "$name"); require_sops
  for f in "${config_files[@]}"; do
    [ -f "$dir/$f" ] || die "missing plaintext $dir/$f"
  done
  [ "$(env_value "$dir/.backend" BACKEND_NAME)" = "$name" ] || die "$dir/.backend must set BACKEND_NAME=$name"
  for f in "${config_files[@]}"; do
    grep -q 'replace-with-' "$dir/$f" && printf 'warning: %s still contains replace-with-* values\n' "$dir/$f" >&2
    encrypt_file "$dir/$f" "$dir/$f.enc"
    info "Encrypted $dir/$f -> $dir/$f.enc"
  done
  if [ "$keep" != "--keep" ]; then
    for f in "${config_files[@]}"; do rm -f "$dir/$f"; done
    info "Removed plaintext files; change values later with: scripts/deploy/backend.sh edit $name <file>"
  fi
}

cmd_edit() {
  local name=$1 file=${2:-}; require_workspace "$name"; require_sops
  case "$file" in backend|django|postgres) ;; *) usage ;; esac
  sops_dotenv "$(workspace_dir "$name")/.$file.enc"
}

cmd_updatekeys() {
  local name=$1 f; require_workspace "$name"; require_sops
  for f in "${config_files[@]}"; do
    sops updatekeys --yes --input-type dotenv "$(workspace_dir "$name")/$f.enc"
  done
}

cmd_decrypt() {
  local name=$1 state f; require_workspace "$name"; require_sops
  if [ -z "${SOPS_AGE_KEY:-}" ] && [ -z "${SOPS_AGE_KEY_FILE:-}" ]; then
    die "no age key: put the server key at /etc/labmango/age.key or set SOPS_AGE_KEY_FILE"
  fi
  lock_workspace "$name"   # a running backup or restore reads these files
  state=$(state_dir "$name")
  for f in "${config_files[@]}"; do
    (umask 077; sops_dotenv --decrypt --output "$state/$f.tmp" "$(workspace_dir "$name")/$f.enc") \
      || die "cannot decrypt $name/$f.enc: this server's key is not a recipient for $name"
    mv "$state/$f.tmp" "$state/$f"
  done
  info "Decrypted $name configuration to $state"
}

# "port KEY" for every port the workspace's enabled services take on the host.
workspace_ports() {
  local key v keys=(UVICORN_PORT REDIS_PORT)
  ! has_service nginx || keys+=(NGINX_HTTP_PORT NGINX_HTTPS_PORT)
  ! has_service postgres || keys+=(POSTGRES_PORT)
  for key in "${keys[@]}"; do
    v=$(config_value x-backend-sh "$key")
    [ -n "$v" ] || die "$key is not set in .backend"
    printf '%s %s\n' "$v" "$key"
  done
}

# Fail when a workspace to deploy shares a port with another one of them, or with one that runs on this server:
# GitHub deploys workspaces one by one, so each run sees only its own.
check_ports() {
  local seen="" d other dir running ports v key owner
  local others=()
  for dir in "$data_dir"/*/; do
    other=$(basename "$dir")
    [ -f "$dir/.backend" ] && [[ " $* " != *" $other "* ]] || continue
    running=$(docker ps --quiet --filter "label=com.docker.compose.project=labmango-$other") || die "docker does not answer"
    [ -z "$running" ] || others+=("$other")
  done
  for d in "${others[@]}" "$@"; do
    if ! ports=$(load_config "$d" && workspace_ports); then
      [[ " $* " != *" $d "* ]] || exit 1
      info "WARNING: cannot read the ports of $d; not compared"
      continue
    fi
    while read -r v key; do
      owner=$(awk -v p="$v" '$1 == p { print $2; exit }' <<<"$seen")
      [ -z "$owner" ] || die "port $v is used by both $owner and $d/$key"
      seen+=$'\n'"$v $d/$key"
    done <<<"$ports"
  done
}

check_tls() {
  local name=$1 state; state=$(state_dir "$name")
  mkdir -p "$state/ssl"
  if has_service nginx; then
    [ -f "$state/ssl/server.crt" ] && [ -f "$state/ssl/server.key" ] \
      || die "profile nginx needs $state/ssl/server.crt and server.key"
  fi
}

# Without the file Docker would create a folder with its name.
check_command_key() {
  local name=$1 state key; state=$(state_dir "$name")
  if has_service agent-command-signer; then
    [ -f "$state/agent-command-key.pem" ] \
      || die "profile agent-commands needs $state/agent-command-key.pem (Ed25519 private key)"
  fi
  # In .django they would reach the web process.
  for key in AGENT_COMMAND_IS_SIGNER AGENT_COMMAND_SIGNING_KEY_PATH; do
    [ -z "$(env_value "$state/.django" "$key")" ] || die "remove $key from $state/.django; only the signer container sets it"
  done
}

# The backup container checks its settings with the same script, but then the deploy is already over.
check_backup_service() {
  local name=$1
  has_service backup || return 0
  [ "$backup_database" = external ] || [ "$(config_value backup DATABASE_URL)" = "$(config_value django DATABASE_URL)" ] \
    || die "DATABASE_URL of $name must be in .postgres, and not in .django: the backup container reads only .postgres"
  (
    for key in BACKEND_NAME BACKUP_S3_ENDPOINT BACKUP_S3_BUCKET BACKUP_S3_ACCESS_KEY BACKUP_S3_SECRET_KEY \
      BACKUP_S3_KEEP_DAYS BACKUP_S3_MAX_HOURS BACKUP_SCHEDULE TZ; do
      export "$key=$(config_value backup "$key")"
    done
    export BACKUP_DATABASE=$backup_database BACKUP_UPLOADS=$backup_uploads
    exec bash compose/production/backup/s3-backup.sh check
  ) || die "profile backup of $name cannot work with these settings; see README.md \"Backups in a bucket\""
  [[ "$(config_value backup BACKUP_S3_ENDPOINT)" != http://* ]] \
    || info "WARNING: BACKUP_S3_ENDPOINT of $name uses http: backups go through the network unencrypted"
}

# Compose leaves the container alone when its profile is switched off, and it would go on with the old settings.
remove_unused_backup_service() {
  local container; container=$(backup_container "$1")
  if ! has_service backup && container_exists "$container"; then
    docker rm --force "$container" >/dev/null || die "cannot remove $container"
    info "Removed $container: the profile backup is off"
  fi
}

# The image of the backup container does not know the owner of the uploads, so a new staging volume is open to every
# user in the container. An existing one may belong to an earlier user. No other program works in it.
prepare_backup_staging() {
  local name=$1 volume=labmango-$1_backup_staging
  has_service backup && volume_exists "$volume" || return 0
  # shellcheck disable=SC2016  # expanded by the container's shell
  docker run --rm --label "$helper_label=$name" --network none --log-driver none --user 0 --volume "$volume:/staging" \
    --entrypoint sh "labmango-backend:$name" -c 'set -e
      find /staging -ignore_readdir_race ! -user django -exec chown django:django {} +
      chmod 700 /staging' </dev/null || die "cannot prepare the volume $volume"
}

# Extra CA certificates kept on the server are added to the image build context.
stage_ca_certificates() {
  local f
  for f in "$data_dir"/ca-certificates/*.crt; do
    [ -f "$f" ] && cp "$f" ssl_certificates/
  done
  return 0
}

helper_label=labmango.helper

# Remove what is left of interrupted state_sh calls, for the workspaces whose lock this process holds.
remove_helpers() {
  local name id
  for name in "${!lock_fds[@]}"; do
    for id in $(docker ps --all --quiet --filter "label=$helper_label=$name"); do docker rm --force "$id" >/dev/null; done
  done
}

# Run a shell script as root in the workspace's image, with the state folder at /state. Uploads belong to the
# image's django user, which the deploy user can neither read reliably nor change. No container log: the output
# can be a whole archive.
state_sh() {
  local name=$1 script=$2; shift 2
  docker run --rm --label "$helper_label=$name" --network none --log-driver none --user 0 \
    --volume "$(state_dir "$name"):/state" --entrypoint sh "labmango-backend:$name" -c "$script" sh "$@"
}

# Create the bind-mounted folders and give them to the image's non-root django user. Other users of the server
# cannot reach them: the state folder has mode 700.
prepare_folders() {
  # shellcheck disable=SC2016  # expanded by the container's shell
  state_sh "$1" 'set -e; cd /state
    for d in staticfiles media media/resources media/visual_models; do
      # Root would follow it, and nginx would then serve another folder.
      [ ! -L "$d" ] || { echo "$d is a symbolic link" >&2; exit 1; }
      mkdir -p "$d"
      [ "$(stat -c %U "$d")" = django ] || chown -R django:django "$d"
      chmod 755 "$d"
    done' || die "cannot prepare staticfiles and media in $(state_dir "$1")"
}

# Who runs what in PostgreSQL. The app's role owns its database, so it can put functions, constraints and settings in
# there that run with the rights of whoever uses them. Hence:
# - The administrator connects only to the database "postgres", and for pg_dump, which evaluates none of those.
# - Everything else in a database of the app, loading a dump included, runs as the owner of that database.
# Both log in through the socket inside the container. A search_path given here beats one that the app's role stored.
pg_options='-cstatement_timeout=0 -csearch_path=pg_catalog,pg_temp'

# The administrator role is "postgres". Databases made by the first version of this stack have no such role: there
# POSTGRES_USER is the administrator. Pass stdin explicitly.
pg_admin() {   # container, tool, arguments
  local container=$1; shift
  # shellcheck disable=SC2016  # expanded by the container's shell
  docker exec -i -e PGOPTIONS="$pg_options" "$container" sh -c '
    admin=postgres
    psql -X -U postgres -d postgres -c "SELECT 1" </dev/null >/dev/null 2>&1 || admin=${POSTGRES_USER:-postgres}
    tool=$1; shift; exec "$tool" -U "$admin" "$@"' sh "$@"
}
admin_sql() { pg_admin "$1" psql -X -q -A -t -v ON_ERROR_STOP=1 -d postgres -c "$2" </dev/null; }

pg_owner() {   # container, role, tool, arguments
  local container=$1 role=$2 tool=$3; shift 3
  docker exec -i -e PGOPTIONS="$pg_options" "$container" "$tool" -U "$role" "$@"
}
owner_sql() { pg_owner "$1" "$2" psql -X -q -A -t -v ON_ERROR_STOP=1 -d "$3" -c "$4" </dev/null; }   # container, role, database, SQL

database_owner() {   # container, database
  admin_sql "$1" "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = '$2'"
}

is_running() { [ "$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null || true)" = true ]; }

# One backup, restore or deploy per workspace at a time. The kernel drops the lock when the process ends.
declare -A lock_fds=()
lock_workspace() {
  local state fd; state=$(state_dir "$1")
  [ -z "${lock_fds[$1]:-}" ] || return 0
  mkdir -p "$state" 2>/dev/null || die "cannot create $state; create $data_dir owned by the deploy user"
  chmod 700 "$state"
  exec {fd}>"$state/.lock" || die "cannot write $state/.lock"
  # The backup container takes the same lock as another user. The file is empty, and the folder is closed to others.
  chmod 644 "$state/.lock" 2>/dev/null || true
  flock --wait "${LABMANGO_LOCK_WAIT:-600}" "$fd" || die "another command for $1 is still running (deploy, backup, restore, restart or down)"
  lock_fds[$1]=$fd
}
unlock_workspace() { local fd=${lock_fds[$1]}; exec {fd}>&-; unset "lock_fds[$1]"; }

# While this file exists, nobody knows whether the live database and the live uploads belong together.
unfinished_restore() { printf '%s/.restore-unfinished' "$(state_dir "$1")"; }
refuse_unfinished_restore() {
  local marker; marker=$(unfinished_restore "$1")
  [ ! -e "$marker" ] || die "a restore of $1 did not finish ($(tr '\n' ' ' <"$marker" | sed 's/ $//')), so the database and" \
    "the uploads may not belong together. Nothing was changed. Follow scripts/deploy/README.md \"An interrupted restore\""
}

require_state() {
  validate_name "$1"
  local f
  for f in "${config_files[@]}"; do
    [ -f "$(state_dir "$1")/$f" ] || die "$(state_dir "$1")/$f not found; run: scripts/deploy/backend.sh deploy $1"
  done
}

# The container creates the database and the app's role only once, from these values. Wrong ones leave a half-made volume.
check_first_start() {
  local name=$1 user url_user
  has_service postgres && ! volume_exists "labmango-${name}_postgres_data" || return 0
  user=$(config_value postgres POSTGRES_USER)
  url_user=$(config_value django DATABASE_URL); url_user=${url_user#*://}; url_user=${url_user%%[:@]*}
  [ -n "$user" ] && [ "$user" != postgres ] || die "POSTGRES_USER of $name must be the app's own role, not empty or 'postgres'"
  [ -n "$(config_value postgres POSTGRES_PASSWORD)" ] || die "POSTGRES_PASSWORD of $name is empty"
  [ "$database_mode" = bundled ] || return 0   # moving: the app still uses the external database
  [ "$url_user" = "$user" ] || die "DATABASE_URL of $name must use the role in POSTGRES_USER"
  [ "$(config_value postgres POSTGRES_DB)" = "$db_name" ] || die "DATABASE_URL of $name must name the database in POSTGRES_DB"
}

# Many processes with full pools can exceed max_connections (docs/architecture/database-connections.md).
check_connection_budget() {
  local name=$1 web pool max need
  [ "$database_mode" = bundled ] || return 0
  web=$(config_value django WEB_CONCURRENCY); pool=$(config_value django DB_POOL_MAX_SIZE)
  max=$(config_value x-backend-sh POSTGRES_MAX_CONNECTIONS)
  [[ "${web:-2}${pool:-20}$max" =~ ^[0-9]+$ ]] || die "WEB_CONCURRENCY, DB_POOL_MAX_SIZE and POSTGRES_MAX_CONNECTIONS must be numbers"
  need=$(((${web:-2} + $(nproc) + 1) * ${pool:-20} + 10))
  [ "$need" -le "$max" ] \
    || info "WARNING: $name can open $need database connections; set POSTGRES_MAX_CONNECTIONS=$need in .backend"
}

# After a move to an external database neither deploy nor down stops the old container.
warn_unused_database() {
  local name=$1 container; container=$(postgres_container "$name")
  if [ "$database_mode" = external ] && ! has_service postgres && container_exists "$container"; then
    info "WARNING: $container still exists but $name does not use it. Remove it with: docker stop $container && docker rm $container (its volume stays)"
  fi
}

# The signing key belongs to the image's django user and nobody else can read it.
prepare_command_key() {
  local name=$1 file uid
  file=$(state_dir "$name")/agent-command-key.pem
  [ -f "$file" ] || return 0
  uid=$(docker run --rm --entrypoint id "labmango-backend:$name" -u)
  if [ "$(stat -c '%u' "$file")" != "$uid" ]; then
    chown "$uid" "$file" 2>/dev/null || sudo -n chown "$uid" "$file" \
      || die "cannot chown $file to $uid; run once: sudo chown $uid $file"
  fi
  case "$(stat -c '%a' "$file")" in
    400|600) ;;
    *) chmod 600 "$file" 2>/dev/null || sudo -n chmod 600 "$file" \
         || die "$file is readable by others; run once: sudo chmod 600 $file" ;;
  esac
}

# Wait for /health/ready. A container that exited or crashed three times since the start of the wait will not recover.
wait_ready() {
  local container=labmango-$1-django port deadline status restarts first
  port=$(config_value x-backend-sh UVICORN_PORT)
  first=$(docker inspect -f '{{.RestartCount}}' "$container") || return 1
  deadline=$((SECONDS + ${LABMANGO_READY_TIMEOUT:-900}))
  while [ "$SECONDS" -lt "$deadline" ]; do
    # The proxy header as nginx or the router sends it, so the HTTPS redirect does not answer 301.
    if curl -fsS --noproxy '*' --max-time 10 -o /dev/null -H 'X-Forwarded-Proto: https' \
      "http://127.0.0.1:$port/health/ready" 2>/dev/null; then return 0; fi
    read -r status restarts <<<"$(docker inspect -f '{{.State.Status}} {{.RestartCount}}' "$container")" || return 1
    case "$status" in ''|exited|dead) info "$container is not running"; return 1 ;; esac
    if [ "$restarts" -ge $((first + 3)) ]; then info "$container keeps crashing"; return 1; fi
    sleep 3
  done
  return 1
}

cmd_wait_ready() {
  local name=$1; require_state "$name"
  load_config "$name"
  wait_ready "$name" || die "$name did not become ready"
  info "$name is ready"
}

# shellcheck source=scripts/deploy/backup.sh
. "$script_dir/backup.sh"

cmd_deploy() {
  local workspaces=("$@") sorted d
  if [ "${workspaces[0]:-}" = "--all" ]; then
    mapfile -t workspaces < <(all_workspaces)
    [ "${#workspaces[@]}" -gt 0 ] || die "no workspaces in $envs_root"
  fi
  [ "${#workspaces[@]}" -gt 0 ] || usage
  for d in "${workspaces[@]}"; do require_workspace "$d"; done
  # Sorted, or "deploy a b" and "deploy b a" would wait for each other.
  mapfile -t sorted < <(printf '%s\n' "${workspaces[@]}" | sort)
  for d in "${sorted[@]}"; do lock_workspace "$d"; done
  for d in "${workspaces[@]}"; do refuse_unfinished_restore "$d"; done
  for d in "${workspaces[@]}"; do cmd_decrypt "$d"; load_config "$d"; check_tls "$d"; check_command_key "$d"; check_backup_service "$d"; done
  check_ports "${workspaces[@]}"
  stage_ca_certificates
  for d in "${workspaces[@]}"; do
    info "Deploying $d ($(git rev-parse --short HEAD 2>/dev/null || echo 'unknown revision'))"
    load_config "$d"
    compose "$d" build
    prepare_folders "$d"
    prepare_backup_staging "$d"
    prepare_command_key "$d"
    check_connection_budget "$d"
    check_first_start "$d"
    backup_before_deploy "$d"
    compose "$d" up -d --remove-orphans
    checkout_release >"$(state_dir "$d")/.release"
    warn_unused_database "$d"
    remove_unused_backup_service "$d"
    compose "$d" ps
    unlock_workspace "$d"
  done
}

[ $# -ge 1 ] || usage
command=$1; shift
case "$command" in
  list) cmd_list ;;
  wait-ready) [ $# -eq 1 ] || usage; cmd_wait_ready "$1" ;;
  init|updatekeys|decrypt) [ $# -eq 1 ] || usage; "cmd_$command" "$1" ;;
  encrypt) [ $# -ge 1 ] || usage; cmd_encrypt "$@" ;;
  edit) [ $# -eq 2 ] || usage; cmd_edit "$1" "$2" ;;
  deploy) cmd_deploy "$@" ;;
  backup|backups) [ $# -eq 1 ] || usage; "cmd_$command" "$1" ;;
  restore)
    [ $# -ge 2 ] || usage
    name=$1; backup=$2; shift 2
    confirm=; safety=yes
    while [ $# -gt 0 ]; do
      case "$1" in
        --confirm) [ -n "${2:-}" ] || usage; confirm=$2; shift 2 ;;
        --no-safety-backup) safety=no; shift ;;
        *) usage ;;
      esac
    done
    cmd_restore "$name" "$backup" "$confirm" "$safety" ;;
  restore-test) [ $# -ge 1 ] && [ $# -le 2 ] || usage; cmd_restore_test "$@" ;;
  backup-now) [ $# -eq 1 ] || usage; cmd_backup_now "$1" ;;
  remote-backups) [ $# -eq 1 ] || usage; cmd_remote_backups "$1" ;;
  fetch) [ $# -eq 2 ] || usage; cmd_fetch "$1" "$2" ;;
  down|ps|logs|restart|config)
    [ $# -ge 1 ] || usage
    name=$1; shift; validate_name "$name"
    if [ -f "$(state_dir "$name")/.backend" ]; then
      # down too: the repair in the README needs the containers.
      case "$command" in down|restart) lock_workspace "$name"; refuse_unfinished_restore "$name" ;; esac
    fi
    compose "$name" "$command" "$@" ;;
  -h|--help|help) usage ;;
  *) usage ;;
esac
