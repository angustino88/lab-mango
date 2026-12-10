#!/usr/bin/env bash
# Instructions:
#   scripts/docker_production/run.sh list                  -> list out all backends
#   scripts/docker_production/run.sh all up -d             -> run for ALL backend
#   scripts/docker_production/run.sh eec,beta up -d       -> run command for multiple backends (comma-separated)
#   scripts/docker_production/run.sh eec logs -f django   -> run command for a single backend
#   scripts/docker_production/run.sh eec show-env         -> print merged variables of .sub/ (secrets masked)
# Variables live ONLY in <backend>/.sub/.env.*; they are merged into a temporary <backend>/.env
# that is deleted when this script exits. Backends without .sub/ keep using their own .env (copied temporarily).
set -uo pipefail

cd "$(dirname "$0")/../.."          # always stand in the root directory of the repo, regardless of where it's called from
ENV_ROOT=".envs/.production"
COMPOSE_FILE="docker-compose-production1.yml"

# shellcheck source=../env_include.sh
source scripts/env_include.sh

# find all backend names (subdirectories of $ENV_ROOT that have .sub/.env.* or .env)
list_backends() {
  for d in "$ENV_ROOT"/*/; do
    name=$(basename "$d")
    [ "$name" = "_template" ] && continue
    has_env_sources "$ENV_ROOT/$name" && echo "$name"
  done
}

TARGET="${1:-}"
if [ -z "$TARGET" ]; then sed -n '2,9p' "$0"; exit 1; fi
shift

if [ "$TARGET" = "list" ]; then list_backends; exit 0; fi
if [ $# -eq 0 ]; then echo "Missing docker compose command, e.g.: scripts/docker_production/run.sh $TARGET up -d"; exit 1; fi

# Determine the list of backends to run
BACKENDS=()
if [ "$TARGET" = "all" ]; then
  while IFS= read -r n; do BACKENDS+=("$n"); done < <(list_backends)
else
  IFS=',' read -ra BACKENDS <<< "$TARGET"
fi
if [ ${#BACKENDS[@]} -eq 0 ]; then echo "No backends found in $ENV_ROOT"; exit 1; fi

# Run docker compose for each backend
FAILED=()
for name in "${BACKENDS[@]}"; do
  echo "===== [$name] docker compose $* ====="
  if [ "$1" = "show-env" ]; then
    show_env "$ENV_ROOT/$name" || FAILED+=("$name")
    cleanup_merged; continue
  fi
  if ! prepare_env "$ENV_ROOT/$name"; then
    echo "  Skip: no env sources for $name"
    FAILED+=("$name"); continue
  fi
  if ! DEPARTMENT_NAME="$name" docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE_RESULT" "$@"; then
    FAILED+=("$name")
  fi
  cleanup_merged
done

echo
if [ ${#FAILED[@]} -gt 0 ]; then echo "FAILED: ${FAILED[*]}"; exit 1; fi
echo "DONE: ${BACKENDS[*]}"
