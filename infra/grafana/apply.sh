#!/usr/bin/env sh
# Applies every dashboard in infra/grafana/dashboards/ to a Grafana stack (ADR 0030), in a folder
# of its own, each replacing the one with its uid: what the repository holds is what the stack
# shows. The deploy runs it after a good deploy; grafana-check.sh runs it against a local Grafana.
#
# Usage: GRAFANA_DASHBOARDS_TOKEN=<service account token> apply.sh GRAFANA_URL
set -eu

url="${1:?usage: apply.sh GRAFANA_URL}"
: "${GRAFANA_DASHBOARDS_TOKEN:?GRAFANA_DASHBOARDS_TOKEN is not set}"
dashboards="$(cd "$(dirname "$0")" && pwd)/dashboards"
folder_uid=f1-strategy
folder_title="F1 Strategy"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# Sends one request and prints its status code; the response is in $work/response. The token goes
# through curl's config on stdin, so it is in no process's arguments.
api() {
  printf 'header = "Authorization: Bearer %s"\n' "$GRAFANA_DASHBOARDS_TOKEN" \
    | curl --silent --show-error --config - --request "$1" \
      --header "Content-Type: application/json" ${3:+--data-binary "@$3"} \
      --output "$work/response" --write-out '%{http_code}' "$url$2"
}

fail() {
  echo "grafana: $1: HTTP $2: $(cat "$work/response")" >&2
  exit 1
}

# Created first, then read when it exists: an Editor reading a folder that does not exist yet is
# answered 403, not 404.
printf '{"uid":"%s","title":"%s"}' "$folder_uid" "$folder_title" > "$work/folder.json"
status="$(api POST /api/folders "$work/folder.json")"
if [ "$status" != 200 ]; then
  status="$(api GET "/api/folders/$folder_uid")"
  [ "$status" = 200 ] || fail "creating or reading the folder $folder_uid" "$status"
fi

for dashboard in "$dashboards"/*.json; do
  name="$(basename "$dashboard")"
  { printf '{"folderUid":"%s","overwrite":true,"dashboard":' "$folder_uid"
    cat "$dashboard"
    printf '}'; } > "$work/request.json"
  status="$(api POST /api/dashboards/db "$work/request.json")"
  [ "$status" = 200 ] || fail "applying $name" "$status"
  echo "grafana: applied $name"
done
