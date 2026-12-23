import pytest

from app.documents import html_to_text, read_document

PAGE = """<!doctype html><html><head><title>Entry requirements &amp; visas</title>
<style>.x{color:red}</style><script>var secret = 1;</script></head>
<body><header>Site header</header><nav>Menu Home</nav>
<main><h1>Entry requirements</h1><p>You must have <b>3 months</b> left&nbsp;on your passport.</p>
<h2>Luggage</h2><ul><li>Hand bag</li><li>Suitcase</li></ul>
<table><tr><th>Item</th><th>Price</th></tr><tr><td>Extra piece</td><td>&euro;10</td></tr></table>
</main><footer>Cookies</footer></body></html>"""


def test_html_title_and_visible_text():
    doc = html_to_text(PAGE)
    assert doc.title == "Entry requirements & visas"
    assert "# Entry requirements" in doc.text
    assert "You must have 3 months left on your passport." in doc.text


def test_html_drops_scripts_styles_navigation_and_footer():
    text = html_to_text(PAGE).text
    for noise in ("secret", "color:red", "Site header", "Menu Home", "Cookies"):
        assert noise not in text


def test_html_keeps_lists_and_tables_readable():
    text = html_to_text(PAGE).text
    assert "## Luggage" in text
    assert "- Hand bag\n- Suitcase" in text
    assert "Item | Price" in text
    assert "Extra piece | €10" in text


def test_html_without_main_keeps_body_text():
    doc = html_to_text("<html><body><nav>skip</nav><div><p>One</p><p>Two</p></div></body></html>")
    assert doc.text == "One\nTwo"


def test_html_accepts_role_main_and_drops_heading_links():
    page = ("<div>Menu</div><div role='main'><div><h1>venv<a class='headerlink' href='#venv'>\u00b6</a></h1></div><p>Body.</p></div>"
            "<div class='footer'>Last updated today</div>")
    assert html_to_text(page).text == "# venv\nBody."
    nested = "<div role='main'><div><div>one</div></div><p>two</p><div>three</div></div><div>footer</div>"
    assert html_to_text(nested).text == "one\ntwo\nthree"


def test_html_collapses_blank_lines():
    text = html_to_text("<p>a</p><p></p><p></p><p>b</p><br><br><br><p>c</p>").text
    assert "\n\n\n" not in text and text.startswith("a") and text.endswith("c")


def test_html_keeps_markers_with_their_text():
    page = "<main><h1>\n   Spain\n </h1><ul><li>\n <p>First item</p></li><li> <a href='#'>Second</a></li></ul></main>"
    assert html_to_text(page).text == "# Spain\n- First item\n- Second"


def test_html_drops_empty_headings_and_bullets():
    assert html_to_text("<h2> </h2><ul><li></li><li>Kept</li></ul><p>End</p>").text == "- Kept\nEnd"


def test_html_source_line_breaks_are_spaces_except_in_pre():
    assert html_to_text("<p>within the\n     same sentence</p>").text == "within the same sentence"
    assert html_to_text("<pre>one\ntwo</pre>").text == "one\ntwo"


def test_html_keeps_the_indentation_of_code():
    page = ("<p>Run   this:</p><pre><span></span><span>with</span> <span>f:</span>\n    <span>data</span> = 1  \n    \n"
            "\tif data:\n        <span>go</span>()\n</pre><p>  Done.</p>")
    assert html_to_text(page).text == "Run this:\nwith f:\n    data = 1\n\n    if data:\n        go()\nDone."
    assert html_to_text("<ul><li><pre>  one\n    two</pre></li></ul>").text == "-   one\n    two"


def test_html_joins_cells_that_wrap_their_text_in_blocks():
    page = "<table><tr>\n<td><p>Item</p></td>\n<td><p>Price</p></td></tr><tr><td>A</td><td>B</td></tr></table>"
    assert html_to_text(page).text == "Item | Price\nA | B"


def test_html_keeps_rows_apart_when_the_first_cell_is_empty():
    page = "<table><tr><td></td><td>North</td></tr><tr><td></td><td>South</td></tr></table>"
    assert html_to_text(page).text == "| North\n| South"


def test_html_drops_wiki_furniture_but_keeps_what_follows():
    page = (
        "<main><div role='navigation'>x</div><div class='toc'><div>Contents</div><ul><li>1 Get in</li></ul></div>"
        "<h2>Get in</h2><span class='mw-editsection'><span>[</span><a>edit</a><span>]</span></span><p>By train.</p></main>"
    )
    assert html_to_text(page).text == "## Get in\nBy train."


def test_html_title_ignores_svg_titles():
    assert html_to_text("<head><title>Page</title></head><body><svg><title>Open</title></svg>x</body>").title == "Page"


def test_read_document_by_extension(tmp_path):
    (tmp_path / "a.html").write_text(PAGE, encoding="utf-8")
    (tmp_path / "b.txt").write_text("plain   text\n\n\n\nmore", encoding="utf-8")
    assert "Entry requirements" in read_document(tmp_path / "a.html").text
    assert read_document(tmp_path / "b.txt").text == "plain text\n\nmore"


def _tiny_pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def test_pdf_text_extraction(tmp_path):
    pytest.importorskip("pypdf")
    path = tmp_path / "doc.pdf"
    path.write_bytes(_tiny_pdf("Hello PDF world"))
    assert "Hello PDF world" in read_document(path).text
