# STACK=prod runs the production stack (infra/compose.prod.yaml) on this machine, with images
# built here under the names of this commit; Caddy is then the edge. Its `up` builds them once and
# its one-off runs use them as built, so `make push` publishes the images the stack ran.
STACK ?= local
ifeq ($(STACK),local)
COMPOSE := docker compose --env-file .env -f infra/compose.yaml
RUN_BUILD := --build
EDGE_URL := http://localhost:8080
EDGE_CADDY :=
else ifeq ($(STACK),prod)
export IMAGE_SHA ?= $(shell git rev-parse HEAD)
COMPOSE := docker compose --env-file .env -f infra/compose.yaml -f infra/compose.prod.yaml
RUN_BUILD :=
EDGE_URL := http://localhost
EDGE_CADDY := http://caddy
else
$(error STACK is local or prod, not $(STACK))
endif
OPENAPI_TMP := .openapi-check
# A lint suppression with nothing after its codes: each one must say why, after a dash.
UNEXPLAINED_SUPPRESSION := (\# noqa(: [A-Z0-9, ]+)?|\# type: ignore(\[[^]]*\])?|oxlint-disable[a-z-]*( [a-z/-]+)?|@ts-(ignore|expect-error))[[:space:]]*$$
CLI := $(COMPOSE) run $(RUN_BUILD) --rm backend python -m f1_strategy.adapters.cli
MIGRATE := $(COMPOSE) run $(RUN_BUILD) --rm backend python -m f1_strategy.adapters.migrate
FIRST_SEASON := 2023

.PHONY: install check compose-check alloy-check grafana-check grafana-apply synthetic-apply fast-check backend-static backend-check frontend-static frontend-check mutation edge-check assistant-eval openapi openapi-check format up down push deploy-check release-check logs migrate ingest ingest-telemetry ingest-rules embed transform calibrate refresh rebuild

install:
	cd backend && uv sync --locked
	cd frontend && npm ci

check: backend-check frontend-check openapi-check compose-check release-check alloy-check grafana-check

fast-check: backend-static frontend-static

backend-static:
	if git grep --untracked -nE '$(UNEXPLAINED_SUPPRESSION)' -- backend; then exit 1; fi
	cd backend && uv run ruff check .
	cd backend && uv run ruff format --check .
	cd backend && uv run mypy
	cd backend && uv run lint-imports

backend-check: backend-static
	cd backend && uv run pytest
	cd backend && uv build --quiet

frontend-static:
	if git grep --untracked -nE '$(UNEXPLAINED_SUPPRESSION)' -- frontend/src; then exit 1; fi
	cd frontend && npm run -s lint
	cd frontend && npm run -s format:check
	cd frontend && npm run -s typecheck

frontend-check: frontend-static
	cd frontend && npm run -s test
	cd frontend && npm run -s build

mutation:
	sh infra/mutation.sh "$(CURDIR)/backend"

# The production stack's shape, read from its configuration: no stack runs.
# EDGE_HOST_IP is emptied so the check reads the server's configuration, also in CI.
compose-check:
	EDGE_HOST_IP= IMAGE_SHA=check docker compose --env-file .env.example -f infra/compose.yaml \
		-f infra/compose.prod.yaml --profile observability config --format json \
		| docker run --rm -i ghcr.io/jqlang/jq:1.8.1 -r "$$(cat infra/compose-prod.jq)"

# The Alloy configuration parses and names only arguments its components have (ADR 0030). Git for
# Windows would rewrite the container's paths into its own; the variable stops it, and Linux ignores it.
alloy-check:
	MSYS_NO_PATHCONV=1 docker run --rm -v "$(CURDIR)/infra/alloy:/etc/alloy:ro" grafana/alloy:v1.23.0 \
		validate /etc/alloy/config.alloy

grafana-check:
	sh infra/grafana/grafana-check.sh

# The dashboards and the alerting of infra/grafana/ to the stack at GRAFANA_URL, with the service
# account token in GRAFANA_DASHBOARDS_TOKEN and the alerts' address in ALERT_EMAIL. The deploy runs
# it after a good deploy.
grafana-apply:
	sh infra/grafana/apply.sh "$(GRAFANA_URL)"

# The synthetic checks of infra/grafana/checks/ to Synthetic Monitoring at GRAFANA_SM_URL, with its
# access token in GRAFANA_SM_TOKEN; needs jq. The deploy runs it before the alerting.
synthetic-apply:
	sh infra/grafana/apply-checks.sh "$(GRAFANA_SM_URL)"

edge-check:
	sh infra/edge-check.sh $(EDGE_URL) "$(COMPOSE) logs --no-log-prefix backend" \
		"$(COMPOSE) exec -T frontend nginx -T" \
		"$(COMPOSE) exec -T backend printenv ASSISTANT_ANSWER_TIMEOUT_S" f1-strategy_default \
		"$(EDGE_CADDY)"

# Spends credits: run only when the author asks (phase 6 plan, T15). ONLY=... asks some questions.
assistant-eval:
	cd backend && uv run python -m tests.assistant_eval ask --base-url http://localhost:8080 		--logs-command "docker compose --env-file $(CURDIR)/.env -f $(CURDIR)/infra/compose.yaml logs --no-log-prefix backend" 		--out $(CURDIR)/.assistant-eval $(if $(ONLY),--only $(ONLY))

openapi:
	cd backend && uv run python -m f1_strategy.adapters.http.openapi > ../frontend/openapi.json
	cd frontend && npm run -s openapi

openapi-check:
	rm -rf $(OPENAPI_TMP) && mkdir $(OPENAPI_TMP)
	cd backend && uv run python -m f1_strategy.adapters.http.openapi > ../$(OPENAPI_TMP)/openapi.json
	cd frontend && npx openapi-typescript ../$(OPENAPI_TMP)/openapi.json -o ../$(OPENAPI_TMP)/schema.ts --silent
	diff -u frontend/openapi.json $(OPENAPI_TMP)/openapi.json
	diff -u frontend/src/api/schema.ts $(OPENAPI_TMP)/schema.ts
	rm -rf $(OPENAPI_TMP)

format:
	cd backend && uv run ruff check --fix . && uv run ruff format .
	cd frontend && npm run -s format

up:
	$(COMPOSE) up --build --detach --wait
	$(MIGRATE)

down:
	$(COMPOSE) down

# infra/server/release.sh and refresh-deployed.sh through their endings, with stand-ins for
# deploy.sh, refresh.sh and systemctl, in a Linux container for flock.
release-check:
	MSYS_NO_PATHCONV=1 docker run --rm -v "$(CURDIR)/infra:/infra:ro" debian:bookworm-slim sh /infra/release-check.sh

# deploy.sh's three endings against this machine's production stack: a failed first deploy, a good
# one, and a failed one rolled back (ADR 0026). The deploy itself runs only from GitHub Actions.
deploy-check:
	@test "$(STACK)" = prod || { echo "make deploy-check runs against the production stack: STACK=prod" >&2; exit 1; }
	sh infra/deploy-check.sh "$(COMPOSE)" $(IMAGE_SHA) $(EDGE_URL)

# The backend and frontend images of this commit, to GitHub Container Registry (ADR 0026).
push:
	@test "$(STACK)" = prod || { echo "make push publishes the production images: STACK=prod" >&2; exit 1; }
	$(COMPOSE) push backend frontend

logs:
	$(COMPOSE) logs --follow

migrate:
	$(MIGRATE)

ingest:
	$(if $(YEAR),,$(error YEAR is required, e.g. make ingest YEAR=2024))
	$(CLI) season --year $(YEAR)

ingest-telemetry:
	$(CLI) telemetry $(if $(SESSION),--session-key $(SESSION))

ingest-rules:
	$(if $(YEAR),,$(error YEAR is required, e.g. make ingest-rules YEAR=2024))
	$(CLI) rules --year $(YEAR)

embed:
	$(if $(YEAR),,$(error YEAR is required, e.g. make embed YEAR=2024))
	$(CLI) embed --year $(YEAR)

transform:
	$(if $(YEAR),,$(error YEAR is required, e.g. make transform YEAR=2024))
	$(CLI) transform --year $(YEAR)

calibrate:
	$(if $(YEAR),,$(error YEAR is required, e.g. make calibrate YEAR=2024))
	$(CLI) calibrate --year $(YEAR)

refresh:
	sh infra/refresh.sh "$(CLI)"

# Every season OpenF1 holds; about 20 minutes of ingest per season at the free tier's rate.
rebuild:
	sh infra/refresh.sh "$(CLI)" $(FIRST_SEASON)
