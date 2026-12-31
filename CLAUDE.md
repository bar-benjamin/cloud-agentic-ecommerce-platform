# Working in this repository

## Commands

- `make setup`, then `make up`: start everything. `make seed` adds the demo products.
- `make check`: ruff and mypy strict. Has to pass before every commit.
- `make test`: end-to-end tests against the running stack.
- `uv run pytest tests/test_agent.py`: the agent's rules. Needs no containers and takes seconds.
- `make evals`: measures the search and the agent. Run it after changing the prompt, a tool or the search.
- `make report`: the Spark job, on the events of the running stack.
- `deploy/k8s/local/up.sh v1`: everything on a local Kubernetes cluster.
- `docker compose up --build --detach --wait <service>`: rebuild one service.

## Where things are

- `services/<name>/<name>/`: `routes.py` for HTTP, `service.py` for use cases, `repository.py` for SQL, `main.py` wires them.
- `libs/shop_common`: what services share. No business rules.
- `services/ordering/ordering/saga.py`: the whole checkout. Read it first.
- `services/assistant/assistant/agent.py`: the agent. `actions.py` is the part that may change something.
- `deploy/k8s/base`: Kubernetes, the same for local and AWS. `deploy/aws/stacks`: CloudFormation.

## Rules

- A service touches only its own database. Between services: an HTTP call or a Kafka message.
- Save a message with `outbox.add` in the transaction that changes the data. Never publish directly.
- Every message can arrive twice. A handler records its id with `inbox.is_new` first.
- A tool of the MCP server never changes anything. A change is an action, and the shopper approves it.
- Migrations only go forward. Add a new file, never edit an old one.
- Only add optional fields to a message, because old ones may still be waiting in Kafka.
- Plain English in comments, and only where the code can't say it. No cleverness.
