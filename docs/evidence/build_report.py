"""Builds the project proof report from one Markdown source into PDF and Word.

  docs/evidence/src/project-proof-report.md
    -> docs/evidence/out/project-proof-report.html  (images embedded, guide styling)
    -> docs/evidence/out/project-proof-report.docx  (python-docx: headings, tables, boxes, screenshots)
  The PDF is printed from the HTML by scripts/build-proof-report.sh (Chrome headless).
Needs: pip install markdown python-docx
"""

import base64
import html.parser
import pathlib
import re
import sys

import markdown
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

HERE = pathlib.Path(__file__).parent
SRC = HERE / "src" / "project-proof-report.md"
OUT = HERE / "out"

# Same look as the in-depth guides (docs/guides/build.py).
GUIDES_BUILD = (HERE.parent / "guides" / "build.py").read_text()
CSS = re.search(r'CSS = """(.*?)"""', GUIDES_BUILD, re.S).group(1)
CSS += """
img { max-width: 100%; height: auto; display: block; margin: 6px auto 10px; border: 1px solid var(--line); border-radius: 6px; break-inside: avoid; }
.pagebreak { break-after: page; }
.evidence::before { content: "Evidence"; }
"""

BOXES = {  # class -> (title, border colour, background) for Word
    "simple": ("In simple words", "2457A6", "EEF4FC"),
    "why": ("Security reason", "1F7A4D", "EEF8F2"),
    "story": ("Real-life example (QuickCart)", "6A3FB0", "F5F0FC"),
    "warn": ("Watch out", "A35B00", "FFF6E8"),
    "bug": ("Real bug we caught", "B3261E", "FDEEEE"),
    "glossary": ("Glossary", "5B6573", "F4F6F9"),
}


def render_html(md_text: str) -> str:
    body = markdown.markdown(md_text, extensions=["tables", "fenced_code", "md_in_html", "attr_list"])

    def embed(m):
        path = (SRC.parent / m.group(1)).resolve()
        data = base64.b64encode(path.read_bytes()).decode()
        return f'src="data:image/png;base64,{data}"'

    body = re.sub(r'src="([^"]+\.png)"', embed, body)
    return f'<!doctype html><html><head><meta charset="utf-8"><title>Project Proof Report</title><style>{CSS}</style></head><body>{body}</body></html>'


# ----------------------------------------------------------------------------- Word
def shade(cell_or_par, fill: str) -> None:
    pr = cell_or_par._tc.get_or_add_tcPr() if hasattr(cell_or_par, "_tc") else cell_or_par._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    pr.append(shd)


def left_border(cell, colour: str) -> None:
    tcpr = cell._tc.get_or_add_tcPr()
    borders = OxmlElement("w:tcBorders")
    for side in ("top", "left", "bottom", "right"):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:val"), "single" if side == "left" else "nil")
        el.set(qn("w:sz"), "24")
        el.set(qn("w:color"), colour)
        borders.append(el)
    tcpr.append(borders)


