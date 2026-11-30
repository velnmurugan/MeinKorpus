"""Read existing PDF annotations (Acrobat/Zotero/… highlights and notes) into MeinKorpus, and write
MeinKorpus highlights back into a copy of the PDF as standard annotations.

Coordinates: PDF annotations use points with origin bottom-left; MeinKorpus stores origin top-left.
"""
from __future__ import annotations

import json
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, FloatObject, NameObject, TextStringObject

from meinkorpus.core.db import FACETS, Database

_HEX = {"finding": "#ffe066", "method": "#b2f2bb", "concept": "#a5d8ff", "critique": "#ffb3b3", "relevant": "#d0bfff"}


def _rgb(hexv: str) -> list[float]:
    h = hexv.lstrip("#")
    return [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]


def _hex(rgb) -> str:
    try:
        return "#" + "".join(f"{int(float(c) * 255):02x}" for c in rgb[:3])
    except Exception:
        return "#ffe066"


def read_annotations(pdf: Path) -> list[dict]:
    """[{page, kind, text, comment, color, rects}] from Highlight/Text/Underline/Squiggly/StrikeOut annots."""
    out = []
    try:
        reader = PdfReader(str(pdf))
    except Exception:
        return out
    for pno, page in enumerate(reader.pages):
        annots = page.get("/Annots")
        if not annots:
            continue
        h = float(page.mediabox.height)
        try:
            items = [a.get_object() for a in annots]
        except Exception:
            continue
        for a in items:
            try:
                sub = str(a.get("/Subtype", ""))
                if sub not in ("/Highlight", "/Underline", "/Squiggly", "/StrikeOut", "/Text", "/FreeText"):
                    continue
                contents = str(a.get("/Contents", "") or "")
                color = _hex(a.get("/C", [1, 0.9, 0.4]))
                if sub == "/Text" or sub == "/FreeText":
                    r = [float(x) for x in a.get("/Rect", [0, 0, 0, 0])]
                    x, y = r[0], h - r[3]
                    if not contents.strip():
                        continue
                    out.append({"page": pno, "kind": "note", "text": contents.strip(), "comment": "", "color": color,
                                "rects": [[round(x, 2), round(y, 2), 0, 0]]})
                    continue
                qp = [float(x) for x in a.get("/QuadPoints", [])]
                rects = []
                for i in range(0, len(qp) - 7, 8):
                    xs = qp[i:i + 8:2]
                    ys = qp[i + 1:i + 8:2]
                    x0, x1 = min(xs), max(xs)
                    y0, y1 = h - max(ys), h - min(ys)
                    rects.append([round(x0, 2), round(y0, 2), round(x1 - x0, 2), round(y1 - y0, 2)])
                if not rects:
                    continue
                text = _text_under(page, rects, h)
                out.append({"page": pno, "kind": "highlight", "text": text or contents or "(highlight)", "comment": contents.strip() if text else "",
                            "color": color, "rects": rects})
            except Exception:
                continue
    return out


def _text_under(page, rects: list[list[float]], page_h: float) -> str:
    """Best-effort text extraction inside highlight rectangles using pypdf's visitor."""
    words: list[tuple[float, float, str]] = []

    def visitor(text, cm, tm, font_dict, font_size):
        if not text.strip():
            return
        x, y = tm[4], tm[5]
        words.append((x, page_h - y, text))

    try:
        page.extract_text(visitor_text=visitor)
    except Exception:
        return ""
    picked = []
    for x, y, t in words:
        for rx, ry, rw, rh in rects:
            if rx - 2 <= x <= rx + rw + 2 and ry - 2 <= y <= ry + rh + 4:
                picked.append(t.strip())
                break
    return " ".join(picked)[:1000]


def import_into(db: Database, paper_id: int, pdf: Path, facet_from_color: bool = True) -> int:
    """Import annotations from the PDF into the paper's highlights (skips identical existing ones)."""
    def key_of(page, rects):
        return (page, tuple(tuple(round(float(v), 1) for v in r) for r in rects))
    existing = {key_of(h["page"], h["rects"]) for h in db.highlights_of(paper_id)}
    n = 0
    for a in read_annotations(pdf):
        key = key_of(a["page"], a["rects"])
        if key in existing:
            continue
        facet = ""
        if facet_from_color and a["kind"] == "highlight":
            facet = next((k for k, v in _HEX.items() if _close(v, a["color"])), "")
        db.add_highlight(paper_id, a["page"], a["text"], comment=a["comment"], color=a["color"], kind=a["kind"],
                         rects=a["rects"], facet=facet)
        n += 1
    return n


