-- Runs once, when the db container first creates its data volume (the
-- postgres image runs /docker-entrypoint-initdb.d/*.sql as the superuser).
-- FlowGuard gets its own login that owns its database and nothing else: no
-- superuser rights (which can run shell commands on the db container through
-- COPY ... PROGRAM) and no CREATEDB. UTF8 is required by flowguard.E001.
-- Names and password come from docker-compose.yml, which reads them from .env.
\getenv app_db APP_DB_NAME
\getenv app_user APP_DB_USER
\getenv app_password APP_DB_PASSWORD

CREATE ROLE :"app_user" LOGIN PASSWORD :'app_password';
CREATE DATABASE :"app_db" OWNER :"app_user" ENCODING 'UTF8' TEMPLATE template0;
