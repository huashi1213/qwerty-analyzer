import tempfile
import unittest
from pathlib import Path

from qwerty.report import markdown_to_html, md_table


class MarkdownToHtmlTest(unittest.TestCase):
    def test_headings_paragraphs_and_escaping(self):
        md = "# Title\n\nSome **bold** text with `<script>alert(1)</script>` and `code`.\n"
        html = markdown_to_html(md)
        self.assertIn("<h1>Title</h1>", html)
        self.assertIn("<strong>bold</strong>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("<code>&lt;script&gt;alert(1)&lt;/script&gt;</code>", html)

    def test_table_and_lists(self):
        md = md_table(["名称", "值"], [["a|b", 1], ["c", 2]]) + "\n\n- one\n- two\n\n1. first\n2. second\n"
        html = markdown_to_html(md)
        self.assertIn("<table><thead><tr><th>名称</th><th>值</th></tr></thead>", html)
        self.assertIn("<td>a|b</td>", html)
        self.assertIn("<ul><li>one</li><li>two</li></ul>", html)
        self.assertIn("<ol><li>first</li><li>second</li></ol>", html)

    def test_code_fence_and_blockquote(self):
        md = "```python\nif a < b:\n    print('hi')\n```\n\n> note <b>\n"
        html = markdown_to_html(md)
        self.assertIn("<pre><code>if a &lt; b:", html)
        self.assertIn("<blockquote>note &lt;b&gt;</blockquote>", html)

    def test_local_image_is_embedded_as_data_uri(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "assets").mkdir()
            (base / "assets" / "pic.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
            html = markdown_to_html("![图 1 示例](assets/pic.png)\n", base_dir=base)
            self.assertIn("data:image/png;base64,", html)
            self.assertIn("<figcaption>图 1 示例</figcaption>", html)
            self.assertNotIn('src="assets/pic.png"', html)

    def test_missing_image_keeps_relative_src(self):
        html = markdown_to_html("![缺图](assets/none.png)\n")
        self.assertIn('src="assets/none.png"', html)

    def test_empty_document(self):
        html = markdown_to_html("")
        self.assertIn("<!DOCTYPE html>", html)
        self.assertIn("<body>", html)


if __name__ == "__main__":
    unittest.main()
