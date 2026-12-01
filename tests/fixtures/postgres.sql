BEGIN;

CREATE SCHEMA schemashield_demo;
CREATE TABLE schemashield_demo.teams (
    id integer PRIMARY KEY,
    name text NOT NULL
);
CREATE TABLE schemashield_demo.employees (
    id integer PRIMARY KEY,
    name text NOT NULL,
    team_id integer REFERENCES schemashield_demo.teams (id),
    budget_label text NOT NULL
);
INSERT INTO schemashield_demo.teams VALUES (1, 'Engineering'), (2, 'Research');
INSERT INTO schemashield_demo.employees VALUES
    (1, 'Ana', 1, '20'), (2, 'Lina', 1, '40'), (3, 'Noor', 2, 'N/A');

CREATE SCHEMA schemashield_renamed;
CREATE TABLE schemashield_renamed.teams (
    id integer PRIMARY KEY,
    name text NOT NULL
);
CREATE TABLE schemashield_renamed.employees (
    id integer PRIMARY KEY,
    display_name text NOT NULL,
    team_id integer REFERENCES schemashield_renamed.teams (id),
    budget_label text NOT NULL
);
INSERT INTO schemashield_renamed.teams SELECT * FROM schemashield_demo.teams;
INSERT INTO schemashield_renamed.employees SELECT * FROM schemashield_demo.employees;

COMMIT;