def _close(a: str, b: str, tol: int = 40) -> bool:
    try:
        return all(abs(int(a[i:i + 2], 16) - int(b[i:i + 2], 16)) <= tol for i in (1, 3, 5))
    except ValueError:
        return False


def export_into(db: Database, paper_id: int, src: Path, dest: Path, author: str = "MeinKorpus") -> int:
    """Write the paper's highlights/notes into a copy of the PDF as standard annotations."""
    reader = PdfReader(str(src))
    writer = PdfWriter()
    writer.append(reader)
    n = 0
    for h in db.highlights_of(paper_id):
        page = writer.pages[h["page"]]
        ph = float(page.mediabox.height)
        color = _rgb(h["color"])
        label = FACETS[h["facet"]][0] if h.get("facet") in FACETS else ""
        contents = (f"[{label}] " if label else "") + (h["comment"] or ("" if h["kind"] == "highlight" else h["text"]))
        if h["kind"] == "highlight" and h["rects"]:
            quads, xs, ys = [], [], []
            for x, y, w, hh in h["rects"]:
                x0, x1, y1, y0 = x, x + w, ph - y, ph - (y + hh)
                quads += [x0, y1, x1, y1, x0, y0, x1, y0]
                xs += [x0, x1]
                ys += [y0, y1]
            annot = {
                NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Highlight"),
                NameObject("/Rect"): ArrayObject([FloatObject(min(xs)), FloatObject(min(ys)), FloatObject(max(xs)), FloatObject(max(ys))]),
                NameObject("/QuadPoints"): ArrayObject([FloatObject(v) for v in quads]),
                NameObject("/C"): ArrayObject([FloatObject(c) for c in color]),
                NameObject("/CA"): FloatObject(0.5), NameObject("/F"): FloatObject(4),
                NameObject("/T"): TextStringObject(author), NameObject("/Contents"): TextStringObject(contents),
            }
        elif h["kind"] == "text" and h["rects"]:
            x, y, w, hh = (list(h["rects"][0]) + [190, 30])[:4]
            w, hh = (w or 190), (hh or 30)
            annot = {
                NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/FreeText"),
                NameObject("/Rect"): ArrayObject([FloatObject(x), FloatObject(ph - y - hh), FloatObject(x + w), FloatObject(ph - y)]),
                NameObject("/DA"): TextStringObject("/Helv 9.5 Tf 0 g"), NameObject("/F"): FloatObject(4),
                NameObject("/C"): ArrayObject([FloatObject(c) for c in color]),
                NameObject("/T"): TextStringObject(author), NameObject("/Contents"): TextStringObject(h["text"]),
            }
        elif h["rects"]:
            x, y = h["rects"][0][0], h["rects"][0][1]
            annot = {
                NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Text"),
                NameObject("/Rect"): ArrayObject([FloatObject(x), FloatObject(ph - y - 20), FloatObject(x + 20), FloatObject(ph - y)]),
                NameObject("/C"): ArrayObject([FloatObject(c) for c in color]), NameObject("/F"): FloatObject(4),
                NameObject("/Name"): NameObject("/Comment"), NameObject("/Open"): __import__("pypdf").generic.BooleanObject(False),
                NameObject("/T"): TextStringObject(author), NameObject("/Contents"): TextStringObject(h["text"] + (f"\n— {h['comment']}" if h["comment"] else "")),
            }
        else:
            continue
        from pypdf.generic import DictionaryObject
        obj = DictionaryObject(annot)
        ref = writer._add_object(obj)
        if "/Annots" in page:
            page[NameObject("/Annots")].append(ref)
        else:
            page[NameObject("/Annots")] = ArrayObject([ref])
        n += 1
    with open(dest, "wb") as fh:
        writer.write(fh)
    return n
