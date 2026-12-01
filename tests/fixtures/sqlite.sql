BEGIN;

CREATE TABLE teams (id INTEGER PRIMARY KEY, name TEXT);
CREATE TABLE employees (
    id INTEGER PRIMARY KEY,
    name TEXT,
    team_id INTEGER REFERENCES teams(id)
);
CREATE TABLE inventory (id INTEGER PRIMARY KEY, quantity INTEGER);
INSERT INTO teams VALUES (1, 'Engineering');
INSERT INTO employees VALUES (1, 'Lina', 1), (2, 'Noor', NULL), (3, 'Ana', 1);

COMMIT;
