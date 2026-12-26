#!/usr/bin/env python3
"""把 docs/大作业报告.md 转换为符合毕业设计排版风格的 Word 文档。

用法::

    python scripts/build_doc.py

输出 ``docs/大作业报告.docx``。文档包含封面、摘要、Abstract、Word 域目录、
正文（章/节/小节标题、表格、图片、代码块）、参考文献、致谢与附录。
首次在 Word 中打开时需按提示更新域以生成目录页码。
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
MD_PATH = ROOT / "docs" / "大作业报告.md"
DOCX_PATH = ROOT / "docs" / "大作业报告.docx"

EAST_BODY = "宋体"
EAST_HEAD = "黑体"
ASCII_FONT = "Times New Roman"
CODE_FONT = "Consolas"


# ---------------------------------------------------------------------------
# Markdown 解析
# ---------------------------------------------------------------------------
@dataclass
class Block:
    kind: str
    text: str = ""
    level: int = 0
    headers: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    items: list[str] = field(default_factory=list)
    path: str = ""


_IMAGE_RE = re.compile(r"^!\[(.*?)\]\((.*?)\)\s*$")
_TABLE_SEP_RE = re.compile(r"^\|[\s:\-|]+\|?$")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")


def _split_table_row(line: str) -> list[str]:
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|"):
        text = text[:-1]
    return [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", text)]


def parse_markdown(md: str) -> list[Block]:
    lines = md.splitlines()
    blocks: list[Block] = []
    i = 0
    paragraph: list[str] = []

    def flush_paragraph() -> None:
        nonlocal paragraph
        if paragraph:
            blocks.append(Block("paragraph", text="".join(paragraph).strip()))
            paragraph = []

    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()

        if stripped.startswith("```"):
            flush_paragraph()
            code_lines = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            blocks.append(Block("code", text="\n".join(code_lines)))
            i += 1
            continue

        if stripped.startswith("<!--"):
            flush_paragraph()
            i += 1
            continue

        heading = _HEADING_RE.match(stripped)
        if heading:
            flush_paragraph()
            blocks.append(Block("heading", level=len(heading.group(1)), text=heading.group(2).strip()))
            i += 1
            continue

        if stripped.startswith("|") and i + 1 < len(lines) and _TABLE_SEP_RE.match(lines[i + 1].strip()):
            flush_paragraph()
            headers = _split_table_row(lines[i])
            i += 2
            rows: list[list[str]] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_split_table_row(lines[i]))
                i += 1
            blocks.append(Block("table", headers=headers, rows=rows))
            continue

        image = _IMAGE_RE.match(stripped)
        if image:
            flush_paragraph()
            blocks.append(Block("image", text=image.group(1), path=image.group(2)))
            i += 1
            continue

        if not stripped:
            flush_paragraph()
            i += 1
            continue

        if re.match(r"^-{3,}$", stripped):
            flush_paragraph()
            blocks.append(Block("hr"))
            i += 1
            continue

        bullet = re.match(r"^[-*]\s+(.*)$", stripped)
        ordered = re.match(r"^\d+\.\s+(.*)$", stripped)
        if bullet or ordered:
            flush_paragraph()
            kind = "ol" if ordered else "ul"
            items: list[str] = []
            while i < len(lines):
                line = lines[i].strip()
                match = re.match(r"^\d+\.\s+(.*)$", line) if kind == "ol" else re.match(r"^[-*]\s+(.*)$", line)
                if not match:
                    break
                items.append(match.group(1))
                i += 1
            blocks.append(Block(kind, items=items))
            continue

        quote = re.match(r"^>\s?(.*)$", stripped)
        if quote:
            flush_paragraph()
            blocks.append(Block("quote", text=quote.group(1)))
            i += 1
            continue

        paragraph.append(stripped)
        i += 1

    flush_paragraph()
    return blocks


# ---------------------------------------------------------------------------
# docx 基础工具
# ---------------------------------------------------------------------------
def set_rfonts(rpr, east: str, ascii_name: str) -> None:
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:ascii"), ascii_name)
    rfonts.set(qn("w:hAnsi"), ascii_name)
    rfonts.set(qn("w:eastAsia"), east)


def style_run(run, size=Pt(12), east=EAST_BODY, ascii_name=ASCII_FONT, bold=None, italic=None, color=None):
    run.font.name = ascii_name
    run.font.size = size
    if bold is not None:
        run.bold = bold
    if italic is not None:
        run.italic = italic
    if color is not None:
        run.font.color.rgb = color
    set_rfonts(run._element.get_or_add_rPr(), east, ascii_name)


def style_font(style, size=Pt(12), east=EAST_BODY, ascii_name=ASCII_FONT, bold=None, italic=None, color=None):
    style.font.name = ascii_name
    style.font.size = size
    if bold is not None:
        style.font.bold = bold
    if italic is not None:
        style.font.italic = italic
    if color is not None:
        style.font.color.rgb = color
    set_rfonts(style.element.get_or_add_rPr(), east, ascii_name)


def add_field(paragraph, instruction: str, placeholder: str = ""):
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = instruction
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    text = OxmlElement("w:t")
    text.text = placeholder
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    for element in (begin, instr, separate, text, end):
        run._r.append(element)
    return run


def shade(element_pr, fill: str):
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    element_pr.append(shd)


def shade_cell(cell, fill: str):
    shade(cell._tc.get_or_add_tcPr(), fill)


def shade_paragraph(paragraph, fill: str):
    ppr = paragraph._p.get_or_add_pPr()
    shade(ppr, fill)


def set_cell_margins(table, top=40, bottom=40, left=70, right=70):
    tbl_pr = table._tbl.tblPr
    margins = OxmlElement("w:tblCellMar")
    for name, value in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        node = OxmlElement(f"w:{name}")
        node.set(qn("w:w"), str(value))
        node.set(qn("w:type"), "dxa")
        margins.append(node)
    tbl_pr.append(margins)


def mark_header_row(row):
    tr_pr = row._tr.get_or_add_trPr()
    header = OxmlElement("w:tblHeader")
    header.set(qn("w:val"), "true")
    tr_pr.append(header)


def set_repeat_table_layout_fixed(table):
    tbl_pr = table._tbl.tblPr
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tbl_pr.append(layout)


_INLINE_RE = re.compile(r"(\*\*.+?\*\*|`[^`]+`|\*[^*]+\*)")


def add_inline(paragraph, text: str, size=Pt(12), east=EAST_BODY, ascii_name=ASCII_FONT,
               bold=False, color=None):
    for part in _INLINE_RE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            run = paragraph.add_run(part[2:-2])
            style_run(run, size=size, east=east, ascii_name=ascii_name, bold=True, color=color)
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            run = paragraph.add_run(part[1:-1])
            style_run(run, size=Pt(max(8, size.pt - 1.5)), east=east, ascii_name=CODE_FONT, bold=bold, color=RGBColor(0x8B, 0x1A, 0x1A))
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            run = paragraph.add_run(part[1:-1])
            style_run(run, size=size, east=east, ascii_name=ascii_name, bold=bold, italic=True, color=color)
        else:
            run = paragraph.add_run(part)
            style_run(run, size=size, east=east, ascii_name=ascii_name, bold=bold, color=color)


def plain(text: str) -> str:
    result = text.replace("**", "").replace("`", "")
    if result.startswith("*") and result.endswith("*") and len(result) > 2:
        result = result[1:-1]
    return result


# ---------------------------------------------------------------------------
# 样式与页面
# ---------------------------------------------------------------------------
def setup_document() -> Document:
    doc = Document()
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.5)
    section.bottom_margin = Cm(2.5)
    section.left_margin = Cm(2.8)
    section.right_margin = Cm(2.5)
    section.header_distance = Cm(1.5)
    section.footer_distance = Cm(1.5)
    section.different_first_page_header_footer = True

    styles = doc.styles
    normal = styles["Normal"]
    style_font(normal, size=Pt(12), east=EAST_BODY, ascii_name=ASCII_FONT)
    normal.paragraph_format.line_spacing = 1.5
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(0)

    h1 = styles["Heading 1"]
    style_font(h1, size=Pt(16), east=EAST_HEAD, ascii_name=ASCII_FONT, bold=True, color=RGBColor(0, 0, 0))
    h1.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    h1.paragraph_format.space_before = Pt(6)
    h1.paragraph_format.space_after = Pt(18)
    h1.paragraph_format.line_spacing = 1.3
    h1.paragraph_format.page_break_before = True
    h1.paragraph_format.keep_with_next = True

    h2 = styles["Heading 2"]
    style_font(h2, size=Pt(14), east=EAST_HEAD, ascii_name=ASCII_FONT, bold=True, color=RGBColor(0, 0, 0))
    h2.paragraph_format.space_before = Pt(14)
    h2.paragraph_format.space_after = Pt(6)
    h2.paragraph_format.line_spacing = 1.3
    h2.paragraph_format.keep_with_next = True

    h3 = styles["Heading 3"]
    style_font(h3, size=Pt(12), east=EAST_HEAD, ascii_name=ASCII_FONT, bold=True, color=RGBColor(0, 0, 0))
    h3.paragraph_format.space_before = Pt(10)
    h3.paragraph_format.space_after = Pt(4)
    h3.paragraph_format.line_spacing = 1.3
    h3.paragraph_format.keep_with_next = True

    def add_style(name, size=Pt(12), east=EAST_BODY, ascii_name=ASCII_FONT, bold=False,
                  align=WD_ALIGN_PARAGRAPH.JUSTIFY, first_indent=None, line=1.5,
                  before=0, after=0, left_indent=None):
        style = styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        style.base_style = normal
        style_font(style, size=size, east=east, ascii_name=ascii_name, bold=bold)
        pf = style.paragraph_format
        pf.alignment = align
        if first_indent is not None:
            pf.first_line_indent = first_indent
        if left_indent is not None:
            pf.left_indent = left_indent
        pf.line_spacing = line
        pf.space_before = Pt(before)
        pf.space_after = Pt(after)
        return style

    add_style("论文正文", first_indent=Pt(24), align=WD_ALIGN_PARAGRAPH.JUSTIFY, line=1.5, after=0)
    add_style("论文图注", size=Pt(10.5), align=WD_ALIGN_PARAGRAPH.CENTER, line=1.15, before=3, after=8)
    add_style("论文表题", size=Pt(10.5), align=WD_ALIGN_PARAGRAPH.CENTER, bold=True, line=1.15, before=8, after=3)
    add_style("论文代码", size=Pt(9), ascii_name=CODE_FONT, align=WD_ALIGN_PARAGRAPH.LEFT, line=1.0, before=4, after=8)
    add_style("论文参考", size=Pt(10.5), align=WD_ALIGN_PARAGRAPH.JUSTIFY, line=1.25, after=2, left_indent=Cm(0.74))
    doc.styles["论文参考"].paragraph_format.first_line_indent = Cm(-0.74)
    add_style("论文引用", size=Pt(11), align=WD_ALIGN_PARAGRAPH.LEFT, line=1.3, before=4, after=6, left_indent=Cm(0.74))
    add_style("论文列表", size=Pt(12), align=WD_ALIGN_PARAGRAPH.JUSTIFY, line=1.5, after=2, left_indent=Cm(0.74))
    doc.styles["论文列表"].paragraph_format.first_line_indent = Cm(-0.45)
    add_style("论文小注", size=Pt(9.5), align=WD_ALIGN_PARAGRAPH.CENTER, line=1.2, before=6, after=6)

    # 页眉
    header_p = section.header.paragraphs[0]
    header_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = header_p.add_run("2026 年《开源软件基础》课程大作业")
    style_run(run, size=Pt(9), east=EAST_BODY, color=RGBColor(0x59, 0x59, 0x59))
    ppr = header_p._p.get_or_add_pPr()
    pbdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "4")
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), "999999")
    pbdr.append(bottom)
    ppr.append(pbdr)

    # 页脚页码
    footer_p = section.footer.paragraphs[0]
    footer_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = footer_p.add_run("第 ")
    style_run(run, size=Pt(9), east=EAST_BODY)
    field_run = add_field(footer_p, " PAGE ", "1")
    style_run(field_run, size=Pt(9), east=EAST_BODY)
    run = footer_p.add_run(" 页")
    style_run(run, size=Pt(9), east=EAST_BODY)

    # 打开时自动更新域（目录、页码）
    settings = doc.settings.element
    update = OxmlElement("w:updateFields")
    update.set(qn("w:val"), "true")
    settings.append(update)

    doc.core_properties.title = "基于 AST 与 Git 历史的 Python 开源项目演化分析工具的设计与实现"
    doc.core_properties.subject = "2026 年《开源软件基础》课程大作业"
    doc.core_properties.author = "qwerty-analyzer 课程小组"
    doc.core_properties.keywords = "开源软件; 软件演化; AST; Git; 代码异味; qwerty"
    return doc


# ---------------------------------------------------------------------------
# 各类块的渲染
# ---------------------------------------------------------------------------
def add_table(doc: Document, headers: list[str], rows: list[list[str]], caption: bool = False, font_size: Pt | None = None):
    columns = len(headers)
    table = doc.add_table(rows=1, cols=columns)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True
    set_cell_margins(table)
    if font_size is None:
        font_size = Pt(8.5) if columns >= 8 else Pt(10)
    header_row = table.rows[0]
    mark_header_row(header_row)
    for index, text in enumerate(headers):
        cell = header_row.cells[index]
        cell.text = ""
        paragraph = cell.paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.space_before = Pt(0)
        paragraph.paragraph_format.space_after = Pt(0)
        paragraph.paragraph_format.line_spacing = 1.1
        add_inline(paragraph, text, size=font_size, bold=True)
        shade_cell(cell, "E8EEF5")
    for row in rows:
        cells = table.add_row().cells
        for index in range(columns):
            value = row[index] if index < len(row) else ""
            cell = cells[index]
            cell.text = ""
            paragraph = cell.paragraphs[0]
            paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
            paragraph.paragraph_format.space_before = Pt(0)
            paragraph.paragraph_format.space_after = Pt(0)
            paragraph.paragraph_format.line_spacing = 1.1
            add_inline(paragraph, value, size=font_size)
    # 表后留出间距
    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_after = Pt(2)
    spacer.paragraph_format.line_spacing = 1.0
    for run in spacer.runs:
        run.font.size = Pt(2)
    return table


def add_code_block(doc: Document, code: str):
    paragraph = doc.add_paragraph(style="论文代码")
    shade_paragraph(paragraph, "F4F6F8")
    lines = code.split("\n")
    for index, line in enumerate(lines):
        run = paragraph.add_run(line if line else " ")
        style_run(run, size=Pt(9), east=EAST_BODY, ascii_name=CODE_FONT, color=RGBColor(0x1F, 0x29, 0x37))
        if index < len(lines) - 1:
            run.add_break()
    return paragraph


def add_image(doc: Document, alt: str, path: Path):
    if not path.is_file():
        paragraph = doc.add_paragraph(style="论文图注")
        paragraph.add_run(f"[图片缺失：{path}]")
        return
    picture_paragraph = doc.add_paragraph()
    picture_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    picture_paragraph.paragraph_format.space_before = Pt(6)
    picture_paragraph.paragraph_format.space_after = Pt(0)
    picture_paragraph.paragraph_format.keep_with_next = True
    run = picture_paragraph.add_run()
    run.add_picture(str(path), width=Cm(15.2))
    caption = doc.add_paragraph(style="论文图注")
    add_inline(caption, alt, size=Pt(10.5))


def add_cover(doc: Document, blocks: list[Block]):
    title = ""
    info_table: Block | None = None
    date_text = "2026 年 12 月"
    for block in blocks:
        if block.kind == "heading" and block.level == 1 and not title:
            title = block.text
        elif block.kind == "table" and info_table is None:
            info_table = block
        elif block.kind == "paragraph":
            text = plain(block.text)
            if "课程大作业" in text:
                continue
            if "年" in text and "月" in text and len(text) < 20:
                date_text = text

    def centered(text, size, bold=False, east=EAST_HEAD, ascii_name=ASCII_FONT, before=0, after=0, color=None):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(before)
        p.paragraph_format.space_after = Pt(after)
        p.paragraph_format.line_spacing = 1.2
        run = p.add_run(text)
        style_run(run, size=size, east=east, ascii_name=ascii_name, bold=bold, color=color)
        return p

    centered("2026 年《开源软件基础》课程大作业", Pt(15), True, before=40, after=10)
    centered("课程大作业报告", Pt(12), False, east=EAST_BODY, after=10, color=RGBColor(0x55, 0x55, 0x55))
    if "Python" in title:
        first, second = title.split("Python", 1)
        first = first.strip()
        second = "Python" + second
    else:
        first, second = title, ""
    centered(first, Pt(21), True, before=36, after=4)
    if second:
        centered(second, Pt(21), True, before=0, after=6)
    centered("—— qwerty-analyzer 工具的设计与实现", Pt(13), False, east=EAST_BODY, before=0, after=30, color=RGBColor(0x33, 0x33, 0x33))

    if info_table is not None:
        table = doc.add_table(rows=1, cols=len(info_table.headers))
        table.style = "Table Grid"
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        set_cell_margins(table, top=50, bottom=50, left=80, right=80)
        widths = [Cm(1.6), Cm(2.4), Cm(2.4), Cm(6.6), Cm(2.2)]
        for index, text in enumerate(info_table.headers):
            cell = table.rows[0].cells[index]
            cell.width = widths[index]
            cell.text = ""
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            add_inline(p, text, size=Pt(10), bold=True)
            shade_cell(cell, "E8EEF5")
        for row in info_table.rows:
            cells = table.add_row().cells
            for index in range(len(info_table.headers)):
                value = row[index] if index < len(row) else ""
                cells[index].width = widths[index]
                cells[index].text = ""
                p = cells[index].paragraphs[0]
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p.paragraph_format.space_before = Pt(0)
                p.paragraph_format.space_after = Pt(0)
                add_inline(p, value, size=Pt(10))
    else:
        centered("组员信息：（请填写）", Pt(12), False, east=EAST_BODY, before=20)
    centered(date_text, Pt(13), False, east=EAST_BODY, before=40, after=0)
    doc.add_page_break()


def add_front_heading(doc: Document, text: str, english: bool = False):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(16)
    p.paragraph_format.line_spacing = 1.3
    run = p.add_run(text)
    if english:
        style_run(run, size=Pt(16), east="Times New Roman", ascii_name="Times New Roman", bold=True)
    else:
        style_run(run, size=Pt(16), east=EAST_HEAD, ascii_name=ASCII_FONT, bold=True)
    return p


def build(md_path: Path, docx_path: Path) -> None:
    md = md_path.read_text(encoding="utf-8")
    blocks = parse_markdown(md)
    doc = setup_document()

    # 找到“摘要”之前的块作为封面
    abstract_index = next(
        (index for index, block in enumerate(blocks)
         if block.kind == "heading" and plain(block.text) == "摘要"),
        None,
    )
    if abstract_index is None:
        raise SystemExit("markdown 中未找到“摘要”标题")
    add_cover(doc, blocks[:abstract_index])

    mode = "body"  # body / abstract / references
    skip_toc = False
    previous_was_caption = False
    i = abstract_index
    while i < len(blocks):
        block = blocks[i]

        if block.kind == "heading":
            text = plain(block.text)
            if text == "摘要":
                add_front_heading(doc, "摘  要")
                mode = "abstract"
                skip_toc = False
                i += 1
                continue
            if text == "Abstract":
                doc.add_page_break()
                add_front_heading(doc, "Abstract", english=True)
                mode = "abstract"
                skip_toc = False
                i += 1
                continue
            if text == "目录":
                doc.add_page_break()
                add_front_heading(doc, "目  录")
                toc_p = doc.add_paragraph()
                toc_p.paragraph_format.line_spacing = 1.3
                add_field(toc_p, 'TOC \\o "1-3" \\h \\z \\u', "（目录将在更新域后生成）")
                skip_toc = True
                i += 1
                continue
            if block.level == 1:
                skip_toc = False
                mode = "references" if text == "参考文献" else "body"
                doc.add_heading(text, level=1)
            elif block.level == 2:
                doc.add_heading(text, level=2)
            elif block.level == 3:
                doc.add_heading(text, level=3)
            else:
                doc.add_heading(text, level=min(block.level, 3))
            i += 1
            continue

        if skip_toc:
            i += 1
            continue

        if block.kind == "paragraph":
            text = block.text
            clean = plain(text)
            if not clean:
                i += 1
                continue
            if re.match(r"^(表|图)\s*[A-Z]?-?\d", clean) and text.startswith("**"):
                paragraph = doc.add_paragraph(style="论文表题")
                add_inline(paragraph, clean, size=Pt(10.5), bold=True)
                previous_was_caption = True
                i += 1
                continue
            if clean.startswith("关键词") or clean.startswith("Keywords"):
                paragraph = doc.add_paragraph(style="论文正文")
                paragraph.paragraph_format.first_line_indent = Pt(0)
                paragraph.paragraph_format.space_before = Pt(10)
                add_inline(paragraph, text, size=Pt(12))
                i += 1
                continue
            if clean.startswith("文档生成说明"):
                paragraph = doc.add_paragraph(style="论文小注")
                add_inline(paragraph, clean, size=Pt(9.5), color=RGBColor(0x59, 0x59, 0x59))
                i += 1
                continue
            if mode == "references" and re.match(r"^\[\d+\]", clean):
                paragraph = doc.add_paragraph(style="论文参考")
                add_inline(paragraph, text, size=Pt(10.5))
                i += 1
                continue
            paragraph = doc.add_paragraph(style="论文正文")
            add_inline(paragraph, text, size=Pt(12))
            i += 1
            continue

        if block.kind == "table":
            add_table(doc, block.headers, block.rows)
            previous_was_caption = False
            i += 1
            continue

        if block.kind == "image":
            add_image(doc, plain(block.text), (md_path.parent / block.path).resolve())
            previous_was_caption = False
            i += 1
            continue

        if block.kind == "code":
            add_code_block(doc, block.text)
            i += 1
            continue

        if block.kind in ("ul", "ol"):
            for index, item in enumerate(block.items, start=1):
                paragraph = doc.add_paragraph(style="论文列表")
                prefix = "•  " if block.kind == "ul" else f"{index}.  "
                add_inline(paragraph, prefix + item, size=Pt(12))
            i += 1
            continue

        if block.kind == "quote":
            paragraph = doc.add_paragraph(style="论文引用")
            add_inline(paragraph, block.text, size=Pt(11), color=RGBColor(0x44, 0x44, 0x44))
            i += 1
            continue

        if block.kind == "hr":
            i += 1
            continue

        i += 1

    docx_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(docx_path)


def main() -> None:
    md_path = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else MD_PATH
    docx_path = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else DOCX_PATH
    build(md_path, docx_path)
    print(f"docx written to {docx_path}")


if __name__ == "__main__":
    main()
