-- Create all LearnSpaces roles exactly once per PostgreSQL server. PostgreSQL
-- roles are cluster-wide: do not rerun this file for the test database.
-- Run while connected to the maintenance database as the server administrator.
-- SSL is required by the psql connection, for example:
-- psql "host=learning-pg-01.postgres.database.azure.com port=5432 dbname=postgres user=annodeadmin sslmode=verify-full sslrootcert=/path/to/ca.pem" -f deployment/sql/002_create_roles.sql
--
-- The three passwords are entered using psql's hidden, confirmation prompt.
-- Store runtime and migration connection strings in separate mode-600 files.

\set ON_ERROR_STOP on

CREATE ROLE learnspaces_migrator
    LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION
    CONNECTION LIMIT 5;
\password learnspaces_migrator

CREATE ROLE learnspaces_app
    LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION
    CONNECTION LIMIT 15;
\password learnspaces_app

CREATE ROLE learnspaces_test_app
    LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION
    CONNECTION LIMIT 5;
\password learnspaces_test_app

COMMENT ON ROLE learnspaces_migrator IS 'LearnSpaces migration role (DDL in app database only)';
COMMENT ON ROLE learnspaces_app IS 'LearnSpaces runtime role (DML only)';
COMMENT ON ROLE learnspaces_test_app IS 'LearnSpaces isolated integration test role';

-- Remove the default PUBLIC CONNECT and schema access. Runtime has no database
-- or schema ownership and cannot create, alter or drop objects.
REVOKE ALL ON DATABASE learnspaces FROM PUBLIC;
REVOKE ALL ON DATABASE learnspaces FROM learnspaces_test_app;
GRANT CONNECT ON DATABASE learnspaces TO learnspaces_migrator, learnspaces_app;
GRANT CREATE ON DATABASE learnspaces TO learnspaces_migrator;

\connect learnspaces
REVOKE ALL ON SCHEMA public FROM PUBLIC;
-- Temporarily assume the new owner so this works with managed PostgreSQL
-- administrators that cannot assign object ownership to unrelated roles.
GRANT learnspaces_migrator TO CURRENT_USER;
SET ROLE learnspaces_migrator;
CREATE SCHEMA learnspaces AUTHORIZATION learnspaces_migrator;
RESET ROLE;
REVOKE ALL ON SCHEMA learnspaces FROM PUBLIC;
GRANT USAGE ON SCHEMA learnspaces TO learnspaces_app;
ALTER ROLE learnspaces_migrator IN DATABASE learnspaces SET search_path = learnspaces;
ALTER ROLE learnspaces_app IN DATABASE learnspaces SET search_path = learnspaces;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA learnspaces
    TO learnspaces_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA learnspaces TO learnspaces_app;
ALTER DEFAULT PRIVILEGES FOR ROLE learnspaces_migrator IN SCHEMA learnspaces
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO learnspaces_app;
ALTER DEFAULT PRIVILEGES FOR ROLE learnspaces_migrator IN SCHEMA learnspaces
    GRANT USAGE, SELECT ON SEQUENCES TO learnspaces_app;
REVOKE learnspaces_migrator FROM CURRENT_USER;

-- The test login exists server-wide but can connect only to learnspaces_test.
-- It owns only its test schema and therefore can run migrations and truncate
-- disposable data without touching the application database.
\connect postgres
REVOKE ALL ON DATABASE learnspaces_test FROM PUBLIC;
REVOKE ALL ON DATABASE learnspaces_test FROM learnspaces_app, learnspaces_migrator;
GRANT CONNECT ON DATABASE learnspaces_test TO learnspaces_test_app;
GRANT CREATE ON DATABASE learnspaces_test TO learnspaces_test_app;

\connect learnspaces_test
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT learnspaces_test_app TO CURRENT_USER;
SET ROLE learnspaces_test_app;
CREATE SCHEMA learnspaces_test AUTHORIZATION learnspaces_test_app;
RESET ROLE;
REVOKE ALL ON SCHEMA learnspaces_test FROM PUBLIC;
ALTER ROLE learnspaces_test_app IN DATABASE learnspaces_test
    SET search_path = learnspaces_test;
REVOKE learnspaces_test_app FROM CURRENT_USER;

\connect postgres
