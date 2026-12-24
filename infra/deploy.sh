#!/usr/bin/env sh
# The release step (ADR 0026): pull a commit's images, run the migrations, start them and smoke
# test them through the public address. A smoke test that fails brings the last good commit back
# and checks it; the exit is non-zero and names both. Before it stops or replaces a commit that
# failed, it prints the last log lines of that commit's edge and app, so the job's log holds the
# cause. Pull and migration failures stop before the running stack is touched. Migrations expand
# before they contract, so the previous images still run on the schema the new ones migrated.
# After a good deploy only the images of that commit and the previous one stay on the host, so the
# disk does not fill one commit at a time.
#
# Usage: deploy.sh COMPOSE SHA URL STATE_FILE
#   COMPOSE     the production stack's compose command, word-split; IMAGE_SHA picks its images
#   SHA         the commit to deploy
#   URL         the public address the smoke test goes through
#   STATE_FILE  holds the last commit that passed the smoke test
set -eu

compose="$1"
sha="$2"
url="$3"
state_file="$4"
# While the stack is not answering yet (Caddy starting, a first certificate); a wrong answer is
# final at once.
smoke_attempts=20
smoke_interval_s=3
wait_timeout_s=180
# Enough for Caddy's certificate attempts and a backend's traceback.
failure_log_lines=60

log() {
  echo "deploy: $*"
}

# The production stack with the images of one commit.
stack() {
  image_sha="$1"
  shift
  # shellcheck disable=SC2086 # COMPOSE is a command line, split on purpose
  IMAGE_SHA="$image_sha" $compose "$@"
}

start() {
  stack "$1" up --detach --no-build --wait --wait-timeout "$wait_timeout_s"
}

# Liveness must name the commit, then readiness must answer 200.
smoke_test() {
  expected="\"image_sha\":\"$1\""
  attempt=1
  while [ "$attempt" -le "$smoke_attempts" ]; do
    if health="$(curl --fail --silent --show-error --max-time 5 "$url/api/health" 2>&1)"; then
      case "$health" in
        *"$expected"*) ;;
        *)
          log "smoke test: $url/api/health answered $health, expected $expected"
          return 1
          ;;
      esac
      if curl --fail --silent --show-error --max-time 5 --output /dev/null "$url/api/health/ready"; then
        return 0
      fi
      log "smoke test: $url/api/health/ready did not answer 200"
      return 1
    fi
    log "smoke test: attempt $attempt of $smoke_attempts: $health"
    attempt=$((attempt + 1))
    sleep "$smoke_interval_s"
  done
  log "smoke test: $url/api/health never answered"
  return 1
}

# The containers are removed or replaced right after, and their logs with them.
print_failure_logs() {
  log "the last $failure_log_lines log lines of $1's edge and app:"
  stack "$1" logs --no-color --tail "$failure_log_lines" caddy frontend backend \
    || log "reading the logs of $1 failed"
}

record_good() {
  mkdir -p "$(dirname "$state_file")"
  echo "$1" > "$state_file.tmp"
  mv "$state_file.tmp" "$state_file"
}

# Removes the backend's and the frontend's images of every commit but the two given, so a rollback
# still starts from images on the host. It runs under `if`, where set -e does not apply, so every
# step returns its own failure.
remove_old_images() {
  images="$(stack "$1" config --images backend frontend)" || return 1
  for image in $(echo "$images" | grep ":$1\$"); do
    repository="${image%:*}"
    tags="$(docker image ls --filter dangling=false --format '{{.Tag}}' "$repository")" || return 1
    for tag in $tags; do
      case "$tag" in
        "$1" | "$2") ;;
        *) docker image rm "$repository:$tag" > /dev/null || return 1 ;;
      esac
    done
  done
}

previous=""
if [ -f "$state_file" ]; then
  previous="$(cat "$state_file")"
fi
log "deploying $sha; last good: ${previous:-none}"

if ! stack "$sha" pull --policy missing backend frontend; then
  log "pulling the images of $sha failed; the running stack is unchanged"
  exit 1
fi
if ! stack "$sha" run --rm backend python -m f1_strategy.adapters.migrate; then
  log "the migrations of $sha failed; the running stack is unchanged"
  exit 1
fi

if start "$sha" && smoke_test "$sha"; then
  record_good "$sha"
  log "$sha is live"
  if ! remove_old_images "$sha" "$previous"; then
    log "$sha is live, but removing the images of older commits failed"
    exit 1
  fi
  exit 0
fi

print_failure_logs "$sha"

if [ -z "$previous" ]; then
  stack "$sha" down
  log "$sha failed its smoke test and there is no previous commit to start; the stack is stopped"
  exit 1
fi

log "$sha failed its smoke test; starting $previous again"
if start "$previous" && smoke_test "$previous"; then
  log "$sha failed its smoke test; rolled back to $previous, which is live"
  exit 1
fi
log "$sha failed its smoke test, and $previous failed its own after the rollback"
exit 1
