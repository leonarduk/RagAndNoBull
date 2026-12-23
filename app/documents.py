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
# Page furniture inside the content area, by class name (mostly MediaWiki: edit links, contents list, coordinates).
SKIP_CLASSES = {"mw-editsection", "mw-indicators", "mw-indicator", "mw-jump-link", "toc", "geo", "catlinks", "printfooter",
                "headerlink"}  # the last is the "¶" link beside each Sphinx heading
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
CODE_SPACE = "\ue000"  # stands in for a space inside <pre> until _tidy is done, so code keeps its indentation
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
        self._main = 0  # nesting depth inside the main content, and the tag that opened it
        self._main_tag = ""
        self._in_title = False
        self._row_has_cell = False
        self._row_has_text = False
        self._pre = 0
        self._marker = ""  # heading, bullet or cell separator, held back until its text arrives
        self._noise_tag = ""  # element being skipped by class or role, and its nesting depth
        self._noise_depth = 0

    def _targets(self) -> list[list[str]]:
        return [self.all_parts, self.main_parts] if self._main else [self.all_parts]

    def _emit(self, text: str) -> None:
        for parts in self._targets():
            parts.append(text)

    def _break(self) -> None:
        """Start a new line, unless the text already ends with one or a marker is waiting for its text."""
        if self._marker:
            return
        for parts in self._targets():
            if parts and not parts[-1].endswith("\n"):
                parts.append("\n")

    def _next_cell(self) -> None:
        """Join table cells on one line even when each cell wraps its text in a block element."""
        for parts in self._targets():
            while self._row_has_text and parts and not parts[-1].strip():
                parts.pop()
        self._marker = " | "

    def handle_starttag(self, tag, attrs):
        if self._noise_depth:
            if tag == self._noise_tag:
                self._noise_depth += 1
            return
        if tag == "title" and not self.title_parts:  # later <title> elements belong to inline SVGs
            self._in_title = True
        if tag in SKIP_TAGS:
            self._skip += 1
            return
        if self._skip:
            return
        attributes = dict(attrs)
        classes = (attributes.get("class") or "").split()
        is_noise = attributes.get("role") == "navigation" or SKIP_CLASSES.intersection(classes)
        if is_noise and tag not in VOID_TAGS:
            self._noise_tag, self._noise_depth = tag, 1
            return
        if self._main:
            self._main += tag == self._main_tag and tag not in VOID_TAGS
        elif tag == "main" or (attributes.get("role") == "main" and tag not in VOID_TAGS):
            self._main, self._main_tag = 1, tag
        if tag == "pre":
            self._pre += 1
        if tag in HEADINGS:
            self._break()
            self._marker = "\n" + "#" * HEADINGS[tag] + " "
        elif tag == "li":
            self._marker = ""
            self._break()
            self._marker = "- "
        elif tag == "tr":
            self._row_has_cell = self._row_has_text = False
            self._break()
        elif tag in ("td", "th"):
            if self._row_has_cell:
                self._next_cell()
            self._row_has_cell = True
        elif tag in BLOCK_TAGS:
            self._break()

    def handle_endtag(self, tag):
        if self._noise_depth:
            if tag == self._noise_tag:
                self._noise_depth -= 1
            return
        if tag == "title":
            self._in_title = False
        if tag in SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
            return
        if self._skip:
            return
        if tag in ("td", "th") and self._marker == " | ":
            self._emit(self._marker)  # keep the column of an empty cell
            self._marker = ""
        if tag in HEADINGS or tag == "li":
            self._marker = ""  # an empty heading or list item leaves nothing behind
        if self._main and tag == self._main_tag:
            self._main -= 1
        if tag == "pre":
            self._pre = max(0, self._pre - 1)
        if tag in HEADINGS or tag in BLOCK_TAGS:
            self._break()

    def handle_data(self, data):
        if self._in_title:
            self.title_parts.append(data)
        if self._skip or self._noise_depth:
            return
        if not self._pre:
            data = re.sub(r"\s+", " ", data)  # line breaks in the HTML source are not line breaks on the page
        else:
            data = data.expandtabs(4).replace(" ", CODE_SPACE)
        if self._marker:
            data = data.lstrip()
            if not data:
                return
            self._emit(self._marker)
            self._marker = ""
        elif not data.strip() and "\n" not in data and self.all_parts and self.all_parts[-1].endswith("\n"):
            return
        if data.strip():
            self._row_has_text = True
        self._emit(data)


def _tidy(text: str) -> str:
    lines = [re.sub(r"[ \t\r\f\v\u00a0]+", " ", line).strip() for line in text.split("\n")]
    out: list[str] = []
    blank = 0
    for line in lines:
        if line.strip(CODE_SPACE):
            out.append(line.rstrip(CODE_SPACE).replace(CODE_SPACE, " "))
            blank = 0
        else:
            blank += 1
            if blank == 1 and out:
                out.append("")
    return "\n".join(out).strip()


def html_to_text(html: str) -> ParsedDocument:
    """Visible text with headings as '#' lines, list items as '- ', table cells joined by ' | '.
    Preformatted text keeps its spaces, because indentation carries meaning in code.

    If the page has a <main> element, or one with role="main", only its content is kept; otherwise everything outside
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
