"""Parse candidate SQL and require a single read-only query."""
import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError

from .errors import InvalidSQL, QueryRejected


def parse_single_statement(sql: str, dialect: str = "sqlite") -> exp.Expr:
    """Parse exactly one SQL statement of any kind, with no read-only restriction.

    Used only to preview model-generated SQL without running it -- execution still
    goes through parse_read_query, which is the actual read-only gate.
    """
    if not sql.strip():
        raise InvalidSQL("The model returned empty SQL.")
    if len(sql) > 20_000:
        raise QueryRejected("The SQL exceeds the length limit.")
    try:
        statements = [
            statement for statement in sqlglot.parse(sql, read=dialect)
            if statement is not None and not isinstance(statement, exp.Semicolon)
        ]
    except (ParseError, TokenError, RecursionError, ValueError) as exc:
        raise InvalidSQL("SQL parsing failed.") from exc
    if len(statements) != 1:
        raise QueryRejected("Provide exactly one SQL statement.")
    return statements[0]


def is_read_only(statement: exp.Expr) -> bool:
    return isinstance(statement, (exp.Select, exp.SetOperation)) and not statement.find(
        exp.DDL, exp.DML, exp.Command, exp.Into, exp.Lock
    )


def parse_read_query(sql: str, dialect: str = "sqlite") -> exp.Query:
    statement = parse_single_statement(sql, dialect)
    if not is_read_only(statement):
        raise QueryRejected("Only read-only SELECT queries are allowed.")
    assert isinstance(statement, (exp.Select, exp.SetOperation))
    return statement
