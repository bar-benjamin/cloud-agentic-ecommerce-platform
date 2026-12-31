SERVICES := gateway identity catalog ordering payments notifications toolbox assistant archive

.PHONY: setup up down seed test evals report check logs

setup: ## Create local secrets and install the development tools
	./scripts/setup.sh
	uv sync

up: ## Build and start everything
	docker compose up --build --detach --wait

down: ## Stop everything and keep the data
	docker compose down

test: ## Run the tests against the running stack
	uv run pytest

evals: ## Measure the search and the agent against the running stack
	uv run evals/retrieval.py
	uv run evals/agent.py

report: ## Calculate the sales report with Spark and show it
	docker compose run --build --rm report
	docker compose run --rm report /reports/show.py /data/sales

check: ## Lint and type-check
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy libs/shop_common/shop_common $(foreach s,$(SERVICES),services/$(s)/$(s)) scripts

logs: ## Follow the service logs
	docker compose logs --follow $(SERVICES)

seed: ## Add the demo products and reviews
	uv run scripts/seed.py
