"""Geri al / yinele: durumların kendisi değişmez olduğundan yalnızca başvurular saklanır."""
from __future__ import annotations

from typing import Generic, TypeVar

T = TypeVar("T")


class UndoManager(Generic[T]):
    def __init__(self):
        self._undo: list[T] = []
        self._redo: list[T] = []

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def push(self, previous: T) -> None:
        self._undo.append(previous)
        self._redo.clear()

    def undo(self, current: T) -> T:
        self._redo.append(current)
        return self._undo.pop()

    def redo(self, current: T) -> T:
        self._undo.append(current)
        return self._redo.pop()
