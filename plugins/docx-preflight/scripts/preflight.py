"""Check a .docx before it leaves your hands.

    python preflight.py FILE.docx [...] [--profile gost-7.32] [--json] [--strict]

Finds what does not show on screen but travels with the file: tracked changes, comments,
hidden and white or tiny text, invisible characters, words that mix Cyrillic and Latin
letters, author and company in the properties, traces of a generating script, broken
cross-references ("Error! Reference source not found."), placeholders left in the text
and fields marked for update. With --profile gost-7.32 it also checks page setup and the
base text format against ГОСТ 7.32-2017 (A4, margins 30/15/20/20 mm, 14 pt Times New
Roman, 1.5 spacing, 1.25 cm indent).

Read-only: the file is never modified. No dependencies beyond Python 3.9.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.parsers import expat

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W,
      "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
      "dc": "http://purl.org/dc/elements/1.1/",
      "ep": "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"}
MAX_PART = 50 * 1024 * 1024
MAX_TOTAL = 300 * 1024 * 1024
SHOW = 5  # examples per finding

TEXT_PARTS = re.compile(r"^word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml$")
INVISIBLE = {0x200B: "zero-width space", 0x200C: "zero-width non-joiner",
             0x200D: "zero-width joiner", 0x200E: "left-to-right mark",
             0x200F: "right-to-left mark", 0x2060: "word joiner", 0xFEFF: "BOM / zero-width no-break",
             0x00AD: "soft hyphen", 0x202A: "bidi embedding", 0x202B: "bidi embedding",
             0x202C: "bidi pop", 0x202D: "bidi override", 0x202E: "bidi override (RLO)",
             0x2061: "invisible operator", 0x2062: "invisible times", 0x2063: "invisible separator"}
BROKEN_REF = re.compile(r"(Ошибка!\s*(Источник ссылки не найден|Закладка не определена|"
                        r"Объект не может быть создан|Не указана последовательность)|"
                        r"Error!\s*(Reference source not found|Bookmark not defined|"
                        r"No sequence specified|Objects cannot be created))", re.I)
PLACEHOLDER = re.compile(r"(\bTODO\b|\bTBD\b|\bFIXME\b|\bXXX+\b|lorem ipsum|\?{3,}|"
                         r"\[\s*(вставить|указать|дописать|заполнить|ссылка|insert|add|todo)[^\]]{0,40}\]|"
                         r"<\s*(вставить|указать|insert)[^>]{0,40}>|\bхх\.хх\.20хх\b)", re.I)
CYR = re.compile(r"[А-Яа-яЁё]")
LAT = re.compile(r"[A-Za-z]")
WORD = re.compile(r"[A-Za-zА-Яа-яЁё0-9]+")
GENERATORS = re.compile(r"python-docx|docx4j|openpyxl|pandoc|Aspose|PHPWord|docx\.js|"
                        r"LibreOffice.*Writer/[\d.]+.*convert|officegen|Google Docs", re.I)


CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


def clean(text):
    """Printable form of document text: control and bidi characters become visible
    codes, so a document cannot drive the terminal or reorder the report."""
    if text is None:
        return None
    return CONTROL.sub(lambda m: f"<U+{ord(m.group()):04X}>", str(text))


def _refuse(*_args):
    raise ValueError("the XML declares a DTD or entities: refusing to parse it")


def safe_xml(data: bytes):
    """Parse with expat first, failing on any DOCTYPE or entity declaration, whatever
    the encoding; only then build the tree."""
    probe = expat.ParserCreate()
    probe.StartDoctypeDeclHandler = _refuse
    probe.EntityDeclHandler = _refuse
    probe.UnparsedEntityDeclHandler = _refuse
    probe.ExternalEntityRefHandler = _refuse
    try:
        probe.Parse(data, True)
    except expat.ExpatError as exc:
        raise ET.ParseError(str(exc)) from None
    return ET.fromstring(data)


def q(tag: str) -> str:
    prefix, name = tag.split(":")
    return f"{{{NS[prefix]}}}{name}"


class Report:
    def __init__(self, path: Path):
        self.path = path
        self.findings = {}

    def add(self, check, level, message, where=None, sample=None):
        f = self.findings.setdefault(check, {"check": check, "level": level, "message": message,
                                             "count": 0, "examples": []})
        f["count"] += 1
        if len(f["examples"]) < SHOW and (where or sample):
            f["examples"].append({"where": clean(where), "text": clean(sample)})

    def as_list(self):
        order = {"error": 0, "warn": 1, "info": 2}
        return sorted(self.findings.values(), key=lambda f: (order[f["level"]], f["check"]))


def load_parts(path: Path) -> dict:
    parts, total = {}, 0
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            if not info.filename.endswith((".xml", ".rels")):
                continue
            total += info.file_size
            if info.file_size > MAX_PART or total > MAX_TOTAL:
                raise ValueError("an XML part is too large to check safely")
            parts[info.filename] = zf.read(info)
    if "word/document.xml" not in parts:
        raise ValueError("not a Word document (no word/document.xml)")
    return parts


def _text(el) -> str:
    out = []
    for node in el.iter():
        if node.tag == q("w:t") or node.tag == q("w:delText"):
            out.append(node.text or "")
        elif node.tag in (q("w:tab"),):
            out.append("\t")
        elif node.tag in (q("w:br"), q("w:cr")):
            out.append("\n")
    return "".join(out)


def _snip(text: str, start: int, end: int, width: int = 40) -> str:
    a, b = max(0, start - width), min(len(text), end + width)
    return ("…" if a else "") + text[a:start] + "⟦" + text[start:end] + "⟧" + text[end:b] + \
        ("…" if b < len(text) else "")


def _val(el, tag, attr="w:val"):
    child = el.find(tag, NS) if el is not None else None
    return None if child is None else child.get(q(attr))


def _on(el, tag) -> bool:
    child = el.find(tag, NS) if el is not None else None
    if child is None:
        return False
    return child.get(q("w:val"), "true").lower() not in ("0", "false", "off")


def style_map(parts) -> dict:
    """styleId -> rPr element, plus '__default__' -> docDefaults rPr."""
    data = parts.get("word/styles.xml")
    out = {}
    if not data:
        return out
    root = safe_xml(data)
    dd = root.find("w:docDefaults/w:rPrDefault/w:rPr", NS)
    if dd is not None:
        out["__default__"] = dd
    out["__ppr_default__"] = root.find("w:docDefaults/w:pPrDefault/w:pPr", NS)
    for st in root.findall("w:style", NS):
        sid = st.get(q("w:styleId"))
        out[sid] = st
        if st.get(q("w:default")) in ("1", "true") and st.get(q("w:type")) == "paragraph":
            out["__normal__"] = st
    return out


def check_text_part(rep: Report, name: str, data: bytes, styles: dict) -> None:
    root = safe_xml(data)
    label = name.split("/")[-1].replace(".xml", "")
    hidden_styles = {sid for sid, st in styles.items() if not sid.startswith("__")
                     and _on(st.find("w:rPr", NS), "w:vanish")}

    for kind, tag in (("insertion", "w:ins"), ("deletion", "w:del"),
                      ("move", "w:moveFrom"), ("move", "w:moveTo")):
        for el in root.iter(q(tag)):
            rep.add("tracked-changes", "error",
                    "tracked changes are still in the file: accept or reject them "
                    "(Review → Accept/Reject all), the reader sees every edit",
                    f"{label}, {kind} by {el.get(q('w:author')) or '?'}", _text(el)[:80])
    for tag in ("w:rPrChange", "w:pPrChange", "w:sectPrChange", "w:tblPrChange"):
        for el in root.iter(q(tag)):
            rep.add("tracked-changes", "error",
                    "tracked changes are still in the file: accept or reject them "
                    "(Review → Accept/Reject all), the reader sees every edit",
                    f"{label}, formatting change by {el.get(q('w:author')) or '?'}")

    for i, p in enumerate(root.iter(q("w:p")), 1):
        ptext = _text(p)
        where = f"{label}, paragraph {i}"
        for r in p.iter(q("w:r")):
            rpr = r.find("w:rPr", NS)
            rtext = _text(r)
            if not rtext.strip():
                continue
            rstyle = _val(rpr, "w:rStyle")
            if _on(rpr, "w:vanish") or _on(rpr, "w:specVanish") or rstyle in hidden_styles:
                rep.add("hidden-text", "error", "hidden text (Font → Hidden): it prints "
                        "nowhere but stays in the file and shows with formatting marks on",
                        where, rtext[:80])
            color = (_val(rpr, "w:color") or "").upper()
            shading = _val(rpr, "w:shd", "w:fill") or ""
            highlight = _val(rpr, "w:highlight")
            if color in ("FFFFFF", "FEFEFE", "FFFFFE") and not highlight and \
                    shading.upper() in ("", "AUTO", "FFFFFF"):
                rep.add("white-text", "error", "white text on a white page: invisible to a "
                        "reader, visible to search and to anyone who selects it",
                        where, rtext[:80])
            size = _val(rpr, "w:sz")
            if size and size.isdigit() and int(size) <= 4:
                rep.add("tiny-text", "error", f"text of {int(size) / 2:g} pt: too small to "
                        "read, it looks hidden on purpose", where, rtext[:80])
        for m in re.finditer("[" + "".join(map(chr, INVISIBLE)) + "]", ptext):
            cp = ord(m.group())
            level = "info" if cp == 0x00AD else "warn"
            rep.add("invisible-chars" if level == "warn" else "soft-hyphens", level,
                    "invisible characters in the text: they break search, copying and "
                    "plagiarism checks" if level == "warn" else
                    "soft hyphens: harmless in Word, but they break search in some tools",
                    where, f"U+{cp:04X} {INVISIBLE[cp]}: " + _snip(ptext, m.start(), m.end(), 20))
        for m in WORD.finditer(ptext):
            w = m.group()
            if CYR.search(w) and LAT.search(w):
                rep.add("mixed-alphabet", "warn", "words mixing Cyrillic and Latin letters "
                        "(homoglyphs like Latin 'a', 'o', 'c' inside a Russian word): search, "
                        "spell-check and anti-plagiarism treat them as different words",
                        where, _snip(ptext, m.start(), m.end(), 20))
        for m in BROKEN_REF.finditer(ptext):
            rep.add("broken-refs", "error", "broken cross-references: update fields (Ctrl+A, "
                    "F9) and fix the ones whose target was deleted",
                    where, _snip(ptext, m.start(), m.end()))
        for m in PLACEHOLDER.finditer(ptext):
            rep.add("placeholders", "warn", "placeholders or notes left in the text",
                    where, _snip(ptext, m.start(), m.end()))
        if "  " in ptext.strip():
            rep.add("double-spaces", "info", "double spaces between words", where)

    for fld in root.iter(q("w:fldChar")):
        if fld.get(q("w:dirty")) in ("1", "true"):
            rep.add("stale-fields", "warn", "fields marked as out of date (table of contents, "
                    "page numbers, references): update them before sending", label)


def check_comments(rep: Report, parts: dict) -> None:
    data = parts.get("word/comments.xml")
    if not data:
        return
    for c in safe_xml(data).findall("w:comment", NS):
        rep.add("comments", "error", "comments are still in the file (Review → Delete all "
                "comments): the reader sees them and their authors",
                f"by {c.get(q('w:author')) or '?'}", _text(c)[:80])


def check_properties(rep: Report, parts: dict) -> None:
    core = parts.get("docProps/core.xml")
    app = parts.get("docProps/app.xml")
    fields = {}
    if core:
        root = safe_xml(core)
        for key, tag in (("author", "dc:creator"), ("last saved by", "cp:lastModifiedBy"),
                         ("title", "dc:title"), ("subject", "dc:subject"),
                         ("description", "dc:description"), ("keywords", "cp:keywords")):
            el = root.find(tag, NS)
            if el is not None and (el.text or "").strip():
                fields[key] = el.text.strip()
    if app:
        root = safe_xml(app)
        for key, tag in (("company", "ep:Company"), ("manager", "ep:Manager"),
                         ("template", "ep:Template"), ("application", "ep:Application"),
                         ("editing minutes", "ep:TotalTime")):
            el = root.find(tag, NS)
            if el is not None and (el.text or "").strip():
                fields[key] = el.text.strip()
    people = {k: v for k, v in fields.items()
              if k in ("author", "last saved by", "company", "manager")}
    if people:
        rep.add("metadata", "warn", "names in the document properties (File → Info → "
                "Inspect Document removes them): check they are the ones you want to send",
                ", ".join(f"{k}: {v}" for k, v in people.items()))
    tmpl = fields.get("template", "")
    if tmpl and tmpl.lower() not in ("normal.dotm", "normal.dot", "normal"):
        rep.add("metadata", "info", "document properties", f"template: {tmpl}")
    blob = " ".join(fields.values())
    m = GENERATORS.search(blob)
    if m:
        rep.add("generator", "warn", "the properties say a script or converter produced "
                "this file", f"{m.group()} ({blob[:120]})")
    if fields.get("editing minutes", "").isdigit() and int(fields["editing minutes"]) <= 1 \
            and "application" in fields:
        rep.add("generator", "info", "total editing time is under a minute: the file was "
                "assembled or converted, not typed", f"TotalTime = {fields['editing minutes']}")
    for name in parts:
        if name.startswith("customXml/") and name.endswith("item1.xml") and b"Sensitivity" in parts[name]:
            rep.add("metadata", "info", "a sensitivity label is attached", name)
    if "word/people.xml" in parts:
        authors = [el.get("{http://schemas.microsoft.com/office/word/2012/wordml}author")
                   for el in safe_xml(parts["word/people.xml"]).iter()]
        authors = [a for a in authors if a]
        if authors:
            rep.add("metadata", "info", "people who commented or edited are listed in "
                    "word/people.xml", ", ".join(authors[:5]))


# ----------------------------------------------------------------- ГОСТ 7.32 profile

MM = 1440 / 25.4  # twips per mm


def check_gost(rep: Report, parts: dict, styles: dict) -> None:
    root = safe_xml(parts["word/document.xml"])
    sects = list(root.iter(q("w:sectPr")))
    for n, sp in enumerate(sects, 1):
        where = f"section {n}"
        pg = sp.find("w:pgSz", NS)
        if pg is not None:
            w, h = int(pg.get(q("w:w"), 0)), int(pg.get(q("w:h"), 0))
            if sorted((w, h)) != sorted((11906, 16838)) and abs(min(w, h) - 11906) > 60:
                rep.add("gost-page", "warn", "page size is not A4", where,
                        f"{w / MM:.0f}×{h / MM:.0f} mm")
            landscape = w > h
        else:
            landscape = False
        mar = sp.find("w:pgMar", NS)
        if mar is None:
            continue
        want = {"left": 30, "right": 15, "top": 20, "bottom": 20}
        if landscape:  # a landscape section keeps the binding edge: top/bottom swap roles
            want = {"left": 20, "right": 20, "top": 30, "bottom": 15}
        got = {k: int(mar.get(q(f"w:{k}"), "0").lstrip("-") or 0) / MM for k in want}
        off = [f"{k} {got[k]:.0f} mm (need {v})" for k, v in want.items() if abs(got[k] - v) > 1]
        if off:
            rep.add("gost-margins", "warn", "margins differ from ГОСТ 7.32 "
                    "(left 30, right 15, top 20, bottom 20 mm)", where, ", ".join(off))

    normal = styles.get("__normal__")
    rpr = normal.find("w:rPr", NS) if normal is not None else None
    dflt = styles.get("__default__")

    def rprop(tag, attr="w:val"):
        return _val(rpr, tag, attr) or _val(dflt, tag, attr)

    font = rprop("w:rFonts", "w:ascii") or rprop("w:rFonts", "w:hAnsi")
    if font and font.lower() != "times new roman":
        rep.add("gost-font", "warn", "the base font (Normal style) is not Times New Roman",
                "styles", font)
    if not font:
        theme = rprop("w:rFonts", "w:asciiTheme")
        rep.add("gost-font", "warn", "the base font comes from the theme (usually Calibri), "
                "not Times New Roman", "styles", theme or "no font set")
    size = rprop("w:sz")
    if size and size.isdigit() and int(size) < 24:
        rep.add("gost-size", "warn", "base text is smaller than 12 pt (ГОСТ 7.32: at least "
                "12, 14 is the usual requirement)", "styles", f"{int(size) / 2:g} pt")
    elif size and size.isdigit() and int(size) != 28:
        rep.add("gost-size", "info", "base text is not 14 pt: check what your institution "
                "requires", "styles", f"{int(size) / 2:g} pt")

    ppr = normal.find("w:pPr", NS) if normal is not None else None
    pdef = styles.get("__ppr_default__")
    spacing = (ppr.find("w:spacing", NS) if ppr is not None else None)
    if spacing is None and pdef is not None:
        spacing = pdef.find("w:spacing", NS)
    line = spacing.get(q("w:line")) if spacing is not None else None
    rule = spacing.get(q("w:lineRule"), "auto") if spacing is not None else "auto"
    if not line or rule != "auto" or abs(int(line) - 360) > 10:
        shown = f"{int(line) / 240:g}" if line and rule == "auto" else f"{line} ({rule})"
        rep.add("gost-spacing", "warn", "line spacing of the Normal style is not 1.5",
                "styles", shown)
    ind = ppr.find("w:ind", NS) if ppr is not None else None
    first = ind.get(q("w:firstLine")) if ind is not None else None
    if not first or abs(int(first) / MM - 12.5) > 1:
        rep.add("gost-indent", "warn", "first-line indent of the Normal style is not 1.25 cm",
                "styles", f"{int(first) / MM / 10:.2f} cm" if first else "none")
    jc = _val(ppr, "w:jc")
    if jc not in ("both", "distribute"):
        rep.add("gost-align", "info", "the Normal style is not justified", "styles", jc or "left")
    # Direct formatting that overrides the font in the body
    fonts = {}
    for rf in root.iter(q("w:rFonts")):
        f = rf.get(q("w:ascii")) or rf.get(q("w:hAnsi"))
        if f:
            fonts[f] = fonts.get(f, 0) + 1
    other = {f: c for f, c in fonts.items() if f.lower() not in ("times new roman", "symbol",
                                                                    "cambria math", "courier new")}
    if other:
        rep.add("gost-font", "info", "other fonts set directly in the text (code listings "
                "excepted, they should be Times New Roman)", "document",
                ", ".join(f"{f} ×{c}" for f, c in sorted(other.items(), key=lambda x: -x[1])[:6]))


def check_file(path: Path, profile) -> Report:
    rep = Report(path)
    try:
        parts = load_parts(path)
    except (zipfile.BadZipFile, ValueError, OSError) as exc:
        rep.add("unreadable", "error", clean(f"cannot read the file: {exc}"))
        return rep
    except ET.ParseError as exc:
        rep.add("unreadable", "error", f"broken XML: {exc}")
        return rep
    try:
        styles = style_map(parts)
        for name in sorted(parts):
            if TEXT_PARTS.match(name):
                check_text_part(rep, name, parts[name], styles)
        check_comments(rep, parts)
        check_properties(rep, parts)
        if any(n.startswith("word/vbaProject") for n in zipfile.ZipFile(path).namelist()):
            rep.add("macros", "error", "the document carries VBA macros: send a .docx "
                    "saved without them")
        if profile == "gost-7.32":
            check_gost(rep, parts, styles)
    except (ET.ParseError, ValueError) as exc:
        rep.add("unreadable", "error", clean(f"cannot read the file: {exc}"))
    return rep


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--profile", choices=["gost-7.32"])
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true", help="exit 1 on warnings too")
    args = ap.parse_args()
    results, bad = [], False
    for name in args.files:
        rep = check_file(Path(name), args.profile)
        findings = rep.as_list()
        results.append({"file": name, "findings": findings})
        bad |= any(f["level"] == "error" or (args.strict and f["level"] == "warn")
                   for f in findings)
    if args.json:
        print(json.dumps(results, indent=2, ensure_ascii=False))
        return 1 if bad else 0
    for res in results:
        print(f"== {res['file']}")
        if not res["findings"]:
            print("   clean")
        for f in res["findings"]:
            print(f"{f['level'].upper():5} {f['check']:16} ×{f['count']:<4} {f['message']}")
            for ex in f["examples"]:
                bits = [b for b in (ex.get("where"), ex.get("text")) if b]
                print("        - " + ": ".join(bits).replace("\n", " ⏎ "))
            if f["count"] > len(f["examples"]) and f["examples"]:
                print(f"        … and {f['count'] - len(f['examples'])} more")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
