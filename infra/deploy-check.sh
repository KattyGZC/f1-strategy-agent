#!/usr/bin/env sh
# Runs deploy.sh through its endings against the production stack on this machine: a first deploy
# that fails its smoke test stops the stack; a good commit goes live, is recorded, and leaves the
# images of the commit before it and no others; a later one that fails is replaced by the recorded
# one. The failing commit is this commit's images under another tag: they report this commit's
# SHA, not the tag's, so the smoke test fails on its own, as it would for an image pushed under the
# wrong name.
#
# Usage: deploy-check.sh COMPOSE SHA URL
#   COMPOSE  the production stack's compose command, word-split
#   SHA      a commit whose images are on this machine
#   URL      the address the stack answers at
set -eu

compose="$1"
sha="$2"
url="$3"
mislabelled="mislabelled-$sha"
work="$(mktemp -d)"
state_file="$work/deployed-sha"
failures=0

fail() {
  echo "FAIL: $1"
  failures=$((failures + 1))
}

stack() {
  image_sha="$1"
  shift
  # shellcheck disable=SC2086 # COMPOSE is a command line, split on purpose
  IMAGE_SHA="$image_sha" $compose "$@"
}

# The backend's and the frontend's images of one commit; the list compose gives also holds the
# images they depend on, which are not the commit's and must not be retagged or removed. Compose
# lists them in no fixed order, so they are sorted to be compared.
images() {
  stack "$1" config --images backend frontend | grep ":$1\$" | sort
}

# The images of one commit that are on this machine.
on_host() {
  for image in $(images "$1"); do
    if docker image inspect "$image" > /dev/null 2>&1; then
      echo "$image"
    fi
  done
}

# The failing commit's images: this commit's, under another tag.
mislabel() {
  for image in $(images "$sha"); do
    docker tag "$image" "$(echo "$image" | sed "s/:$sha\$/:$mislabelled/")"
  done
}

cleanup() {
  for image in $(on_host "$mislabelled"); do
    docker image rm --force "$image" > /dev/null 2>&1 || true
  done
  rm -rf "$work"
}
trap cleanup EXIT

# Runs deploy.sh, keeping what it printed in $work/out; prints its exit code.
deploy() {
  if sh "$(dirname "$0")/deploy.sh" "$compose" "$1" "$url" "$state_file" > "$work/out" 2>&1; then
    echo 0
  else
    echo $?
  fi
}

expect_printed() {
  grep --quiet --fixed-strings "$1" "$work/out" || {
    fail "$2: deploy.sh did not print '$1'"
    cat "$work/out"
  }
}

expect_state() {
  recorded="$(cat "$state_file" 2> /dev/null || echo none)"
  [ "$recorded" = "$1" ] || fail "$2: the recorded commit is $recorded, expected $1"
}

live_sha() {
  curl --fail --silent "$url/api/health" | sed -n 's/.*"image_sha":"\([^"]*\)".*/\1/p'
}

# The tag each running backend and frontend container was started from: the failing commit's
# images report the good commit's SHA, so only the tag tells them apart.
expect_running() {
  running="$(stack "$1" ps --format '{{.Image}}' backend frontend | sort | tr '\n' ' ')"
  wanted="$(images "$1" | tr '\n' ' ')"
  [ "$running" = "$wanted" ] || fail "$2: the stack runs $running, expected $wanted"
}

mislabel

# A first deploy with nothing to roll back to.
code="$(deploy "$mislabelled")"
[ "$code" != 0 ] || fail "first deploy of a failing commit: exit 0"
expect_printed "there is no previous commit to start; the stack is stopped" "first deploy of a failing commit"
expect_printed "the last 60 log lines of $mislabelled's edge and app:" "first deploy of a failing commit"
# Caddy's own lines, as compose prefixes them, not the line that names its container.
grep --quiet --extended-regexp '^caddy-1 +\| ' "$work/out" || fail "first deploy of a failing commit: no log line of Caddy"
expect_state none "first deploy of a failing commit"
[ -z "$(stack "$sha" ps --quiet --status running)" ] || fail "first deploy of a failing commit: the stack still runs"

# A good commit after one recorded as good. No other good commit has images here, so the failing
# commit's tag stands in for it.
echo "$mislabelled" > "$state_file"
code="$(deploy "$sha")"
[ "$code" = 0 ] || fail "deploy of $sha: exit $code"
expect_printed "$sha is live" "deploy of $sha"
expect_state "$sha" "deploy of $sha"
[ "$(live_sha)" = "$sha" ] || fail "deploy of $sha: the live commit is $(live_sha)"
expect_running "$sha" "deploy of $sha"
[ "$(on_host "$mislabelled")" = "$(images "$mislabelled")" ] || fail "deploy of $sha: the previous commit's images were removed"

# The same commit again: the one before it is no longer the previous one, so its images go.
code="$(deploy "$sha")"
[ "$code" = 0 ] || fail "second deploy of $sha: exit $code"
[ -z "$(on_host "$mislabelled")" ] || fail "second deploy of $sha: an older commit's images are still on the host"
[ "$(on_host "$sha")" = "$(images "$sha")" ] || fail "second deploy of $sha: its own images were removed"

# A failing commit after it.
mislabel
code="$(deploy "$mislabelled")"
[ "$code" != 0 ] || fail "deploy of a failing commit after $sha: exit 0"
expect_printed "rolled back to $sha, which is live" "deploy of a failing commit after $sha"
expect_printed "the last 60 log lines of $mislabelled's edge and app:" "deploy of a failing commit after $sha"
expect_state "$sha" "deploy of a failing commit after $sha"
[ "$(live_sha)" = "$sha" ] || fail "rollback to $sha: the live commit is $(live_sha)"
expect_running "$sha" "rollback to $sha"

if [ "$failures" -gt 0 ]; then
  echo "$failures deploy checks failed"
  exit 1
fi
echo "deploy checks passed"
