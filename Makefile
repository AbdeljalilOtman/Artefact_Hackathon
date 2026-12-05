# BikeOps: the commands people need. `make` lists them. Each one is a thin wrapper over docker compose or uv,
# so the README's raw commands keep working where make isn't installed (Windows).
# Recipe lines start with a TAB (see .editorconfig).

.DEFAULT_GOAL := help
.PHONY: help up down logs status lint test reset

COMPOSE ?= docker compose
DASHBOARD_URL := http://localhost:8501

help: ## List the commands
	@echo "BikeOps commands:"
	@grep -E '^[a-z]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-7s %s\n", $$1, $$2}'

up: ## Build and start the 4 services (creates .env if missing), then print the dashboard URL
	@$(COMPOSE) version >/dev/null 2>&1 || { echo "Docker Compose v2 is required: https://docs.docker.com/compose/install/"; exit 1; }
	@test -f .env || { cp .env.example .env; echo "Created .env from .env.example"; }
	@test -f secrets/gcs-key.json || echo "Note: no secrets/gcs-key.json, so the trip history is skipped. The live board and weather still work."
	$(COMPOSE) up --build -d
	@echo ""
	@echo "Dashboard: $(DASHBOARD_URL) (first publication about 1 minute after start-up)"
	@echo "Then: make status (is the data fresh?) · make logs (follow the services)"

down: ## Stop the services, keep the data
	$(COMPOSE) down

logs: ## Follow the logs of every service, or of one: make logs s=scheduler
	$(COMPOSE) logs -f --tail=50 $(s)

status: ## Services, latest publication, data age, data-health measures
	@$(COMPOSE) ps --format 'table {{.Service}}\t{{.State}}\t{{.Status}}'
	@echo ""
	@$(COMPOSE) exec -T dashboard python -m scripts.status

lint: ## Lint and format check (ruff), as in CI
	uv run ruff check .
	uv run ruff format --check .

test: lint ## Lint, then pytest (dbt models and tests included), as in CI
	uv run pytest $(PYTEST_ARGS)

reset: ## Stop everything and delete all data (the bikeops-data volume) after confirmation
	@if [ "$(CONFIRM)" != "yes" ]; then \
	    printf "Delete the bikeops-data volume: every live snapshot and the 1.5 GB trip download? [y/N] "; \
	    read answer; [ "$$answer" = "y" ] || { echo "Nothing deleted."; exit 1; }; \
	fi
	$(COMPOSE) down -v
	@echo "Data deleted. make up starts again from scratch (trips are downloaded again, about 6 minutes)."
