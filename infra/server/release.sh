#!/usr/bin/env sh
# Deploys one release on the server (ADR 0026), as the deploy user, from the release's own copy.
# The deploy workflow has already extracted the commit's infra/ into releases/SHA and written
# .env; this runs deploy.sh on that commit's compose files and, after a good deploy, installs the
# commit's systemd units, removes every release but the deployed one and the one before it, as
# deploy.sh does with the images, and calibrates every loaded season with the commit's model.
#
# It holds the lock refresh-deployed.sh takes (ADR 0028), so a migration never runs beside a
# refresh and no release is removed under one. A deploy that finds a refresh running waits for it,
# for at most RELEASE_LOCK_WAIT_S seconds: the weekly refresh takes about 25 minutes, and a full
# rebuild takes hours, which a deploy should not wait out.
#
# One directory per commit, not one copy rewritten in place: compose recreates a container when
# the path of a file it mounts changes, not when the file's content does, so a Caddyfile or a
# Redis configuration rewritten in place would never reach the running containers.
#
# Usage: release.sh APP_DIR SHA URL
#   APP_DIR  the deploy's directory on the server, /srv/f1: .env, deployed-sha and releases/
#   SHA      the commit to deploy; APP_DIR/releases/SHA holds its infra/
#   URL      the public address the smoke test goes through
set -eu

app_dir="$1"
sha="$2"
url="$3"
releases="$app_dir/releases"
release="$releases/$sha"
state_file="$app_dir/deployed-sha"
here="$(cd "$(dirname "$0")" && pwd)"
lock_wait_s="${RELEASE_LOCK_WAIT_S:-2400}"

[ -f "$release/infra/compose.yaml" ] || {
  echo "release: no release of $sha at $release" >&2
  exit 1
}

exec 9> "$app_dir/deploy.lock"
flock -w "$lock_wait_s" 9 || {
  echo "release: a refresh still held the lock after $lock_wait_s s; $sha was not deployed" >&2
  exit 1
}

previous=""
if [ -f "$state_file" ]; then
  previous="$(cat "$state_file")"
fi

compose="$(sh "$here/compose-command.sh" "$app_dir" "$sha")"
# A deploy that fails exits here, and every release stays: the rollback runs the previous images.
sh "$release/infra/deploy.sh" "$compose" "$sha" "$url" "$state_file"
sh "$here/install-units.sh" "$here/systemd"

kept=""
for directory in "$releases"/*; do
  name="$(basename "$directory")"
  case "$name" in
    "$sha" | "$previous") kept="$kept $name" ;;
    *) rm -rf "$directory" ;;
  esac
done
echo "release: $sha is live; releases kept:$kept"

# A new CALIBRATION_VERSION reaches every loaded season with the deploy, not a week later with the
# refresh (ADR 0028, issue #93). The code is live whatever this finds, so a failure rolls nothing
# back: it fails the release and names the step; the next refresh tries again.
# shellcheck disable=SC2086 # compose is a command line, split on purpose
if ! IMAGE_SHA="$sha" $compose run --rm backend python -m f1_strategy.adapters.cli calibrate; then
  echo "release: $sha is live, but calibrating the loaded seasons failed" >&2
  exit 1
fi
echo "release: every loaded season is calibrated with $sha"
