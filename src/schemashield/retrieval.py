"""Select relevant tables and preserve foreign-key context."""
from __future__ import annotations

import re
from typing import Any

from .contracts import Schema


def schema_text(schema: Schema, names: list[str]) -> str:
    entries = []
    for name in names:
        table = schema[name]
        columns = ", ".join(f"{column} ({kind})" for column, kind in table.columns.items())
        keys = ", ".join(f"{column} -> {target}.{key}" for column, target, key in table.foreign_keys)
        entries.append(f"{name}: {columns}" + (f" | foreign keys: {keys}" if keys else ""))
    return "\n".join(entries)


def tokens(text: str) -> set[str]:
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return {word.removesuffix("s") if len(word) > 3 else word for word in re.findall(r"[a-z0-9]+", spaced.lower())}


class SchemaRetriever:
    def __init__(self, embedding_model: str | None = None, top_k: int = 3):
        if top_k < 1:
            raise ValueError("top_k must be positive")
        self.top_k = top_k
        self.encoder = None
        self.embeddings: dict[tuple[str, ...], Any] = {}
        if embedding_model:
            from sentence_transformers import SentenceTransformer

            self.encoder = SentenceTransformer(embedding_model)

    def select(self, question: str, schema: Schema) -> list[str]:
        names = list(schema)
        if not names:
            return names
        if self.encoder is None:
            words = tokens(question)
            scores = [
                2 * len(words & tokens(name))
                + len(words & tokens(" ".join(schema[name].columns)))
                for name in names
            ]
            if not any(scores):
                return names
        else:
            descriptions = tuple(schema_text(schema, [name]) for name in names)
            if descriptions not in self.embeddings:
                self.embeddings[descriptions] = self.encoder.encode(list(descriptions), normalize_embeddings=True)
            question_vector = self.encoder.encode(question, normalize_embeddings=True)
            scores = self.embeddings[descriptions] @ question_vector

        selected = sorted(names, key=dict(zip(names, scores, strict=True)).__getitem__, reverse=True)[:self.top_k]
        # Include adjacent tables so the prompt retains explicit join paths.
        neighbors = {
            target for name in selected for _, target, _ in schema[name].foreign_keys
        } | {
            name for name, table in schema.items()
            if any(target in selected for _, target, _ in table.foreign_keys)
        }
        return selected + [name for name in names if name in neighbors and name not in selected]
