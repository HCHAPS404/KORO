"""Buenas respuestas aprobadas, para mostrarle al modelo una parecida. RF-22 las propone.

Viven en pgvector y se cargan al arrancar: en el turno se busca en memoria, sin base de datos.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

import asyncpg
import numpy as np

from koro.contracts import Utterance
from koro.contracts.common import Contract, Language, NonEmpty, Role, Slug
from koro.understanding.classifier import Matrix

MIN_LIKENESS = 0.55
DIMENSIONS = 384
"""Las del modelo de embeddings, igual que en schema.sql."""


class Example(Contract):
    id: UUID
    pack_id: Slug
    role: Role
    language: Language
    leaf: Slug | None = None
    said: NonEmpty
    reply: NonEmpty


@dataclass(frozen=True)
class ExampleLibrary:
    examples: list[Example]
    vectors: Matrix

    @classmethod
    async def load(cls, db: asyncpg.Pool, pack_id: str) -> "ExampleLibrary":
        rows = await db.fetch(
            "select id, pack_id, role, language, leaf, said, reply, embedding::text as vector"
            " from turn_example where approved and pack_id = $1 order by id",
            pack_id,
        )
        examples, vectors = [], []
        for row in rows:
            data = dict(row)
            vectors.append([float(x) for x in data.pop("vector").strip("[]").split(",")])
            examples.append(Example.model_validate(data))
        return cls(examples, np.array(vectors, dtype=np.float64).reshape(-1, DIMENSIONS))

    def pick(
        self, vector: Matrix, role: Role, language: Language, leaf: str | None, most: int = 1
    ) -> list[Utterance]:
        """Lo que se dijo y la buena respuesta, de los casos más parecidos.

        `vector` es el de la frase de quien llama, el mismo que ya calculó la comprensión.
        """
        fits = [
            i
            for i, item in enumerate(self.examples)
            if item.role == role and item.language == language and item.leaf in (None, leaf)
        ]
        if not fits:
            return []
        likeness = self.vectors[fits] @ np.ravel(vector)
        best = [i for i in np.argsort(-likeness)[:most] if likeness[i] >= MIN_LIKENESS]
        return [
            said
            for i in best
            for item in [self.examples[fits[i]]]
            for said in (
                Utterance(speaker="caller", text=item.said, language=language),
                Utterance(speaker="koro", role=role, text=item.reply, language=language),
            )
        ]


async def add_examples(
    db: asyncpg.Pool, examples: Sequence[Example], vectors: Matrix, *, approved: bool = False
) -> None:
    """Guarda propuestas. Sin `approved` no llegan a ninguna llamada."""
    await db.executemany(
        "insert into turn_example (id, pack_id, role, language, leaf, said, reply, embedding,"
        " approved) values ($1, $2, $3, $4, $5, $6, $7, $8::text::vector, $9)"
        " on conflict (id) do update set reply = $7, approved = $9",
        [
            (
                item.id,
                item.pack_id,
                item.role,
                item.language,
                item.leaf,
                item.said,
                item.reply,
                "[" + ",".join(f"{x:.6f}" for x in vector) + "]",
                approved,
            )
            for item, vector in zip(examples, vectors, strict=True)
        ],
    )
