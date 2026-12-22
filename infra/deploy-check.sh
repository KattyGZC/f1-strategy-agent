#!/usr/bin/env sh
# Runs deploy.sh through its three endings against the production stack on this machine: a first
# deploy that fails its smoke test stops the stack; a good commit goes live and is recorded; a
# later one that fails is replaced by the recorded one. The failing commit is this commit's images
# under another tag: they report this commit's SHA, not the tag's, so the smoke test fails on its
# own, as it would for an image pushed under the wrong name.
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
# images they depend on, which are not the commit's and must not be retagged or removed.
images() {
  stack "$1" config --images backend frontend | grep ":$1\$"
}

cleanup() {
  for image in $(images "$mislabelled"); do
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
  wanted="$(images "$1" | sort | tr '\n' ' ')"
  [ "$running" = "$wanted" ] || fail "$2: the stack runs $running, expected $wanted"
}

# shellcheck disable=SC2046 # image names hold no spaces
set -- $(images "$sha")
for image in "$@"; do
  docker tag "$image" "$(echo "$image" | sed "s/:$sha\$/:$mislabelled/")"
done

# A first deploy with nothing to roll back to.
code="$(deploy "$mislabelled")"
[ "$code" != 0 ] || fail "first deploy of a failing commit: exit 0"
expect_printed "there is no previous commit to start; the stack is stopped" "first deploy of a failing commit"
expect_state none "first deploy of a failing commit"
[ -z "$(stack "$sha" ps --quiet --status running)" ] || fail "first deploy of a failing commit: the stack still runs"

# A good commit.
code="$(deploy "$sha")"
[ "$code" = 0 ] || fail "deploy of $sha: exit $code"
expect_printed "$sha is live" "deploy of $sha"
expect_state "$sha" "deploy of $sha"
[ "$(live_sha)" = "$sha" ] || fail "deploy of $sha: the live commit is $(live_sha)"
expect_running "$sha" "deploy of $sha"

# A failing commit after it.
code="$(deploy "$mislabelled")"
[ "$code" != 0 ] || fail "deploy of a failing commit after $sha: exit 0"
expect_printed "rolled back to $sha, which is live" "deploy of a failing commit after $sha"
expect_state "$sha" "deploy of a failing commit after $sha"
[ "$(live_sha)" = "$sha" ] || fail "rollback to $sha: the live commit is $(live_sha)"
expect_running "$sha" "rollback to $sha"

if [ "$failures" -gt 0 ]; then
  echo "$failures deploy checks failed"
  exit 1
fi
echo "deploy checks passed"
