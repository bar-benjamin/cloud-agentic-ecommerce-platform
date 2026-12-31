# Every service's tables in one image. A pod applies its own before it starts.
FROM amacneil/dbmate:2
# Without it, a connection that starts while the database restarts can hang forever.
ENV PGCONNECT_TIMEOUT=5
COPY services/catalog/migrations /migrations/catalog
COPY services/identity/migrations /migrations/identity
COPY services/ordering/migrations /migrations/ordering
COPY services/payments/migrations /migrations/payments
COPY services/notifications/migrations /migrations/notifications
COPY services/toolbox/migrations /migrations/toolbox
