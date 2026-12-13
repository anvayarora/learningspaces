-- Create the application database and an isolated integration-test database.
-- Run once as the PostgreSQL administrator from inside the VNet, connected to
-- the maintenance database. Roles are created separately, once per server, in
-- 002_create_roles.sql; PostgreSQL roles are server-wide.
--
-- Example connection: host=learning-pg-01.postgres.database.azure.com,
-- dbname=postgres, user=annodeadmin, sslmode=verify-full, sslrootcert=/path/to/ca.pem.
-- Pass psql variables app_db=learnspaces and test_db=learnspaces_test.
--
-- CREATE DATABASE must be issued outside a transaction. The psql gexec
-- command executes only the CREATE statements for databases that do not exist.

\set ON_ERROR_STOP on

SELECT format(
    'CREATE DATABASE %I WITH ENCODING ''UTF8'' TEMPLATE template0 CONNECTION LIMIT 20',
    :'app_db'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'app_db')
\gexec

SELECT format(
    'CREATE DATABASE %I WITH ENCODING ''UTF8'' TEMPLATE template0 CONNECTION LIMIT 5',
    :'test_db'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'test_db')
\gexec

SELECT format('COMMENT ON DATABASE %I IS %L', :'app_db', 'LearnSpaces application database')
\gexec
SELECT format(
    'COMMENT ON DATABASE %I IS %L',
    :'test_db',
    'LearnSpaces integration test database (synthetic data only)'
)
\gexec
