#!/usr/bin/env sh
# Applies every check of infra/grafana/checks/ to Grafana Cloud's Synthetic Monitoring (ADR 0030):
# a check is found by its job, added when the stack has none, and replaced otherwise, so what the
# repository holds is what the probes run. The deploy runs it after a good deploy. Needs curl and
# jq, which GitHub's runners have.
#
# Usage: GRAFANA_SM_TOKEN=<Synthetic Monitoring access token> apply-checks.sh GRAFANA_SM_URL
set -eu

url="${1:?usage: apply-checks.sh GRAFANA_SM_URL}"
: "${GRAFANA_SM_TOKEN:?GRAFANA_SM_TOKEN is not set}"
checks="$(cd "$(dirname "$0")" && pwd)/checks"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# As apply.sh's: the token goes through curl's config on stdin.
api() {
  printf 'header = "Authorization: Bearer %s"\n' "$GRAFANA_SM_TOKEN" \
    | curl --silent --show-error --config - --request "$1" \
      --header "Content-Type: application/json" ${3:+--data-binary "@$3"} \
      --output "$work/response" --write-out '%{http_code}' "$url$2"
}

fail() {
  echo "synthetic monitoring: $1: HTTP $2: $(cat "$work/response")" >&2
  exit 1
}

status="$(api GET /api/v1/check)"
[ "$status" = 200 ] || fail "listing the checks" "$status"
cp "$work/response" "$work/existing.json"

for check in "$checks"/*.json; do
  job="$(jq -r .job "$check")"
  existing="$(jq -c --arg job "$job" '[.[] | select(.job == $job)]' "$work/existing.json")"
  case "$(echo "$existing" | jq length)" in
    0)
      status="$(api POST /api/v1/check "$check")"
      [ "$status" = 200 ] || fail "adding the check $job" "$status"
      echo "synthetic monitoring: added $job"
      ;;
    1)
      echo "$existing" | jq --slurpfile check "$check" '.[0] | {id, tenantId} + $check[0]' \
        > "$work/update.json"
      status="$(api POST "/api/v1/check/$(jq -r .id "$work/update.json")" "$work/update.json")"
      [ "$status" = 200 ] || fail "updating the check $job" "$status"
      echo "synthetic monitoring: updated $job"
      ;;
    *)
      echo "synthetic monitoring: more than one check has the job $job; remove the extra ones" >&2
      exit 1
      ;;
  esac
done
