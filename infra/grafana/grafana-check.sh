#!/usr/bin/env sh
# Runs apply.sh against a throwaway Grafana: every dashboard is accepted, lands in its folder with
# its uid and title, a second run replaces it instead of failing, and a wrong token fails naming
# the status. The queries themselves are checked against the live host's data (phase 7, T12).
#
# Usage: grafana-check.sh
set -eu

here="$(cd "$(dirname "$0")" && pwd)"
image=grafana/grafana:12.4.18
port=13000
url="http://127.0.0.1:$port"
container="grafana-check-$$"
work="$(mktemp -d)"
failures=0
trap 'docker rm --force "$container" > /dev/null 2>&1; rm -rf "$work"' EXIT

fail() {
  echo "FAIL: $1"
  failures=$((failures + 1))
}

docker run --detach --name "$container" --publish "127.0.0.1:$port:3000" "$image" > /dev/null
tries=0
until curl --silent --fail "$url/api/health" > /dev/null; do
  tries=$((tries + 1))
  [ "$tries" -lt 60 ] || { echo "grafana-check: Grafana did not start"; exit 1; }
  sleep 1
done

# An Editor's token, as the stack's service account has.
admin() {
  curl --silent --show-error --user admin:admin --header "Content-Type: application/json" "$@"
}
account_id="$(admin --data '{"name":"check","role":"Editor"}' "$url/api/serviceaccounts" \
  | sed -n 's/.*"id":\([0-9]*\).*/\1/p')"
token="$(admin --data '{"name":"check"}' "$url/api/serviceaccounts/$account_id/tokens" \
  | sed -n 's/.*"key":"\([^"]*\)".*/\1/p')"
[ -n "$token" ] || { echo "grafana-check: no service account token"; exit 1; }

GRAFANA_DASHBOARDS_TOKEN="$token" sh "$here/apply.sh" "$url" > "$work/first" 2>&1 \
  || fail "first apply: $(cat "$work/first")"
GRAFANA_DASHBOARDS_TOKEN="$token" sh "$here/apply.sh" "$url" > "$work/second" 2>&1 \
  || fail "second apply, which replaces: $(cat "$work/second")"

for dashboard in "$here"/dashboards/*.json; do
  uid="$(sed -n 's/^  "uid": "\([^"]*\)".*/\1/p' "$dashboard")"
  title="$(sed -n 's/^  "title": "\([^"]*\)".*/\1/p' "$dashboard")"
  stored="$(admin "$url/api/dashboards/uid/$uid")"
  echo "$stored" | grep --quiet "\"title\":\"$title\"" || fail "$uid: not stored with the title $title"
  echo "$stored" | grep --quiet '"folderUid":"f1-strategy"' || fail "$uid: not in the folder f1-strategy"
done

if GRAFANA_DASHBOARDS_TOKEN=wrong sh "$here/apply.sh" "$url" > "$work/wrong" 2>&1; then
  fail "a wrong token was accepted"
else
  grep --quiet "HTTP 401" "$work/wrong" || fail "a wrong token failed without naming HTTP 401: $(cat "$work/wrong")"
fi

[ "$failures" -eq 0 ] || exit 2
echo "grafana checks passed"
