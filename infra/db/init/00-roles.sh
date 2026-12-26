#!/usr/bin/env bash
# Inicialización del contenedor PostgreSQL:
# - Crea los roles app_owner, app_api y app_worker sin privilegios de superusuario ni BYPASSRLS.
# - Crea la base de integración (POSTGRES_TEST_DB) y asigna app_owner como dueño de ambas bases y de su esquema public.
# - Crea las extensiones vector y unaccent en ambas bases (unaccent requiere superusuario).
# - Otorga CONNECT y USAGE sobre el esquema public.
# Nota: app_worker se crea al final para que el healthcheck confirme que la inicialización terminó por completo.
set -euo pipefail

DB_MAIN="${POSTGRES_DB:-copiloto}"
DB_TEST="${POSTGRES_TEST_DB:-copiloto_test}"
OWNER_PW="${APP_OWNER_PASSWORD:-cambiame_owner}"
API_PW="${APP_API_PASSWORD:-cambiame_api}"
WORKER_PW="${APP_WORKER_PASSWORD:-cambiame_worker}"

psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" \
  --dbname "$DB_MAIN" \
  -v owner_pw="$OWNER_PW" \
  -v api_pw="$API_PW" \
  -v db_main="$DB_MAIN" \
  -v db_test="$DB_TEST" <<'EOSQL'
SELECT format(
  'CREATE ROLE app_owner WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD %L',
  :'owner_pw'
) WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_owner') \gexec

SELECT format(
  'CREATE ROLE app_api WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD %L',
  :'api_pw'
) WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_api') \gexec

SELECT format('ALTER DATABASE %I OWNER TO app_owner', :'db_main') \gexec

SELECT format('CREATE DATABASE %I OWNER app_owner', :'db_test')
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'db_test') \gexec
EOSQL

for TARGET_DB in "$DB_MAIN" "$DB_TEST"; do
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$TARGET_DB" <<'EOSQL'
ALTER SCHEMA public OWNER TO app_owner;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS unaccent;
GRANT USAGE ON SCHEMA public TO app_owner, app_api;
EOSQL
done

psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" \
  --dbname "$DB_MAIN" \
  -v worker_pw="$WORKER_PW" \
  -v db_main="$DB_MAIN" \
  -v db_test="$DB_TEST" <<'EOSQL'
SELECT format(
  'CREATE ROLE app_worker WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD %L',
  :'worker_pw'
) WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_worker') \gexec

SELECT format('GRANT CONNECT ON DATABASE %I TO app_owner, app_api, app_worker', :'db_main') \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO app_owner, app_api, app_worker', :'db_test') \gexec
EOSQL

for TARGET_DB in "$DB_MAIN" "$DB_TEST"; do
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$TARGET_DB" <<'EOSQL'
GRANT USAGE ON SCHEMA public TO app_worker;
EOSQL
done
