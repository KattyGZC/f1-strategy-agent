#!/usr/bin/env sh
# Reads the rules first: each condition names a query of its rule, each query a data source the
# stack has, every PromQL parses and so does every LogQL; Grafana's API stores a rule that breaks
# any of these.
# Then runs apply.sh against a throwaway Grafana: every dashboard is accepted and lands in its folder
# with its uid and title; the contact point carries the address it was given, the notification
# policy sends to it, and every rule of the group is stored; a second run replaces everything
# instead of failing; a wrong token fails naming the status, and so does an address that is not
# one. The queries themselves are checked against the live host's data (phase 7, T12 and T13).
#
# Usage: grafana-check.sh
set -eu

here="$(cd "$(dirname "$0")" && pwd)"
image=grafana/grafana:12.4.18
jq_image=ghcr.io/jqlang/jq:1.8.1
prometheus_image=prom/prometheus:v3.17.0
loki_image=grafana/loki:3.6.24
port=13000
loki_port=13100
url="http://127.0.0.1:$port"
loki_url="http://127.0.0.1:$loki_port"
container="grafana-check-$$"
loki_container="loki-check-$$"
work="$(mktemp -d)"
failures=0
trap 'docker rm --force "$container" "$loki_container" > /dev/null 2>&1; rm -rf "$work"' EXIT

fail() {
  echo "FAIL: $1"
  failures=$((failures + 1))
}

# Grafana stores a rule it could never evaluate, so the rules are read before any is applied: the
# condition and data sources by rules.jq, the PromQL by promtool.
rules="$here/alerting/rules.json"
docker run --rm -i "$jq_image" --arg out check -r "$(cat "$here/rules.jq")" < "$rules" > "$work/resolve" 2>&1 \
  || fail "the rules do not resolve: $(cat "$work/resolve")"
docker run --rm -i "$jq_image" --arg out promql "$(cat "$here/rules.jq")" < "$rules" \
  | docker run --rm -i --entrypoint promtool "$prometheus_image" check rules > "$work/promql" 2>&1 \
  || fail "the rules' PromQL does not parse: $(cat "$work/promql")"

# Loki answers a query it cannot parse with 400, and one it can with 200 and no data.
docker run --detach --name "$loki_container" --publish "127.0.0.1:$loki_port:3100" "$loki_image" > /dev/null
tries=0
until curl --silent --fail "$loki_url/ready" > /dev/null; do
  tries=$((tries + 1))
  [ "$tries" -lt 120 ] || { echo "grafana-check: Loki did not start"; exit 1; }
  sleep 1
done
docker run --rm -i "$jq_image" --arg out logql -r "$(cat "$here/rules.jq")" < "$rules" > "$work/logql"
[ -s "$work/logql" ] || fail "no LogQL read from rules.json"
while read -r query; do
  status="$(curl --silent --output "$work/loki" --write-out '%{http_code}' --get \
    --data-urlencode "query=$query" "$loki_url/loki/api/v1/query")"
  [ "$status" = 200 ] || fail "the LogQL $query does not parse: HTTP $status: $(cat "$work/loki")"
done < "$work/logql"

docker run --detach --name "$container" --publish "127.0.0.1:$port:3000" "$image" > /dev/null
tries=0
until curl --silent --fail "$url/api/health" > /dev/null; do
  tries=$((tries + 1))
  [ "$tries" -lt 60 ] || { echo "grafana-check: Grafana did not start"; exit 1; }
  sleep 1
done

# An Editor's token. Grafana OSS lets an Editor provision alerting; Grafana Cloud also needs the
# fixed role "Write via Provisioning API" on the account, which only the live stack can show.
admin() {
  curl --silent --show-error --user admin:admin --header "Content-Type: application/json" "$@"
}
account_id="$(admin --data '{"name":"check","role":"Editor"}' "$url/api/serviceaccounts" \
  | sed -n 's/.*"id":\([0-9]*\).*/\1/p')"
token="$(admin --data '{"name":"check"}' "$url/api/serviceaccounts/$account_id/tokens" \
  | sed -n 's/.*"key":"\([^"]*\)".*/\1/p')"
[ -n "$token" ] || { echo "grafana-check: no service account token"; exit 1; }

# The stack's Prometheus and Loki by their uids, as the rules name them; the provisioning API does
# not check them.
admin --data '{"uid":"grafanacloud-prom","name":"prom","type":"prometheus","access":"proxy","url":"http://127.0.0.1:9"}' \
  "$url/api/datasources" > /dev/null
admin --data '{"uid":"grafanacloud-logs","name":"logs","type":"loki","access":"proxy","url":"http://127.0.0.1:9"}' \
  "$url/api/datasources" > /dev/null
export ALERT_EMAIL=alerts@example.com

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

admin "$url/api/v1/provisioning/contact-points" | grep --quiet '"addresses":"alerts@example.com"' \
  || fail "the contact point does not carry the address"
admin "$url/api/v1/provisioning/policies" | grep --quiet '"receiver":"fanf1 email"' \
  || fail "the notification policy does not send to the contact point"
sed -n 's/^      "uid": "\([^"]*\)".*/\1/p' "$here/alerting/rules.json" > "$work/rules"
while read -r rule; do
  admin "$url/api/v1/provisioning/alert-rules/$rule" | grep --quiet "\"uid\":\"$rule\"" \
    || fail "the rule $rule is not stored"
done < "$work/rules"
[ -s "$work/rules" ] || fail "no rule uid read from rules.json"

if ALERT_EMAIL='a@b.c" ,"x' GRAFANA_DASHBOARDS_TOKEN="$token" sh "$here/apply.sh" "$url" > "$work/address" 2>&1; then
  fail "an address with a quote was accepted"
fi

if GRAFANA_DASHBOARDS_TOKEN=wrong sh "$here/apply.sh" "$url" > "$work/wrong" 2>&1; then
  fail "a wrong token was accepted"
else
  grep --quiet "HTTP 401" "$work/wrong" || fail "a wrong token failed without naming HTTP 401: $(cat "$work/wrong")"
fi

[ "$failures" -eq 0 ] || exit 2
echo "grafana checks passed"
