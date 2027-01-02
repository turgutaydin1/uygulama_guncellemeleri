"""Otomatik kurtarma: kaydedilmemiş işin bir kopyası arada bir kenara yazılır.

Program düzgün kapanırsa kopyalar silinir. Kalmışsa program beklenmedik biçimde kapanmış demektir.
"""
from __future__ import annotations

import json
import os
import shutil
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QLockFile, QObject, QThread, QTimer, Signal

from core.config import data_dir
from core.pdf_document import PdfDocument, pdf_bytes

QUIET = 5000  # son değişiklikten sonra beklenen süre, ms


def folder() -> Path:
    root = data_dir() / "kurtarma"
    root.mkdir(parents=True, exist_ok=True)
    return root


@dataclass(frozen=True)
class Saved:
    """Kapanmadan önce kenara yazılmış iş."""
    data: Path
    title: str
    origin: Optional[Path]
    when: datetime

    def forget(self) -> None:
        for path in (self.data, self.data.with_suffix(".json")):
            path.unlink(missing_ok=True)


def left_behind() -> list[Saved]:
    """Beklenmedik kapanmadan kalan işler. Başka bir PDFPratik penceresinin süren işlerine dokunmaz."""
    found = []
    for session in folder().iterdir():
        if not session.is_dir():
            continue
        lock = QLockFile(str(session / "kilit"))
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            continue  # o pencere hâlâ açık
        lock.unlock()
        for info in session.glob("*.json"):
            try:
                facts = json.loads(info.read_text(encoding="utf-8"))
                data = info.with_suffix(".pdf")
                if data.stat().st_size:
                    found.append(Saved(data, facts["ad"], Path(facts["asil"]) if facts["asil"] else None,
                                       datetime.fromisoformat(facts["zaman"])))
            except (OSError, ValueError, KeyError):
                continue
        if not any(s.data.parent == session for s in found):
            shutil.rmtree(session, ignore_errors=True)
    return sorted(found, key=lambda s: s.when, reverse=True)


class _Writer(QThread):
    done = Signal(int, object)  # belge, yazılan sayfalar

    def __init__(self, jobs, root: Path, parent=None):
        super().__init__(parent)
        self.jobs, self.root = jobs, root

    def run(self) -> None:
        for key, pages, base, ready, facts in self.jobs:
            if self.isInterruptionRequested():
                return
            target = self.root / f"{key}.pdf"
            try:
                data = ready if ready is not None else pdf_bytes(pages, base)
                fresh = target.with_suffix(".yeni")
                fresh.write_bytes(data)
                os.replace(fresh, target)
                target.with_suffix(".json").write_text(json.dumps(facts, ensure_ascii=False), encoding="utf-8")
                self.done.emit(key, pages)
            except Exception:  # disk dolu gibi durumlar kullanıcının işini bölmesin
                continue


class Recovery(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.root = folder() / uuid.uuid4().hex
        self.root.mkdir()
        self._lock = QLockFile(str(self.root / "kilit"))
        self._lock.setStaleLockTime(0)
        self._lock.tryLock(0)
        self._documents: dict[int, PdfDocument] = {}
        self._written: dict[int, tuple] = {}
        self._next = 0
        self._old: list[Saved] = []  # geri getirilen işler; yeni kopyaları yazılınca silinir
        self._writer: Optional[_Writer] = None
        self._timer = QTimer(self, singleShot=True, interval=QUIET)
        self._timer.timeout.connect(self.write)

    def watch(self, document: PdfDocument) -> None:
        self._next += 1
        key = self._next
        self._documents[key] = document
        document.state_changed.connect(self._timer.start)
        if document.dirty:
            self._timer.start()

    def release(self, document: PdfDocument) -> None:
        for key in [k for k, d in self._documents.items() if d is document]:
            del self._documents[key]
            self._drop(key)

    def adopt(self, old: list[Saved]) -> None:
        self._old += old
        self._timer.start()

    def _forget_old(self) -> None:
        for saved in self._old:
            saved.forget()
        self._old.clear()

    def _drop(self, key: int) -> None:
        self._written.pop(key, None)
        for suffix in (".pdf", ".json", ".yeni"):
            (self.root / f"{key}{suffix}").unlink(missing_ok=True)

    def write(self) -> None:
        if self._writer and self._writer.isRunning():
            self._timer.start()
            return
        jobs = []
        for key, d in self._documents.items():
            if not d.dirty:
                self._drop(key)
            elif self._written.get(key) != d.pages:
                origin = d.path or d.preview and d.preview.origin
                facts = {"ad": d.title, "asil": str(origin) if origin else "", "zaman": datetime.now().isoformat()}
                jobs.append((key, d.pages, d.base, d.finished_bytes, facts))
        if jobs:
            self._writer = _Writer(jobs, self.root, self)
            self._writer.done.connect(self._stored)
            self._writer.finished.connect(self._check_old)
            self._writer.start(QThread.Priority.LowPriority)

    def _check_old(self) -> None:
        if all(k in self._written for k, d in self._documents.items() if d.dirty):
            self._forget_old()

    def _stored(self, key: int, pages) -> None:
        if key in self._documents and self._documents[key].dirty:
            self._written[key] = pages
        else:  # yazılırken belge kaydedildi veya kapandı
            self._drop(key)

    def close(self) -> None:
        """Program düzgün kapanıyor: kopyalara gerek kalmadı."""
        self._timer.stop()
        if self._writer:
            self._writer.requestInterruption()
            self._writer.wait()
        self._forget_old()
        self._lock.unlock()
        shutil.rmtree(self.root, ignore_errors=True)
