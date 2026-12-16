#!/bin/sh
# Runs once, when the Postgres volume is first created: adds the web app's own database next to the backend's.
set -e
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres <<SQL
SELECT 'CREATE DATABASE fashionverse_web OWNER "$POSTGRES_USER"'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'fashionverse_web')\gexec
SQL
