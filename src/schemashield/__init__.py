"""Public interface for the SchemaShield Text-to-SQL pipeline."""

from .contracts import Result
from .pipeline import SchemaShield
from .retrieval import SchemaRetriever

__all__ = ["Result", "SchemaRetriever", "SchemaShield"]
