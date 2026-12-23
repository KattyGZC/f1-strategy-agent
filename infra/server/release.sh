#!/usr/bin/env sh
# Deploys one release on the server (ADR 0026), as the deploy user, from the release's own copy.
# The deploy workflow has already extracted the commit's infra/ into releases/SHA and written
# .env; this runs deploy.sh on that commit's compose files and, after a good deploy, removes every
# release but the deployed one and the one before it, as deploy.sh does with the images.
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

[ -f "$release/infra/compose.yaml" ] || {
  echo "release: no release of $sha at $release" >&2
  exit 1
}

previous=""
if [ -f "$state_file" ]; then
  previous="$(cat "$state_file")"
fi

compose="docker compose --env-file $app_dir/.env -f $release/infra/compose.yaml -f $release/infra/compose.prod.yaml"
# A deploy that fails exits here, and every release stays: the rollback runs the previous images.
sh "$release/infra/deploy.sh" "$compose" "$sha" "$url" "$state_file"

kept=""
for directory in "$releases"/*; do
  name="$(basename "$directory")"
  case "$name" in
    "$sha" | "$previous") kept="$kept $name" ;;
    *) rm -rf "$directory" ;;
  esac
done
echo "release: $sha is live; releases kept:$kept"
