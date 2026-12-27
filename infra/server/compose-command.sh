#!/usr/bin/env sh
# Prints the production stack's compose command for one release (ADR 0026): the server's .env and
# that commit's own compose files. release.sh deploys with it; refresh-deployed.sh runs the sweeps
# with it.
#
# Usage: compose-command.sh APP_DIR SHA
set -eu

release="$1/releases/$2"
echo "docker compose --env-file $1/.env -f $release/infra/compose.yaml -f $release/infra/compose.prod.yaml"
