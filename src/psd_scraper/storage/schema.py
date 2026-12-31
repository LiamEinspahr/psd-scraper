"""Numbered schema migrations. Append new ones; never edit one that has shipped."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str


MIGRATIONS: list[Migration] = []
