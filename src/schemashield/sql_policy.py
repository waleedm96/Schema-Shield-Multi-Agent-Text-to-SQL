"""Parse candidate SQL and require a single read-only query."""
import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError

from .errors import InvalidSQL, QueryRejected


def parse_read_query(sql: str, dialect: str = "sqlite") -> exp.Query:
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
        raise QueryRejected("Provide exactly one read-only SELECT query.")
    statement = statements[0]
    if not isinstance(statement, (exp.Select, exp.SetOperation)) or statement.find(
        exp.DDL, exp.DML, exp.Command, exp.Into, exp.Lock
    ):
        raise QueryRejected("Only read-only SELECT queries are allowed.")
    return statement
