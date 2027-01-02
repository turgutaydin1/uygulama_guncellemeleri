"""Toplu işlem: aynı işi birçok dosyaya uygular. Asıl dosyalara dokunmaz."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Sequence

from core import security
from core.pdf_document import (OFFICE_EXTS, PDF_EXTS, PasswordRequired, PdfError, Source, atomic_target, load_source,
                               pdf_bytes, unique_path)
from core.lang import T_, keep

JOBS = {
    "compress": (T_("Sıkıştır"), "_sikistirilmis"),
    "encrypt": (T_("Şifrele"), "_sifreli"),
    "pdf": (T_("PDF'e çevir"), ""),
    "docx": (T_("Word'e çevir (.docx)"), ""),
    "xlsx": (T_("Excel'e çevir (.xlsx)"), ""),
    "jpg": (T_("Resme çevir (.jpg)"), ""),
    "png": (T_("Resme çevir (.png)"), ""),
    "stamp": (T_("Filigran / sayfa numarası ekle"), "_damgali"),
}
IMAGE_JOBS = ("jpg", "png")
COMBINED = T_("Birleştirilmiş")


@dataclass(frozen=True)
class Options:
    job: str
    folder: Path
    position: int = 50                                 # sıkıştırma kaydırıcısı
    protection: Optional[security.Protection] = None
    stamp: Optional[object] = None                     # core.stamp.Stamp
    combine: bool = False                              # hepsi sırasıyla tek belge olsun


@dataclass(frozen=True)
class Result:
    path: Path
    ok: bool
    note: str
    output: Optional[Path] = None


def run(paths: Sequence, options: Options, report: Callable, passwords: dict | None = None,
        started: Callable[[int], None] = lambda n: None, finished: Callable[[int, Result], None] = lambda n, r: None
        ) -> list[Result]:
    """Dosyaları sırayla işler. Biri bozuksa ötekiler sürer. Vazgeçilirse InterruptedError yükselir."""
    options.folder.mkdir(parents=True, exist_ok=True)
    if options.combine:
        return _combined(paths, options, report, passwords or {}, started, finished)
    results = []
    for n, path in enumerate(map(Path, paths)):
        report(n, len(paths))
        started(n)
        try:
            result = _one(path, options, report, (passwords or {}).get(str(path)))
        except InterruptedError:
            raise
        except PasswordRequired as exc:
            result = Result(path, False, T_("Parola yanlış") if exc.wrong else T_("Dosya parolalı, atlandı"))
        except PdfError as exc:
            result = Result(path, False, str(exc))
        except Exception as exc:
            result = Result(path, False, T_("Yapılamadı: {0}").format(exc))
        results.append(result)
        finished(n, result)
    return results


def _combined(paths, options: Options, report, passwords, started, finished) -> list[Result]:
    """Dosyaları verilen sırayla tek belgede toplar, işi o belgeye uygular. Açılamayan dosya dışarıda kalır."""
    results, sources, took = [], [], []
    need = security.COPY if options.job in ("docx", "xlsx") else security.MODIFY
    for n, path in enumerate(map(Path, paths)):
        report(n, len(paths))
        started(n)
        try:
            source = load_source(path, passwords.get(str(path)))
            if source.permits(need):
                sources.append(source)
                took.append(n)
                result = Result(path, True, T_("{0} sayfa eklendi").format(source.page_count))
            else:
                result = Result(path, False, T_("Belgeyi koruyan kişi izin vermemiş, eklenmedi"))
        except PasswordRequired:
            result = Result(path, False, T_("Dosya parolalı, eklenmedi"))
        except PdfError as exc:
            result = Result(path, False, str(exc))
        results.append(result)
    if sources:
        pages = [ref for s in sources for ref in s.refs()]
        whole = Source(pdf_bytes(pages, sources[0], security.Protection()), f"{COMBINED}.pdf")
        try:
            made = _apply(Path(f"{COMBINED}.pdf"), whole, options, report)
        except PdfError as exc:
            made = Result(Path(COMBINED), False, str(exc))
        for n in took:
            results[n] = Result(results[n].path, made.ok, results[n].note if made.ok else made.note, made.output)
    for n, result in enumerate(results):
        finished(n, result)
    return results


def _write(path: Path, data: bytes) -> None:
    with atomic_target(path) as tmp:
        Path(tmp).write_bytes(data)


def _size(count: int) -> str:
    return keep(f"{count / 1048576:.1f} MB".replace(".", ",") if count >= 1048576 else f"{max(1, round(count / 1024))} KB")


def _one(path: Path, options: Options, report, password: Optional[str]) -> Result:
    result = _apply(path, load_source(path, password), options, report)
    if options.job == "pdf" and path.suffix.lower() in PDF_EXTS and result.ok:
        result = Result(path, True, T_("Zaten PDF, aynen alındı"), result.output)
    return result


def _apply(path: Path, source: Source, options: Options, report) -> Result:
    job, suffix = options.job, JOBS[options.job][1]
    pages = source.refs()
    if job in ("docx", "xlsx", "jpg", "png"):
        return _export(path, source, options, report)
    if job != "pdf" and not source.permits(security.MODIFY):
        return Result(path, False, T_("Belgeyi koruyan kişi değiştirmeye izin vermemiş, atlandı"))
    target = unique_path(options.folder / f"{path.stem}{suffix}.pdf")
    if job == "pdf":
        _write(target, source.data)
        return Result(path, True, T_("{0} sayfa").format(len(pages)), target)
    if job == "encrypt":
        _write(target, pdf_bytes(pages, source, options.protection))
        return Result(path, True, T_("Şifrelendi"), target)
    if job == "stamp":
        from core.stamp import apply
        _write(target, apply(pages, source, options.stamp, path.stem))
        return Result(path, True, T_("{0} sayfa").format(len(pages)), target)
    from core.compressor import compress
    before = source.data
    keep = source.password if source.protected else None
    data, _ = compress(before, keep, source.protected, options.position, getattr(report, "stopped", lambda: False))
    if len(data) >= len(before):
        _write(target, before)
        return Result(path, True, T_("Zaten küçük ({0}), aynen kopyalandı").format(_size(len(before))), target)
    _write(target, data)
    return Result(path, True, f"{_size(len(before))} → {_size(len(data))}", target)


def _export(path: Path, source: Source, options: Options, report) -> Result:
    from core.exporter import FORMATS, export, image_targets

    if not source.permits(security.COPY):
        return Result(path, False, T_("Belgeyi koruyan kişi kopyalamaya izin vermemiş, atlandı"))
    if path.suffix.lower() in OFFICE_EXTS and options.job in ("docx", "xlsx"):
        return Result(path, False, T_("Bu dönüşüm yalnızca PDF ve resim için, atlandı"))
    target = unique_path(options.folder / f"{path.stem}{FORMATS[options.job][1]}")
    pages = source.refs()

    def step(done: int, total: int) -> None:
        if getattr(report, "stopped", lambda: False)():
            raise InterruptedError
    if options.job in ("jpg", "png") and len(pages) > 1:  # çok sayfalı belgenin resimleri kendi klasörüne
        folder = unique_path(options.folder / path.stem)
        folder.mkdir()
        target = folder / target.name
    note = export(pages, source, target, options.job, step)
    if options.job in ("jpg", "png"):
        return Result(path, True, T_("{0} resim").format(len(pages)), image_targets(target, len(pages))[0])
    return Result(path, True, note or T_("{0} sayfa").format(len(pages)), target)
