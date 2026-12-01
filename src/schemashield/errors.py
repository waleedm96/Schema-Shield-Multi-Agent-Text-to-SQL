"""Errors shared across the pipeline and adapters."""


class QueryRejected(Exception):
    """The query failed an execution policy."""


class InvalidSQL(Exception):
    """The query could not be parsed or resolved."""


class SchemaResolutionError(InvalidSQL):
    """A database diagnostic about identifiers or query structure."""


class ExecutionLimit(Exception):
    """The query exceeded the execution budget."""


class ModelError(Exception):
    """The inference endpoint did not return a usable response."""


class BackendError(Exception):
    """The database could not be used."""


class DatabaseQueryError(Exception):
    """The database returned a query error eligible for repair."""
