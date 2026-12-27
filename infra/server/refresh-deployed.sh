#!/usr/bin/env sh
# Runs infra/refresh.sh on the server against the deployed commit (ADR 0028): its release's
# refresh.sh, its images, its compose files. It first takes the deploy's lock, so a refresh never
# runs beside a migration or a release being removed, and waits for a deploy that holds it.
#
# Usage: refresh-deployed.sh APP_DIR [FIRST_SEASON]
#   APP_DIR       the deploy's directory on the server, /srv/f1
#   FIRST_SEASON  as refresh.sh takes it: without it, the season in progress only
set -eu

app_dir="$1"
first_season="${2:-}"
state_file="$app_dir/deployed-sha"

exec 9> "$app_dir/deploy.lock"
echo "refresh: waiting for the deploy's lock"
flock 9

[ -s "$state_file" ] || {
  echo "refresh: nothing is deployed: $state_file is missing or empty" >&2
  exit 1
}
sha="$(cat "$state_file")"
release="$app_dir/releases/$sha"
export IMAGE_SHA="$sha"
compose="$(sh "$release/infra/server/compose-command.sh" "$app_dir" "$sha")"
echo "refresh: on the deployed commit $sha"
# shellcheck disable=SC2086 # first_season is one word or none
sh "$release/infra/refresh.sh" "$compose run --rm backend python -m f1_strategy.adapters.cli" $first_season