class DocxBuilder(html.parser.HTMLParser):
    """Walks the HTML that markdown produced and writes the matching Word elements."""

    def __init__(self, doc: Document):
        super().__init__(convert_charrefs=True)
        self.doc = doc
        self.container = doc  # where paragraphs go (document or a box cell)
        self.par = None
        self.fmt = {"b": 0, "i": 0, "code": 0}
        self.lists = []
        self.table = None  # list of rows, each a list of cell texts (runs)
        self.cell = None
        self.in_pre = False
        self.box = None
        self.heading = None
        self.sub = False

    # paragraphs -------------------------------------------------------------
    def new_par(self, style=None):
        self.par = self.container.add_paragraph(style=style) if style else self.container.add_paragraph()
        return self.par

    def add_text(self, text: str):
        if self.table is not None and self.cell is not None:
            self.cell.append((text, dict(self.fmt)))
            return
        if self.par is None:
            if not text.strip():
                return
            self.new_par()
        run = self.par.add_run(text)
        run.bold = bool(self.fmt["b"]) or None
        run.italic = bool(self.fmt["i"]) or None
        if self.fmt["code"] or self.in_pre:
            run.font.name = "Consolas"
            run.font.size = Pt(8.5 if self.in_pre else 9)
        if self.sub:
            run.font.color.rgb = RGBColor(0x5B, 0x65, 0x73)

    # tags -------------------------------------------------------------------
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("h1", "h2", "h3"):
            self.par = self.doc.add_heading(level={"h1": 0, "h2": 1, "h3": 2}[tag])
        elif tag == "p":
            if a.get("class") == "sub":
                self.sub = True
            if self.table is None:
                self.new_par()
        elif tag in ("strong", "b"):
            self.fmt["b"] += 1
        elif tag in ("em", "i"):
            self.fmt["i"] += 1
        elif tag == "code":
            self.fmt["code"] += 1
        elif tag == "pre":
            self.in_pre = True
            self.new_par()
            shade(self.par, "F4F6F9")
        elif tag in ("ul", "ol"):
            self.lists.append(tag)
        elif tag == "li":
            self.new_par("List Bullet" if self.lists[-1] == "ul" else "List Number")
        elif tag == "table":
            self.table = []
        elif tag == "tr":
            self.table.append([])
        elif tag in ("td", "th"):
            self.cell = []
            self.table[-1].append((tag, self.cell))
        elif tag == "img":
            self.add_image(a["src"])
        elif tag == "div":
            cls = a.get("class", "")
            if cls == "pagebreak":
                self.doc.add_page_break()
            elif cls in BOXES:
                title, colour, fill = BOXES[cls]
                t = self.doc.add_table(rows=1, cols=1)
                t.alignment = WD_TABLE_ALIGNMENT.CENTER
                c = t.cell(0, 0)
                shade(c, fill)
                left_border(c, colour)
                p = c.paragraphs[0]
                r = p.add_run(title)
                r.bold = True
                r.font.size = Pt(9)
                r.font.color.rgb = RGBColor.from_string(colour)
                self.box = c
                self.container = c
        elif tag == "br" and self.par is not None:
            self.par.add_run().add_break()

    def handle_endtag(self, tag):
        if tag in ("h1", "h2", "h3", "p", "li"):
            self.par = None
            self.sub = False
        elif tag in ("strong", "b"):
            self.fmt["b"] -= 1
        elif tag in ("em", "i"):
            self.fmt["i"] -= 1
        elif tag == "code":
            self.fmt["code"] -= 1
        elif tag == "pre":
            self.in_pre = False
            self.par = None
        elif tag in ("ul", "ol"):
            self.lists.pop()
        elif tag in ("td", "th"):
            self.cell = None
        elif tag == "table":
            self.flush_table()
        elif tag == "div" and self.box is not None:
            self.box = None
            self.container = self.doc
            self.par = None
            self.doc.add_paragraph()

    def handle_data(self, data):
        if self.table is not None and self.cell is None:
            return
        if not self.in_pre:
            data = re.sub(r"\s+", " ", data)
        self.add_text(data)

    # helpers ----------------------------------------------------------------
    def flush_table(self):
        rows = self.table
        self.table = None
        if not rows:
            return
        ncols = max(len(r) for r in rows)
        t = self.container.add_table(rows=len(rows), cols=ncols)
        t.style = "Table Grid"
        for ri, row in enumerate(rows):
            for ci, (kind, runs) in enumerate(row):
                c = t.cell(ri, ci)
                p = c.paragraphs[0]
                for text, fmt in runs:
                    r = p.add_run(text)
                    r.font.size = Pt(8.5)
                    r.bold = kind == "th" or bool(fmt["b"]) or None
                    if fmt["code"]:
                        r.font.name = "Consolas"
                if kind == "th":
                    shade(c, "E8EDF4")
        self.container.add_paragraph()

    def add_image(self, src: str):
        m = re.match(r"data:image/png;base64,(.*)", src)
        if not m:
            return
        tmp = OUT / "_img.png"
        tmp.write_bytes(base64.b64decode(m.group(1)))
        from PIL import Image  # python-docx depends on nothing else; Pillow only for sizing if present
        try:
            w, h = Image.open(tmp).size
        except Exception:  # pragma: no cover
            w, h = (1600, 900)
        width = Cm(17) if w > 700 else Cm(17 * w / 700)
        self.doc.add_picture(str(tmp), width=width)
        tmp.unlink()


def build_docx(html_text: str, path: pathlib.Path):
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    for side in ("left_margin", "right_margin"):
        setattr(sec, side, Cm(2))
    sec.top_margin = sec.bottom_margin = Cm(1.8)
    st = doc.styles["Normal"]
    st.font.name = "Segoe UI"
    st.font.size = Pt(10)
    for name, size in (("Title", 22), ("Heading 1", 15), ("Heading 2", 12)):
        doc.styles[name].font.color.rgb = RGBColor(0x1F, 0x3A, 0x68)
        doc.styles[name].font.size = Pt(size)
    body = re.search(r"<body>(.*)</body>", html_text, re.S).group(1)
    DocxBuilder(doc).feed(body)
    doc.save(path)


def main():
    OUT.mkdir(exist_ok=True)
    html_text = render_html(SRC.read_text())
    (OUT / "project-proof-report.html").write_text(html_text, encoding="utf-8")
    build_docx(html_text, OUT / "project-proof-report.docx")
    print("out/project-proof-report.html")
    print("out/project-proof-report.docx")


if __name__ == "__main__":
    sys.exit(main())
