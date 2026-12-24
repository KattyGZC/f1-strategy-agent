#!/usr/bin/env sh
# Applies infra/grafana/ to a Grafana stack (ADR 0030): every dashboard of dashboards/, and the
# alerting of alerting/: the email contact point, the notification policy that sends every alert
# to it, and the rule group. Each replaces what the stack holds under the same uid, so what the
# repository holds is what the stack shows; provisioned alerting is locked in Grafana's UI. The
# deploy runs it after a good deploy; grafana-check.sh runs it against a local Grafana.
#
# Usage: GRAFANA_DASHBOARDS_TOKEN=<service account token> ALERT_EMAIL=<address> apply.sh GRAFANA_URL
# The service account is an Editor with the fixed role "Write via Provisioning API"
# (fixed:alerting.provisioning:writer); Editor alone cannot provision alerting.
set -eu

url="${1:?usage: apply.sh GRAFANA_URL}"
: "${GRAFANA_DASHBOARDS_TOKEN:?GRAFANA_DASHBOARDS_TOKEN is not set}"
: "${ALERT_EMAIL:?ALERT_EMAIL is not set}"
here="$(cd "$(dirname "$0")" && pwd)"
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

succeeded() {
  case "$1" in 2??) return 0 ;; *) return 1 ;; esac
}

# Created first, then read when it exists: an Editor reading a folder that does not exist yet is
# answered 403, not 404.
printf '{"uid":"%s","title":"%s"}' "$folder_uid" "$folder_title" > "$work/folder.json"
status="$(api POST /api/folders "$work/folder.json")"
if [ "$status" != 200 ]; then
  status="$(api GET "/api/folders/$folder_uid")"
  [ "$status" = 200 ] || fail "creating or reading the folder $folder_uid" "$status"
fi

for dashboard in "$here"/dashboards/*.json; do
  name="$(basename "$dashboard")"
  { printf '{"folderUid":"%s","overwrite":true,"dashboard":' "$folder_uid"
    cat "$dashboard"
    printf '}'; } > "$work/request.json"
  status="$(api POST /api/dashboards/db "$work/request.json")"
  [ "$status" = 200 ] || fail "applying $name" "$status"
  echo "grafana: applied $name"
done

# The address lives in the production environment, not in this public repository. It is checked
# before sed writes it into the contact point, so no character of it can change the JSON.
case "$ALERT_EMAIL" in
  *@*.* ) ;;
  * ) echo "grafana: ALERT_EMAIL is not an email address" >&2; exit 1 ;;
esac
case "$ALERT_EMAIL" in
  *[!A-Za-z0-9.@_+-]* ) echo "grafana: ALERT_EMAIL has a character an address does not" >&2; exit 1 ;;
esac
sed "s|\${ALERT_EMAIL}|$ALERT_EMAIL|" "$here/alerting/contact-point.json" > "$work/contact-point.json"
contact_uid="$(sed -n 's/^  "uid": "\([^"]*\)".*/\1/p' "$work/contact-point.json")"
status="$(api PUT "/api/v1/provisioning/contact-points/$contact_uid" "$work/contact-point.json")"
if ! succeeded "$status"; then
  status="$(api POST /api/v1/provisioning/contact-points "$work/contact-point.json")"
  succeeded "$status" || fail "applying the contact point $contact_uid" "$status"
fi
echo "grafana: applied the contact point $contact_uid"

status="$(api PUT /api/v1/provisioning/policies "$here/alerting/policies.json")"
succeeded "$status" || fail "applying the notification policy" "$status"
echo "grafana: applied the notification policy"

group="$(sed -n 's/^  "title": "\([^"]*\)".*/\1/p' "$here/alerting/rules.json")"
status="$(api PUT "/api/v1/provisioning/folder/$folder_uid/rule-groups/$group" "$here/alerting/rules.json")"
succeeded "$status" || fail "applying the rule group $group" "$status"
echo "grafana: applied the rule group $group"
