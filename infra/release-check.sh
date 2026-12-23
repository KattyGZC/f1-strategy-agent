#!/usr/bin/env sh
# Runs infra/server/release.sh through its endings in a scratch directory, with a deploy.sh that
# stands in for the real one: a good deploy keeps the deployed release and the one before it and
# removes the others; a first deploy keeps only its own; a failed deploy removes nothing and fails;
# a commit with no release fails before any deploy. The real deploy.sh is checked by deploy-check.sh.
#
# Usage: release-check.sh
set -eu

release_script="$(cd "$(dirname "$0")" && pwd)/server/release.sh"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
failures=0

fail() {
  echo "FAIL: $1"
  failures=$((failures + 1))
}

# An app directory holding the given releases, each with a compose file and a deploy.sh that
# records its arguments, then records the commit as deployed or fails, as DEPLOY_OUTCOME says.
app_dir_with() {
  app_dir="$work/$1"
  shift
  for sha in "$@"; do
    mkdir -p "$app_dir/releases/$sha/infra"
    : > "$app_dir/releases/$sha/infra/compose.yaml"
    cat > "$app_dir/releases/$sha/infra/deploy.sh" << 'EOF'
echo "$1" > "$(dirname "$4")/deploy-compose"
[ "$DEPLOY_OUTCOME" = pass ] || exit 1
echo "$2" > "$4"
EOF
  done
  echo "$app_dir"
}

releases_in() {
  for directory in "$1/releases"/*; do
    printf '%s ' "$(basename "$directory")"
  done
}

expect_releases() {
  case_name="$1"
  app_dir="$2"
  expected="$3"
  actual="$(releases_in "$app_dir")"
  [ "$actual" = "$expected" ] || fail "$case_name: releases are '$actual', expected '$expected'"
}

# A good deploy after another one.
app_dir="$(app_dir_with good aaa bbb ccc)"
echo bbb > "$app_dir/deployed-sha"
if DEPLOY_OUTCOME=pass sh "$release_script" "$app_dir" ccc https://example.test > /dev/null; then
  expect_releases "good deploy" "$app_dir" "bbb ccc "
  [ "$(cat "$app_dir/deployed-sha")" = ccc ] || fail "good deploy: ccc is not recorded"
  expected_compose="docker compose --env-file $app_dir/.env -f $app_dir/releases/ccc/infra/compose.yaml -f $app_dir/releases/ccc/infra/compose.prod.yaml"
  [ "$(cat "$app_dir/deploy-compose")" = "$expected_compose" ] \
    || fail "good deploy: deploy.sh ran '$(cat "$app_dir/deploy-compose")', expected '$expected_compose'"
else
  fail "good deploy: release.sh failed"
fi

# The first deploy: nothing was deployed before it.
app_dir="$(app_dir_with first stale ccc)"
if DEPLOY_OUTCOME=pass sh "$release_script" "$app_dir" ccc https://example.test > /dev/null; then
  expect_releases "first deploy" "$app_dir" "ccc "
else
  fail "first deploy: release.sh failed"
fi

# A failed deploy: the rollback runs the previous images, so every release stays.
app_dir="$(app_dir_with failed aaa bbb ccc)"
echo bbb > "$app_dir/deployed-sha"
if DEPLOY_OUTCOME=fail sh "$release_script" "$app_dir" ccc https://example.test > /dev/null 2>&1; then
  fail "failed deploy: release.sh exited 0"
fi
expect_releases "failed deploy" "$app_dir" "aaa bbb ccc "
[ "$(cat "$app_dir/deployed-sha")" = bbb ] || fail "failed deploy: the last good commit changed"

# A commit whose infra/ was never copied.
app_dir="$(app_dir_with missing bbb)"
if output="$(DEPLOY_OUTCOME=pass sh "$release_script" "$app_dir" ccc https://example.test 2>&1)"; then
  fail "missing release: release.sh exited 0"
fi
case "$output" in
  *"no release of ccc"*) ;;
  *) fail "missing release: the failure does not name the commit: $output" ;;
esac
[ ! -f "$app_dir/deploy-compose" ] || fail "missing release: deploy.sh ran"

if [ "$failures" -gt 0 ]; then
  echo "release-check: $failures failure(s)"
  exit 1
fi
echo "release-check: release.sh keeps the deployed and the previous release, and fails loud"
