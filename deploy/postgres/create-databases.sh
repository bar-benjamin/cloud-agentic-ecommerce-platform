#!/bin/sh
# One database and one login per service. A service can't open another service's database.
# Running it again changes nothing, so AWS can use it too.
set -eu

for service in identity catalog ordering payments notifications toolbox assistant; do
  psql -v ON_ERROR_STOP=1 -v service="$service" -v password="$SERVICE_DB_PASSWORD" <<'SQL'
SELECT format('CREATE ROLE %I', :'service')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = :'service') \gexec
ALTER ROLE :"service" LOGIN PASSWORD :'password';
-- Amazon RDS has no superuser, and only a member of a role may give it a database.
GRANT :"service" TO CURRENT_USER;
SELECT format('CREATE DATABASE %I OWNER %I', :'service', :'service')
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = :'service') \gexec
REVOKE CONNECT ON DATABASE :"service" FROM PUBLIC;
SQL
done

# Only an administrator can add an extension. pgvector stores the embeddings.
psql -v ON_ERROR_STOP=1 -d toolbox -c 'CREATE EXTENSION IF NOT EXISTS vector'
