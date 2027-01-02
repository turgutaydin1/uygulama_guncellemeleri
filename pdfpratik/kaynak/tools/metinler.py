"""Programdaki Türkçe metinleri bulur ve çeviri için T_() ile sarar.

Anahtar Türkçe metnin kendisidir: çevirisi olmayan her yerde Türkçe görünür, hiçbir şey bozulmaz.
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDERS = ("core", "ui")
LEAVE = {"lang.py", "selftest.py"}  # dil dosyasının kendisi sarılmaz
IMPORT = "from core.lang import T_\n"
TURKISH = re.compile(r"[çğıöşüÇĞİÖŞÜ]|\b([Vv]e|için|bir|bu|ile|olarak|yok|var|[Ss]ayfa|[Dd]osya|[Bb]elge|[Kk]aydet)\b")
# çevrilmeyecekler: kod, yol, biçim, tek kelimelik anahtarlar
SKIP = re.compile(r"^(https?:|/|\.|[A-Za-z_]+\.[a-z]{2,4}$|%[sd]$)")


def worth(text: str) -> bool:
    """Kullanıcının gördüğü bir yazı mı?"""
    s = text.strip()
    return (len(s) > 2 and TURKISH.search(s) and not SKIP.match(s)
            and not re.fullmatch(r"[\W\d_]+", s) and " " in s or
            len(s) > 2 and TURKISH.search(s) and s[:1].isupper() and not SKIP.match(s))


class Finder(ast.NodeVisitor):
    def __init__(self, source: str):
        self.source, self.found = source, []
        self.skip = set()

    def visit_Module(self, node):
        self._doc(node)
        self.generic_visit(node)

    visit_ClassDef = visit_FunctionDef = visit_AsyncFunctionDef = visit_Module

    def _doc(self, node):
        first = (node.body or [None])[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
            self.skip.add(id(first.value))  # açıklama satırı: çevrilmez

    def visit_Constant(self, node):
        if isinstance(node.value, str) and id(node) not in self.skip and worth(node.value):
            self.found.append(("düz", node, node.value))

    def visit_JoinedStr(self, node):
        template, args = "", []
        for part in node.values:
            if isinstance(part, ast.Constant):
                template += str(part.value).replace("{", "{{").replace("}", "}}")
            else:
                spec = ""
                if part.format_spec is not None:
                    spec = ":" + "".join(p.value for p in part.format_spec.values if isinstance(p, ast.Constant))
                if part.conversion and part.conversion != -1:
                    spec = "!" + chr(part.conversion) + spec
                template += "{%d%s}" % (len(args), spec)
                args.append(ast.get_source_segment(self.source, part.value) or "")
        if worth(re.sub(r"\{\d+[^}]*\}", " ", template)):
            self.found.append(("f", node, template, args))
        for part in node.values:  # iç içe metinler de taransın
            if not isinstance(part, ast.Constant):
                self.generic_visit(part)


def texts_of(path: Path):
    source = path.read_text(encoding="utf8")
    finder = Finder(source)
    finder.visit(ast.parse(source))
    return source, finder.found


def quoted(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t") + '"'


def wrap(path: Path) -> int:
    """Dosyadaki metinleri T_() ile sarar ve kaç metin bulunduğunu döndürür."""
    source, found = texts_of(path)
    return _apply(path, source, found)


def _apply(path: Path, source: str, found: list) -> int:
    # Python satır içindeki yeri harf değil bayt olarak sayar; Türkçe harfler iki bayt tutar
    raw = source.encode("utf8")
    starts = [0]
    for line in raw.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))

    def at(row, col):
        return starts[row - 1] + col
    pieces = []
    for item in sorted(found, key=lambda i: (i[1].lineno, i[1].col_offset)):
        node = item[1]
        a, b = at(node.lineno, node.col_offset), at(node.end_lineno, node.end_col_offset)
        if pieces and a < pieces[-1][1]:
            continue  # içteki metin dıştakinin içinde kaldı: bir kez sarılır
        if item[0] == "düz":
            new = f"T_({quoted(item[2])})"
        else:
            new = f"T_({quoted(item[2])}).format({', '.join(item[3])})"
        pieces.append((a, b, new))
    for a, b, new in reversed(pieces):
        raw = raw[:a] + new.encode("utf8") + raw[b:]
    if pieces:
        source = _with_import(raw.decode("utf8"))
        ast.parse(source)  # bozuk kod yazılmasın
        path.write_text(source, encoding="utf8")
    return len(pieces)


def _with_import(source: str) -> str:
    """T_ import satırını, varsa açıklamadan ve ötekilerden sonra, yoksa başa koyar."""
    if IMPORT.strip() in source:
        return source
    lines = source.splitlines(keepends=True)
    tree = ast.parse(source)
    after = 0
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)) or (
                isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)):
            after = node.end_lineno
        else:
            break
    return "".join(lines[:after]) + IMPORT + "".join(lines[after:])


def collect() -> list[str]:
    out = []
    for folder in FOLDERS:
        for path in sorted((ROOT / folder).rglob("*.py")):
            if path.name in LEAVE:
                continue
            for item in texts_of(path)[1]:
                out.append(item[2])
    return sorted(set(out))




# ---------------------------------------------------------------- ikinci tur: arayüz çağrıları
# Türkçeye özgü harfi olmayan "Ayarlar", "Listeyi Temizle" gibi yazılar ilk turda bulunamaz;
# bunlar kullanıcıya metin gösteren çağrıların içinden yakalanır.
UI_CALLS = {"QLabel", "QCheckBox", "QRadioButton", "QPushButton", "Button", "BigButton", "SideRow", "QLineEdit", "QGroupBox",
            "QAction", "Dialog", "TipLine", "Topic", "setText", "setWindowTitle", "setToolTip", "setPlaceholderText",
            "setTitle", "setAccessibleName", "notify", "ask", "show_error", "addItem", "addTab", "setItemText",
            "QListWidgetItem", "QTreeWidgetItem", "setStatusTip", "setLabelText", "setSuffix", "setPrefix", "__init__"}
NOT_TEXT = {"objectName", "icon", "name", "kind", "key", "mode", "shortcut"}


def _style_names() -> set[str]:
    """Görünüm adları (objectName) çevrilmez: onlar biçim seçicisidir."""
    names = set()
    for folder in FOLDERS:
        for path in (ROOT / folder).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf8"))):
                if not isinstance(node, ast.Call):
                    continue
                for word in node.keywords:
                    if word.arg == "objectName" and isinstance(word.value, ast.Constant):
                        names.add(word.value.value)
                if isinstance(node.func, ast.Name) and node.func.id in ("Button", "BigButton") and len(node.args) > 2:
                    if isinstance(node.args[2], ast.Constant):
                        names.add(node.args[2].value)
                if isinstance(node.func, ast.Attribute) and node.func.attr == "setObjectName" and node.args:
                    if isinstance(node.args[0], ast.Constant):
                        names.add(node.args[0].value)
    return {n for n in names if isinstance(n, str)}


class UiFinder(ast.NodeVisitor):
    """Arayüz çağrılarındaki, henüz sarılmamış metinler."""

    def __init__(self, styles: set[str]):
        self.styles, self.found, self.done = styles, [], set()

    def visit_Call(self, node):
        if isinstance(node.func, ast.Name) and node.func.id == "T_":
            for inner in ast.walk(node):
                self.done.add(id(inner))
            self.generic_visit(node)
            return
        name = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
        if name in UI_CALLS:
            spots = list(node.args[:3]) + [w.value for w in node.keywords if w.arg not in NOT_TEXT]
            if name in ("Button", "BigButton"):
                spots = node.args[:1] + [w.value for w in node.keywords if w.arg not in NOT_TEXT]
            elif name == "SideRow":
                spots = node.args[1:3]
            for arg in spots:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    self.found.append(arg)
        self.generic_visit(node)


def ui_texts(path: Path, styles: set[str]):
    source = path.read_text(encoding="utf8")
    finder = UiFinder(styles)
    finder.visit(ast.parse(source))
    keep = []
    for node in finder.found:
        text = node.value
        if id(node) in finder.done or text.strip() in styles or len(text.strip()) < 2:
            continue
        if not re.search(r"[A-Za-zÇĞİÖŞÜçğıöşü]", text) or re.fullmatch(r"[a-z][a-z0-9_.-]*", text.strip()):
            continue
        keep.append(("düz", node, text))
    return source, keep


def wrap_ui(path: Path, styles: set[str]) -> int:
    source, found = ui_texts(path, styles)
    return _apply(path, source, found)


if __name__ == "__main__":
    if sys.argv[1:2] == ["listele"]:
        found = collect()
        print(len(found), "metin,", sum(len(t) for t in found), "karakter")
    else:
        ikinci = sys.argv[1:2] == ["arayuz"]
        styles = _style_names() if ikinci else set()
        total = 0
        for folder in FOLDERS:
            for path in sorted((ROOT / folder).rglob("*.py")):
                if path.name in LEAVE:
                    continue
                total += wrap_ui(path, styles) if ikinci else wrap(path)
        print(total, "metin sarıldı")


def keys() -> list[str]:
    """Çevrilecek metinlerin kesin listesi: koddaki bütün T_("…") çağrıları."""
    found = set()
    for folder in FOLDERS:
        for path in [*sorted((ROOT / folder).rglob("*.py")), ROOT / "main.py"]:
            for node in ast.walk(ast.parse(path.read_text(encoding="utf8"))):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "T_" and node.args:
                    if isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                        found.add(node.args[0].value)
    return sorted(found)
