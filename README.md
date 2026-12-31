# Cloud Agentic E-Commerce Platform

Five services that sell products together and stay correct when parts of the system fail. An order survives crashes, broker outages and repeated messages without overselling or charging twice.

This branch is stage 1 of 3: the e-commerce platform. Stage 2 adds a shopping agent and stage 3 runs everything on Kubernetes.

The architecture and design decisions are mine. The code was written with AI assistance.

| Layer | Technologies |
| --- | --- |
| APIs | Python 3.13, FastAPI, Pydantic, Uvicorn, HTTPX |
| Data | PostgreSQL with asyncpg and plain SQL, dbmate migrations |
| Messaging | Kafka with aiokafka |
| Quality | uv, ruff, mypy strict, pytest |
| Edge and cache | FastAPI gateway, Redis |
| Delivery | Docker, Docker Compose |

### Architecture
![architecture](images/architecture.png)

### Kafka Topics
The live topics while orders are coming in. Every message type has its own topic. Every service except identity also has five retry topics and one for dead letters.

![kafka](images/kafka.png)

### [Swagger API](docs/openapi.yaml)
The whole API is described in [`docs/openapi.yaml`](docs/openapi.yaml). Paste it into [editor.swagger.io](https://editor.swagger.io) to browse it.

![swagger](images/swagger.png)

### Database Schemas
![database_schemas](images/database_schemas.png)

---

## Overview

An end-to-end e-commerce platform built from five microservices with Python 3.13 and FastAPI, and started with Docker Compose. It covers user accounts, the product catalog, carts, orders, payments and email notifications.

Services call each other over HTTP in two cases only: to fetch the public keys that verify tokens, and to look up a product when it goes into the cart. Everything after checkout travels through Kafka, so a shopper can place an order while the catalog or payments service is down. The order finishes when the service is back.

1. `Gateway` - single entry point for all client traffic, a small FastAPI app; routes each path to its service and limits requests per IP address, with a stricter limit on login and registration
2. `JWT access tokens` - signed by the identity service with a private key (RS256); every service checks them itself with the public key, so a request is never trusted just because it came through the gateway
3. `HTTPX` - HTTP call from ordering to catalog for the current name and price of a product, with a timeout
4. `Kafka` - carries the checkout; commands such as `payments.charge` and events such as `payment.succeeded`, with retry and dead-letter topics
5. `Transactional outbox` - each message is saved in the same transaction as the data it describes, then sent by a background relay
6. `PostgreSQL` - one server with a separate database and login for each of the five services; product attributes are free-form `jsonb`
7. `Redis` - product cache and the request counts behind the limits
8. `Fake providers` - payments always succeed and emails are written to the log; both sit behind an interface, so a real provider can replace them

---

## How checkout works

```mermaid
sequenceDiagram
    actor S as Shopper
    participant O as Ordering
    participant C as Catalog
    participant P as Payments
    S->>O: POST /orders with an idempotency key
    Note over O: One transaction: save the order,<br/>empty the cart, add DeductStock to the outbox
    O-->>S: 202, PENDING
    O->>C: DeductStock
    C->>O: StockDeducted, or StockRejected
    O->>P: ChargePayment
    P->>O: PaymentSucceeded
    Note over O: PAID
    opt Shopper cancels a paid order
        O->>P: RefundPayment
        P->>O: PaymentRefunded
        O->>C: RestoreStock
    end
```

The whole flow is one state machine in [`saga.py`](services/ordering/ordering/saga.py).

| Problem | Solution | Code |
| --- | --- | --- |
| Crash between saving an order and publishing its message | Transactional outbox and a relay using `FOR UPDATE SKIP LOCKED` | [`outbox.py`](libs/shop_common/shop_common/messaging/outbox.py) |
| The same message arrives twice | Every consumer records message ids in the transaction that does the work | [`saga_handlers.py`](services/ordering/ordering/saga_handlers.py) |
| Two buyers want the last item | One conditional `UPDATE` inside a transaction | [`catalog/repository.py`](services/catalog/catalog/repository.py) |
| The shopper clicks twice | Idempotency key with a unique constraint | [`service.py`](services/ordering/ordering/service.py) |
| A message keeps failing | Five retries with growing delays, then a dead-letter topic and a [replay script](scripts/replay_dead_letters.py) | [`broker.py`](libs/shop_common/shop_common/messaging/broker.py) |
| Crash after the provider took the money | The charge is repeated with the same provider idempotency key | [`payments/service.py`](services/payments/payments/service.py) |
| A stolen refresh token | Tokens work once, and reuse ends the whole session | [`identity/service.py`](services/identity/identity/service.py) |

---

### Prerequisites
- Docker Desktop
- [uv](https://docs.astral.sh/uv/)
- `make` and `openssl`, which macOS and most Linux systems already have

### Run

**Step 1 - Create local secrets**

```bash
make setup   # creates .env and a token signing key, installs the tools
```

**Step 2 - Start everything**

```bash
make up
```

This builds the images, creates the databases and tables, starts the services and waits until all of them are healthy. The first build takes a few minutes.

```bash
docker compose ps
```

Kafka topics with their readers and waiting messages (`LAG`):

```bash
docker compose exec kafka /opt/kafka/bin/kafka-consumer-groups.sh \
  --bootstrap-server localhost:9092 --describe --all-groups
```

**Step 3 - Verify**

```bash
# Test 1: Register a user
curl -X POST http://localhost:8080/api/v1/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email": "test@example.com", "password": "a-long-password"}'
```
```json
{
  "id": "01a2c844-2699-7f4e-aa44-76c913c3c533",
  "email": "test@example.com",
  "role": "shopper"
}
```

```bash
# Test 2: Log in
curl -X POST http://localhost:8080/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email": "test@example.com", "password": "a-long-password"}'
```
```json
{
  "access_token": "{{token}}",
  "refresh_token": "{{refresh_token}}",
  "token_type": "bearer",
  "expires_in": 900
}
```

Note: Send the access token as `Authorization: Bearer <token>`. It lasts 15 minutes. After that, swap the refresh token for a new pair at `/api/v1/auth/refresh`.

```bash
# Test 3: Add a product. Only an admin can, so log in with
# FIRST_ADMIN_EMAIL and FIRST_ADMIN_PASSWORD from .env and use that token here.
curl -X POST http://localhost:8080/api/v1/products \
  -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json' \
  -d '{"name": "Trail jacket", "category": "jackets", "price_cents": 12900, "stock": 10, "attributes": {"waterproof": true, "weight_grams": 310}}'

# Test 4: Browse the catalog. No token needed.
curl http://localhost:8080/api/v1/products
```

```bash
# Test 5: Put two in the cart and check out, as the shopper
curl -X PUT http://localhost:8080/api/v1/cart/items/$PRODUCT_ID \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"quantity": 2}'

curl -X POST http://localhost:8080/api/v1/orders \
  -H "Authorization: Bearer $TOKEN" \
  -H "Idempotency-Key: $(uuidgen)"
```
```json
{
  "id": "01a2c844-28e7-73fa-abac-de7c27f237ec",
  "status": "PENDING",
  "status_reason": null,
  "total_cents": 25800,
  "currency": "USD",
  "lines": [
    {
      "product_id": "01a2cbbe-3572-7301-9922-908f737af975",
      "name": "Trail jacket",
      "unit_price_cents": 12900,
      "currency": "USD",
      "quantity": 2,
      "subtotal_cents": 25800
    }
  ],
  "created_at": "2026-12-30T18:43:59.846225Z"
}
```

The answer is `202` with a `PENDING` order. Ask again a moment later and it is `PAID`:

```bash
# Test 6: Follow the order
curl http://localhost:8080/api/v1/orders/$ORDER_ID -H "Authorization: Bearer $TOKEN"
```

**Step 4 - Run the tests**

```bash
make test    # end-to-end tests against the running stack
make check   # lint, format and type checks
make down    # stop everything and keep the data
```

#### Services

| Service | Address | Data | Responsibility |
| --- | --- | --- | --- |
| `gateway` | `localhost:8080` | Redis | Routing, rate limits |
| `identity` | `identity:8000` | PostgreSQL | Registration, login, tokens, public keys |
| `catalog` | `catalog:8000` | PostgreSQL, Redis | Products, search, stock |
| `ordering` | `ordering:8000` | PostgreSQL | Carts, orders, checkout saga |
| `payments` | `payments:8000` | PostgreSQL | Charges, refunds |
| `notifications` | `notifications:8000` | PostgreSQL | Emails about orders |
| `kafka` | `localhost:9092` | | Messages |

Only the `localhost` addresses are reachable from your computer. The rest exist only inside the Compose network.

Every service, the gateway included, is its own package in one uv workspace, with its own dependencies. Token checks, messaging, errors and logging are shared in [`libs/shop_common`](libs/shop_common). One [`Dockerfile`](Dockerfile) builds all six images.

#### Endpoints

| Endpoint | Who | What |
| --- | --- | --- |
| `POST /api/v1/auth/register`, `/login`, `/refresh`, `/logout` | Anyone | Accounts and tokens |
| `GET /api/v1/products`, `/{id}`, `/{id}/stock` | Anyone | Search and read products |
| `POST`, `PATCH`, `DELETE /api/v1/products` | Admin | Manage products |
| `POST /api/v1/products/{id}/stock-adjustments` | Admin | Add or remove stock |
| `GET /api/v1/cart`, `PUT` and `DELETE /cart/items/{product_id}` | Shopper | Cart |
| `POST /api/v1/orders` with `Idempotency-Key: <uuid>` | Shopper | Check out |
| `GET /api/v1/orders`, `/{id}` and `POST /{id}/cancel` | Shopper | Own orders |
| `GET /api/v1/payments/{order_id}`, `GET /api/v1/notifications` | Shopper | Own payments and emails |

FastAPI answers invalid input with its usual 422 body. Other errors use `application/problem+json`.

#### Code layout

```
libs/shop_common/      messaging, token checks, errors, logging. No business rules.
services/<name>/
  <name>/routes.py       HTTP in and out
  <name>/service.py      use cases and transactions
  <name>/repository.py   SQL queries
  <name>/main.py         wires the parts together
  migrations/            plain SQL, applied by dbmate
services/gateway/      the entry point: routes and rate limits
deploy/                database setup
tests/                 checkout, duplicate messages and access control
```

## Decisions and known limits

- **Stock is deducted when the order is placed.** Unpaid orders are not cancelled automatically, so an order whose payment message ends in the dead-letter topic keeps its stock until someone replays it.
- **Payments are fake and always succeed.** A real provider would implement [`PaymentProvider`](services/payments/payments/provider.py), and the saga would need a path for declined cards.
- **An email can be sent twice** if a service dies right after sending it. Sending and recording can't be one atomic step.
- **A cached product can be stale for up to 60 seconds** in a rare race. Checkout compares the price in the database, so nobody pays an outdated price.
- **Messages have no Kafka key.** Each checkout sends at most one message to each topic, and the saga ignores a message that doesn't fit the current status, so messages can be read in any sequence.
- **Kafka deletes messages after seven days.** A service that is down for longer misses them. Dead letters are kept.
- **Relays and consumers run inside each API process.** That keeps local setup small. Under real load they would be separate deployments, because they scale differently.
- **Local only.** Kafka and Redis have no password. Redis is reachable only inside the Compose network, and Kafka also from your own computer.

#### Future Improvements

- **Shopping assistant**  
  A LangChain agent that searches products and answers questions with sources, using MCP, pgvector and Amazon Bedrock. It can prepare an order, and the shopper has to approve it.

- **Cloud and CI/CD**  
  Kubernetes on AWS, with GitHub Actions for tests, images and releases.

- **Sales reports**  
  A daily Spark job that turns the order events from Kafka into sales reports.

- **Observability**  
  CloudWatch logs and metrics, with alerts on dead letters and unsent messages.

- **Unpaid orders**  
  Cancel an order that stays unpaid for too long and give its stock back.
