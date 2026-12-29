#!/usr/bin/env sh
# Runs infra/server/release.sh and refresh-deployed.sh through their endings in a scratch
# directory, with a deploy.sh, a refresh.sh, a systemctl and a docker that stand in for the real
# ones. release.sh: a good deploy keeps the deployed release and the one before it, removes the
# others, installs the systemd units and calibrates every loaded season with the deployed images;
# a second one with the same units reloads nothing; a first deploy keeps only its own; a failed
# deploy removes nothing, installs nothing, calibrates nothing and fails; a calibration that fails
# after a good deploy fails the release, which stays live and complete; a commit with no release
# fails before any deploy; a deploy that cannot get the lock fails without deploying.
# refresh-deployed.sh: it runs the deployed release's refresh.sh with that commit's CLI and images,
# only once the lock is free, and fails when nothing is deployed. The real deploy.sh is checked by
# deploy-check.sh. make release-check runs this in a Linux container, for flock.
#
# Usage: release-check.sh
set -eu

server="$(cd "$(dirname "$0")" && pwd)/server"
release_script="$server/release.sh"
refresh_script="$server/refresh-deployed.sh"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
failures=0

# systemctl records its arguments; the units land under this HOME. docker records IMAGE_SHA and its
# arguments, then succeeds or fails as CALIBRATE_OUTCOME says.
mkdir -p "$work/bin" "$work/home"
printf '#!/bin/sh\necho "$*" >> "%s/systemctl.log"\n' "$work" > "$work/bin/systemctl"
cat > "$work/bin/docker" << 'STUB'
#!/bin/sh
echo "$IMAGE_SHA $*" >> "$DOCKER_LOG"
[ "${CALIBRATE_OUTCOME:-pass}" = pass ]
STUB
chmod +x "$work/bin/systemctl" "$work/bin/docker"
PATH="$work/bin:$PATH"
HOME="$work/home"
DOCKER_LOG="$work/docker.log"
unset XDG_CONFIG_HOME
export PATH HOME DOCKER_LOG
unit_dir="$HOME/.config/systemd/user"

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

# What systemctl ran since the last call; the log starts empty again.
expect_systemctl() {
  case_name="$1"
  expected="$2"
  actual="$(cat "$work/systemctl.log" 2> /dev/null || true)"
  [ "$actual" = "$expected" ] || fail "$case_name: systemctl ran '$actual', expected '$expected'"
  : > "$work/systemctl.log"
}

# What docker ran since the last call; the log starts empty again.
expect_docker() {
  case_name="$1"
  expected="$2"
  actual="$(cat "$work/docker.log" 2> /dev/null || true)"
  [ "$actual" = "$expected" ] || fail "$case_name: docker ran '$actual', expected '$expected'"
  : > "$work/docker.log"
}

