#!/bin/bash
set -e

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
    ALTER USER n8n_user WITH PASSWORD 'changeme_in_prod';
    GRANT ALL PRIVILEGES ON DATABASE n8n_db TO n8n_user;
EOSQL
