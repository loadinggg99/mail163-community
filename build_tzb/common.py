# -*- coding: utf-8 -*-
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.shared import Pt
from docx.enum.text import WD_ALIGN_PARAGRAPH

TITLE = "Mail163 Community：面向AI Agent的163邮箱安全接入中间件"
DEPT = "计算机学院"
PLACEHOLDER = "【待填】"

def set_font(run, east="仿宋", size=14, bold=False, ascii_font="Times New Roman"):
    run.font.name = ascii_font
    run.font.size = Pt(size)
    run.font.bold = bold
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    rFonts.set(qn("w:eastAsia"), east)
    rFonts.set(qn("w:ascii"), ascii_font)
    rFonts.set(qn("w:hAnsi"), ascii_font)

def clear_paragraph(p):
    for r in list(p.runs):
        r._element.getparent().remove(r._element)

def fill_cell(cell, text, size=14, east="仿宋", bold=False, align=None):
    """Put one or more paragraphs (split by \\n) into a cell."""
    lines = text.split("\n")
    ps = cell.paragraphs
    for extra in ps[1:]:
        extra._element.getparent().remove(extra._element)
    p = ps[0]
    clear_paragraph(p)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = Pt(15.5)
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    if align is not None:
        p.alignment = align
    for i, line in enumerate(lines):
        if i > 0:
            p = cell.add_paragraph()
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = Pt(15.5)
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            if align is not None:
                p.alignment = align
        set_font(p.add_run(line), east=east, size=size, bold=bold)

def strip_embedded_fonts(path):
    """Remove subset TrueType fonts embedded by the original template.

    The templates embed partial fonts that lack characters added later, which
    makes LibreOffice/Word render those characters blank in PDF export.
    """
    import re, shutil, zipfile
    tmp = path + ".tmp"
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            name = item.filename
            if name.startswith("word/fonts/"):
                continue
            if name == "word/_rels/fontTable.xml.rels":
                continue
            data = zin.read(name)
            if name == "word/fontTable.xml":
                s = data.decode("utf-8")
                s = re.sub(r'<w:embed(Regular|Bold|Italic|BoldItalic)[^>]*/>', '', s)
                s = re.sub(r'\s+w:embed(Regular|Bold|Italic|BoldItalic)="[^"]*"', '', s)
                data = s.encode("utf-8")
            elif name == "word/settings.xml":
                s = data.decode("utf-8")
                s = re.sub(r'<w:embedTrueTypeFonts[^>]*/>', '', s)
                s = re.sub(r'<w:saveSubsetFonts[^>]*/>', '', s)
                data = s.encode("utf-8")
            zout.writestr(item, data)
    shutil.move(tmp, path)