# The calibration release.sh runs after a good deploy of ccc in the given app directory.
calibration_of_ccc() {
  echo "ccc compose --env-file $1/.env -f $1/releases/ccc/infra/compose.yaml -f $1/releases/ccc/infra/compose.prod.yaml run --rm backend python -m f1_strategy.adapters.cli calibrate"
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
  for unit in "$server"/systemd/*; do
    cmp -s "$unit" "$unit_dir/$(basename "$unit")" || fail "good deploy: $(basename "$unit") is not installed"
  done
  expect_systemctl "good deploy" "--user daemon-reload
--user enable --now f1-refresh.timer
--user restart f1-refresh.timer"
  expect_docker "good deploy" "$(calibration_of_ccc "$app_dir")"
else
  fail "good deploy: release.sh failed"
fi

# The next good deploy, whose units are the ones installed.
app_dir="$(app_dir_with same-units bbb ccc ddd)"
echo ccc > "$app_dir/deployed-sha"
if DEPLOY_OUTCOME=pass sh "$release_script" "$app_dir" ddd https://example.test > /dev/null; then
  expect_systemctl "same units" "--user enable --now f1-refresh.timer"
  : > "$work/docker.log"
else
  fail "same units: release.sh failed"
fi

# The first deploy: nothing was deployed before it.
app_dir="$(app_dir_with first stale ccc)"
if DEPLOY_OUTCOME=pass sh "$release_script" "$app_dir" ccc https://example.test > /dev/null; then
  expect_releases "first deploy" "$app_dir" "ccc "
  expect_systemctl "first deploy" "--user enable --now f1-refresh.timer"
  expect_docker "first deploy" "$(calibration_of_ccc "$app_dir")"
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
expect_systemctl "failed deploy" ""
expect_docker "failed deploy" ""

# A good deploy whose calibration fails: the commit is live and its release complete, and the
# release fails naming the step.
app_dir="$(app_dir_with calibration-failed aaa bbb ccc)"
echo bbb > "$app_dir/deployed-sha"
if output="$(CALIBRATE_OUTCOME=fail DEPLOY_OUTCOME=pass sh "$release_script" "$app_dir" ccc https://example.test 2>&1)"; then
  fail "failed calibration: release.sh exited 0"
fi
case "$output" in
  *"ccc is live, but calibrating the loaded seasons failed"*) ;;
  *) fail "failed calibration: the failure does not name the calibration: $output" ;;
esac
expect_releases "failed calibration" "$app_dir" "bbb ccc "
[ "$(cat "$app_dir/deployed-sha")" = ccc ] || fail "failed calibration: ccc is not recorded"
expect_systemctl "failed calibration" "--user enable --now f1-refresh.timer"
expect_docker "failed calibration" "$(calibration_of_ccc "$app_dir")"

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

# Runs a command in the background under the deploy's lock, and returns once the lock is taken;
# the holder's pid is in $holder.
hold_lock() {
  flock "$1/deploy.lock" sh -c "touch '$1/held'; $2" &
  holder=$!
  until [ -f "$1/held" ]; do
    sleep 0.1
  done
}

# A deploy while a refresh holds the lock.
app_dir="$(app_dir_with locked bbb ccc)"
echo bbb > "$app_dir/deployed-sha"
hold_lock "$app_dir" "sleep 5"
if output="$(RELEASE_LOCK_WAIT_S=1 DEPLOY_OUTCOME=pass sh "$release_script" "$app_dir" ccc https://example.test 2>&1)"; then
  fail "locked: release.sh exited 0"
fi
case "$output" in
  *"a refresh still held the lock"*) ;;
  *) fail "locked: the failure does not name the lock: $output" ;;
esac
[ ! -f "$app_dir/deploy-compose" ] || fail "locked: deploy.sh ran"
wait "$holder"

# An app directory whose deployed release has a refresh.sh that records its arguments, IMAGE_SHA,
# and whether the lock's holder had finished when it started.
refresh_app_dir() {
  app_dir="$work/$1"
  mkdir -p "$app_dir/releases/ccc/infra/server"
  cp "$server/compose-command.sh" "$app_dir/releases/ccc/infra/server/"
  cat > "$app_dir/releases/ccc/infra/refresh.sh" << 'EOF'
app_dir="$(cd "$(dirname "$0")/../../.." && pwd)"
holder="$(cat "$app_dir/holder-done" 2> /dev/null || echo running)"
printf '%s\n%s\n%s\n%s\n' "$1" "${2:-}" "$IMAGE_SHA" "$holder" > "$app_dir/refresh-args"
EOF
  echo "$app_dir"
}

# The weekly refresh, which starts only once the deploy holding the lock is done.
app_dir="$(refresh_app_dir refresh)"
echo ccc > "$app_dir/deployed-sha"
hold_lock "$app_dir" "sleep 2; echo done > '$app_dir/holder-done'"
if sh "$refresh_script" "$app_dir" > /dev/null; then
  expected="docker compose --env-file $app_dir/.env -f $app_dir/releases/ccc/infra/compose.yaml -f $app_dir/releases/ccc/infra/compose.prod.yaml run --rm backend python -m f1_strategy.adapters.cli

ccc
done"
  [ "$(cat "$app_dir/refresh-args")" = "$expected" ] \
    || fail "refresh: refresh.sh got '$(cat "$app_dir/refresh-args")', expected '$expected'"
else
  fail "refresh: refresh-deployed.sh failed"
fi
wait "$holder"

# The rebuild, from a first season.
app_dir="$(refresh_app_dir rebuild)"
echo ccc > "$app_dir/deployed-sha"
if sh "$refresh_script" "$app_dir" 2023 > /dev/null; then
  [ "$(sed -n 2p "$app_dir/refresh-args")" = 2023 ] || fail "rebuild: refresh.sh did not get the first season"
else
  fail "rebuild: refresh-deployed.sh failed"
fi

# A refresh before the first deploy.
app_dir="$(refresh_app_dir undeployed)"
if output="$(sh "$refresh_script" "$app_dir" 2>&1)"; then
  fail "undeployed: refresh-deployed.sh exited 0"
fi
case "$output" in
  *"nothing is deployed"*) ;;
  *) fail "undeployed: the failure does not say nothing is deployed: $output" ;;
esac
[ ! -f "$app_dir/refresh-args" ] || fail "undeployed: refresh.sh ran"

if [ "$failures" -gt 0 ]; then
  echo "release-check: $failures failure(s)"
  exit 1
fi
echo "release-check: release.sh keeps the right releases, installs the units, calibrates and takes the lock; refresh-deployed.sh waits for the lock and runs the deployed commit"
