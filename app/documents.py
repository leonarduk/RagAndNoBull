"""Convert downloaded documents (HTML, PDF, plain text) to text, using the standard library for HTML."""
from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

SKIP_TAGS = {"script", "style", "noscript", "svg", "template", "nav", "header", "footer", "aside", "form", "button", "head"}
BLOCK_TAGS = {
    "p", "div", "section", "article", "main", "ul", "ol", "li", "dl", "dt", "dd", "table", "thead", "tbody",
    "tr", "blockquote", "pre", "details", "summary", "figure", "figcaption", "br", "hr",
}
HEADINGS = {f"h{level}": level for level in range(1, 7)}


@dataclass(frozen=True)
class ParsedDocument:
    title: str
    text: str


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.all_parts: list[str] = []
        self.main_parts: list[str] = []
        self._skip = 0
        self._main = 0
        self._in_title = False
        self._row_has_cell = False

    def _emit(self, text: str) -> None:
        self.all_parts.append(text)
        if self._main:
            self.main_parts.append(text)

    def _break(self) -> None:
        """Start a new line, unless the text already ends with one (keeps list items adjacent)."""
        for parts in (self.all_parts, self.main_parts if self._main else []):
            if parts and not parts[-1].endswith("\n"):
                parts.append("\n")

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag in SKIP_TAGS and tag != "head":
            self._skip += 1
            return
        if tag == "head":
            self._skip += 1
            return
        if self._skip:
            return
        if tag == "main":
            self._main += 1
        if tag in HEADINGS:
            self._break()
            self._emit("\n" + "#" * HEADINGS[tag] + " ")
        elif tag == "li":
            self._break()
            self._emit("- ")
        elif tag == "tr":
            self._row_has_cell = False
            self._break()
        elif tag in ("td", "th"):
            if self._row_has_cell:
                self._emit(" | ")
            self._row_has_cell = True
        elif tag in BLOCK_TAGS:
            self._break()

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
            return
        if self._skip:
            return
        if tag == "main":
            self._main = max(0, self._main - 1)
        if tag in HEADINGS or tag in BLOCK_TAGS:
            self._break()

    def handle_data(self, data):
        if self._in_title:
            self.title_parts.append(data)
        if self._skip:
            return
        self._emit(data)


def _tidy(text: str) -> str:
    lines = [re.sub(r"[ \t\r\f\v\u00a0]+", " ", line).strip() for line in text.split("\n")]
    out: list[str] = []
    blank = 0
    for line in lines:
        if line:
            out.append(line)
            blank = 0
        else:
            blank += 1
            if blank == 1 and out:
                out.append("")
    return "\n".join(out).strip()


def html_to_text(html: str) -> ParsedDocument:
    """Visible text with headings as '#' lines, list items as '- ', table cells joined by ' | '.

    If the page has a <main> element only its content is kept; otherwise everything outside
    navigation, header, footer and script elements is kept.
    """
    parser = _TextExtractor()
    parser.feed(html)
    parser.close()
    parts = parser.main_parts if "".join(parser.main_parts).strip() else parser.all_parts
    title = _tidy(" ".join(parser.title_parts)).replace("\n", " ")
    return ParsedDocument(title=title, text=_tidy("".join(parts)))


def pdf_to_text(path: str | Path) -> ParsedDocument:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("PDF sources need pypdf: pip install 'ragandnobull[pdf]'") from exc
    reader = PdfReader(str(path))
    pages = [(page.extract_text() or "") for page in reader.pages]
    title = ""
    if reader.metadata and reader.metadata.title:
        title = str(reader.metadata.title)
    return ParsedDocument(title=title, text=_tidy("\n\n".join(pages)))


def read_document(path: str | Path) -> ParsedDocument:
    """Read a downloaded file by extension: .html/.htm, .pdf, or anything else as UTF-8 text."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return pdf_to_text(path)
    raw = path.read_bytes().decode("utf-8", errors="replace")
    if suffix in (".html", ".htm"):
        return html_to_text(raw)
    return ParsedDocument(title="", text=_tidy(raw))
