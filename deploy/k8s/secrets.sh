#!/bin/sh
# Gives every service a Secret with its own database login: secrets.sh <database host> <sslmode> <key file>
# Reads SERVICE_DB_PASSWORD, POSTGRES_PASSWORD and FIRST_ADMIN_* from the environment.
set -eu
host=$1 sslmode=$2 key=$3

save() { kubectl create secret generic "$@" --dry-run=client --output yaml | kubectl apply -f -; }

for service in catalog ordering payments notifications toolbox assistant; do
  save $service --from-literal=DATABASE_URL="postgres://$service:$SERVICE_DB_PASSWORD@$host:5432/$service?sslmode=$sslmode"
done
save identity \
  --from-literal=DATABASE_URL="postgres://identity:$SERVICE_DB_PASSWORD@$host:5432/identity?sslmode=$sslmode" \
  --from-literal=FIRST_ADMIN_EMAIL="$FIRST_ADMIN_EMAIL" \
  --from-literal=FIRST_ADMIN_PASSWORD="$FIRST_ADMIN_PASSWORD"
save postgres \
  --from-literal=POSTGRES_PASSWORD="$POSTGRES_PASSWORD" \
  --from-literal=SERVICE_DB_PASSWORD="$SERVICE_DB_PASSWORD"
save jwt-key --from-file=jwt_private_key.pem="$key"
