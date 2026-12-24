"""What a map or a list is limited to, as every address that can be limited takes it."""

import sqlite3
from dataclasses import dataclass
from typing import Annotated, Literal, Optional, Sequence, Set, Tuple, Union

from fastapi import Depends, Query

from app.services import coded, maps

Stance = Literal["builds_on", "criticizes", "evidence", "comparison", "cites"]


@dataclass
class Codes:
    """The codes of the highlights that count: `?code=a&code=b` is those with one or the other and, with `&match=and`, those with both."""

    code: Annotated[Sequence[str], Query()] = ()
    match: Literal["or", "and"] = "or"

    @property
    def every(self) -> bool:
        return self.match == "and"

    def events(self, conn: sqlite3.Connection, works: Optional[Set[int]] = None) -> Optional[Set[int]]:
        return coded.events(conn, self.code, works, self.every)


@dataclass
class Citations(Codes):
    """Which citations count: those of the codes and, with `reviewed`, only the ones the user has checked; with `stance`, only the ones that take it."""

    reviewed: bool = False
    stance: Union[Stance, Literal[""]] = ""

    def kept(self, conn: sqlite3.Connection) -> Optional[Set[int]]:
        """Those left by what is asked of the citations themselves, whatever the codes."""
        return maps.kept(conn, self.reviewed, self.stance)

    def events(self, conn: sqlite3.Connection, works: Optional[Set[int]] = None) -> Optional[Set[int]]:
        of_codes, kept = super().events(conn, works), self.kept(conn)
        return kept if of_codes is None else of_codes if kept is None else of_codes & kept


@dataclass
class Limits(Citations):
    current: int = 0
    collection: str = ""
    year_from: int = 0
    year_to: int = 0

    def works(self, conn: sqlite3.Connection) -> Optional[Set[int]]:
        return maps.scope(conn, self.current, self.collection, self.year_from, self.year_to)

    def inside(self, by: str) -> str:
        """The collection or the current chosen, for what is divided by those right under it."""
        return self.collection if by == "collection" else str(self.current or "") if by == "current" else ""

    def of(self, conn: sqlite3.Connection) -> Tuple[Optional[Set[int]], Optional[Set[int]]]:
        """The works, and the citations of them that count."""
        works = self.works(conn)
        return works, self.events(conn, works)


Coded = Annotated[Codes, Depends()]
Counted = Annotated[Citations, Depends()]
Scope = Annotated[Limits, Depends()]
