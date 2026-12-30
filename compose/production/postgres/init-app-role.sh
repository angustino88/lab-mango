#!/bin/bash
# First start of the bundled PostgreSQL (docker-compose.prod.yml): create the role the app uses.
# It owns the database, which is enough for all migrations (pg_trgm and btree_gist are trusted extensions), but it is
# no superuser: a superuser can run programs in this container and read its files.
set -o errexit -o nounset -o pipefail

# Values come from the environment, never from arguments, which other processes can see.
psql --no-psqlrc --quiet --set ON_ERROR_STOP=1 --username postgres --dbname postgres <<'SQL'
\getenv app APP_DB_USER
\getenv password POSTGRES_PASSWORD
\getenv db POSTGRES_DB
-- Keep the password out of the server log if a statement fails.
SET log_min_error_statement = panic;
CREATE ROLE :"app" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'password';
ALTER DATABASE :"db" OWNER TO :"app";
-- initdb gave the administrator the same password. Without one it can log in only through the socket in here.
ALTER ROLE postgres PASSWORD NULL;
SQL
