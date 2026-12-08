# -*- coding: utf-8 -*-
import os, re, shutil, subprocess, sys
from docx import Document
from docx.shared import Pt, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

import report_content as C
from common import set_font, strip_embedded_fonts

COVER = "/Volumes/Documents/documents/2026挑战杯/西安石油大学2027年“挑战杯”大学生课外学术科技作品竞赛的通知及附件/附件6：西安石油大学2027年“挑战杯”大学生课外学术科技作品竞赛作品文本统一封面.docx"
OUT = "/Volumes/Code/agent_development_workspace/netease-mail-mcp/build_tzb/out"
DOCX = os.path.join(OUT, "作品文本+计算机学院+" + C.TITLE + ".docx")
PDF = os.path.join(OUT, "作品文本+计算机学院+" + C.TITLE + ".pdf")

NODE = "/Applications/DeepSeek Harness.app/Contents/Resources/runtime/primary-runtime/dependencies/node/bin/node"
CLI = "/Applications/DeepSeek Harness.app/Contents/Resources/app.asar.unpacked/dsh/node_modules/@deepseek-ai/libreoffice-kit/lib/cli.js"

HEADINGS = [b[1] for b in C.BLOCKS if b[0] in ("h1", "h2")]


def set_para(p, before=0, after=0, line=22, first_indent=None, align=None, keep=False):
    pf = p.paragraph_format
    pf.space_before = Pt(before)
    pf.space_after = Pt(after)
    pf.line_spacing = Pt(line)
    pf.line_spacing_rule = WD_LINE_SPACING.AT_LEAST
    if first_indent is not None:
        pf.first_line_indent = first_indent
    if align is not None:
        p.alignment = align
    if keep:
        pf.keep_with_next = True


def add_text(doc, text, east="宋体", size=12, bold=False, **kw):
    p = doc.add_paragraph()
    set_para(p, **kw)
    set_font(p.add_run(text), east=east, size=size, bold=bold)
    return p


def add_mixed(p, text, east, size, bold_ascii=False):
    for seg in re.findall(r"[A-Za-z0-9][A-Za-z0-9.:/\- ]*|[^A-Za-z0-9]+", text):
        r = p.add_run(seg)
        is_ascii = bool(re.match(r"[A-Za-z0-9]", seg))
        set_font(r, east=east, size=size, bold=(bold_ascii and is_ascii))


def add_field(paragraph, size=10.5):
    def run_with(el):
        r = paragraph.add_run()
        r._r.append(el)
        set_font(r, east="宋体", size=size)
    begin = OxmlElement("w:fldChar"); begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText"); instr.set(qn("xml:space"), "preserve"); instr.text = " PAGE "
    sep = OxmlElement("w:fldChar"); sep.set(qn("w:fldCharType"), "separate")
    txt = OxmlElement("w:t"); txt.text = "1"
    end = OxmlElement("w:fldChar"); end.set(qn("w:fldCharType"), "end")
    for el in (begin, instr, sep, txt, end):
        run_with(el)


def add_table(doc, caption, headers, rows, widths):
    cap = doc.add_paragraph()
    set_para(cap, before=6, after=3, line=18, align=WD_ALIGN_PARAGRAPH.LEFT, keep=True)
    set_font(cap.add_run(caption), east="宋体", size=10.5)
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    for i, w in enumerate(widths):
        t.columns[i].width = Cm(w)
    tblW = t._tbl.tblPr.find(qn("w:tblW"))
    if tblW is not None:
        tblW.set(qn("w:type"), "dxa")
        tblW.set(qn("w:w"), str(int(sum(widths) * 567)))
    trPr = t.rows[0]._tr.get_or_add_trPr()
    th = OxmlElement("w:tblHeader"); th.set(qn("w:val"), "true"); trPr.append(th)
    for i, h in enumerate(headers):
        cell = t.rows[0].cells[i]
        cell.width = Cm(widths[i])
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(2)
        p.paragraph_format.space_after = Pt(2)
        set_font(p.add_run(h), east="宋体", size=10.5, bold=True)
    for row in rows:
        cells = t.add_row().cells
        for i, val in enumerate(row):
            cells[i].width = Cm(widths[i])
            p = cells[i].paragraphs[0]
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER if i == 0 or len(val) <= 4 else WD_ALIGN_PARAGRAPH.LEFT
            set_font(p.add_run(val), east="宋体", size=10.5)
    # keep rows of a short table on one page
    for row in t.rows[:-1]:
        for cell in row.cells:
            for p in cell.paragraphs:
                p.paragraph_format.keep_with_next = True
    return t


def add_figure(doc, path, caption, width=14.0):
    t = doc.add_table(rows=1, cols=1)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    t.columns[0].width = Cm(15.0)
    cell = t.rows[0].cells[0]
    cell.width = Cm(15.0)
    tblPr = t._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement("w:" + edge)
        el.set(qn("w:val"), "nil")
        borders.append(el)
    tblPr.append(borders)
    tcPr = cell._tc.get_or_add_tcPr()
    mar = OxmlElement("w:tcMar")
    for edge in ("top", "left", "bottom", "right"):
        el = OxmlElement("w:" + edge)
        el.set(qn("w:w"), "0"); el.set(qn("w:type"), "dxa")
        mar.append(el)
    tcPr.append(mar)
    trPr = t.rows[0]._tr.get_or_add_trPr()
    cant = OxmlElement("w:cantSplit"); cant.set(qn("w:val"), "true"); trPr.append(cant)
    p = cell.paragraphs[0]
    pf = p.paragraph_format
    pf.space_before = Pt(6); pf.space_after = Pt(4)
    pf.line_spacing = 1.0
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run().add_picture(path, width=Cm(width))
    cp = cell.add_paragraph()
    cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cp.paragraph_format.space_before = Pt(0)
    cp.paragraph_format.space_after = Pt(8)
    cp.paragraph_format.line_spacing = Pt(16)
    set_font(cp.add_run(caption), east="宋体", size=10.5)


def build(pages, path):
    doc = Document(COVER)
    # ---- cover ----
    p0 = doc.paragraphs[0]
    assert p0.text.strip() == "附件6"
    p0._p.getparent().remove(p0._p)

    title_p = doc.paragraphs[1]  # after removal: logo paragraph index 0, title index 1
    assert "作品名称" in title_p.text
    for r in list(title_p.runs):
        r._element.getparent().remove(r._element)
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    set_font(title_p.add_run(C.TITLE), east="方正小标宋简体", size=18)

    ticks = {"□ B本科": "■ B本科",
             "□ 科技发明制作B类": "■ 科技发明制作B类",
             "□ 信息技术": "■ 信息技术"}
    for p in doc.paragraphs:
        t = p.text
        for old, new in ticks.items():
            if t.startswith(old) and p.runs:
                p.runs[0].text = new + t[len(old):]
                break

    # ---- remove line grid so 22pt really means 22pt ----
    for s in doc.sections:
        grid = s._sectPr.find(qn("w:docGrid"))
        if grid is not None:
            s._sectPr.remove(grid)

    # ---- page setup ----
    sec1 = doc.sections[0]
    for s in (sec1,):
        s.top_margin = Cm(3); s.bottom_margin = Cm(2)
        s.left_margin = Cm(2.5); s.right_margin = Cm(2.5)
        s.gutter = Cm(1)

    # ---- TOC ----
    doc.add_page_break()
    tp = doc.add_paragraph()
    set_para(tp, before=33, after=33, line=22, align=WD_ALIGN_PARAGRAPH.CENTER)
    set_font(tp.add_run("目　录"), east="黑体", size=16)
    for h in HEADINGS:
        p = doc.add_paragraph()
        level = 1 if "." not in h.split(" ")[0] else 2
        pf = p.paragraph_format
        pf.space_before = Pt(0); pf.space_after = Pt(0)
        pf.line_spacing = Pt(22); pf.line_spacing_rule = WD_LINE_SPACING.AT_LEAST
        pf.left_indent = Cm(0) if level == 1 else Cm(0.74)
        pf.tab_stops.add_tab_stop(Cm(14.9), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        num = pages.get(h, 1)
        set_font(p.add_run(h + "\t" + str(num)), east="宋体", size=12)

    # ---- body section ----
    sec2 = doc.add_section(WD_SECTION.NEW_PAGE)
    sec2.top_margin = Cm(3); sec2.bottom_margin = Cm(2)
    sec2.left_margin = Cm(2.5); sec2.right_margin = Cm(2.5)
    sec2.gutter = Cm(1)

    settings = doc.settings.element
    if settings.find(qn("w:evenAndOddHeaders")) is None:
        settings.append(OxmlElement("w:evenAndOddHeaders"))

    for footer, align in ((sec2.footer, WD_ALIGN_PARAGRAPH.RIGHT),
                          (sec2.even_page_footer, WD_ALIGN_PARAGRAPH.LEFT)):
        footer.is_linked_to_previous = False
        fp = footer.paragraphs[0]
        fp.alignment = align
        fp.paragraph_format.space_before = Pt(0)
        fp.paragraph_format.space_after = Pt(0)
        add_field(fp)

    pg = OxmlElement("w:pgNumType")
    pg.set(qn("w:start"), "1")
    sec2._sectPr.append(pg)

    # ---- body title ----
    tp = doc.add_paragraph()
    set_para(tp, before=22, after=22, line=26, align=WD_ALIGN_PARAGRAPH.CENTER)
    add_mixed(tp, C.TITLE, "方正小标宋简体", 22, bold_ascii=True)

    # ---- body ----
    for kind, payload in C.BLOCKS:
        if kind == "h1":
            p = doc.add_paragraph()
            set_para(p, before=22, after=22, line=22, align=WD_ALIGN_PARAGRAPH.CENTER, keep=True)
            set_font(p.add_run(payload), east="黑体", size=16)
        elif kind == "h2":
            p = doc.add_paragraph()
            set_para(p, before=11, after=11, line=22, align=WD_ALIGN_PARAGRAPH.LEFT, keep=True)
            set_font(p.add_run(payload), east="楷体", size=14)
        elif kind == "p":
            p = doc.add_paragraph()
            set_para(p, before=0, after=0, line=22, first_indent=Pt(24),
                     align=WD_ALIGN_PARAGRAPH.JUSTIFY)
            set_font(p.add_run(payload), east="仿宋", size=12)
        elif kind == "fig":
            add_figure(doc, payload[0], payload[1])
        elif kind == "tbl":
            add_table(doc, payload[0], payload[1], payload[2], payload[3] if len(payload) > 3 else None)
    doc.save(path)
    strip_embedded_fonts(path)


def convert():
    if os.path.exists(PDF):
        os.remove(PDF)
    subprocess.run([NODE, CLI, "convert", "--input", DOCX, "--output", PDF], check=True)


def read_pages():
    sys.path.insert(0, "/tmp/pdfx")
    from pypdf import PdfReader
    r = PdfReader(PDF)
    norm = lambda s: re.sub(r"\s+", "", s or "")
    texts = [norm(p.extract_text()) for p in r.pages]
    toc = next(i for i, t in enumerate(texts) if "目录" in t)
    body = next(i for i in range(toc + 1, len(texts)) if "作品概述" in texts[i])
    pages = {}
    for h in HEADINGS:
        key = norm(h)
        for i in range(body, len(texts)):
            if key in texts[i]:
                pages[h] = i - body + 1
                break
    return pages, len(texts), body


if __name__ == "__main__":
    build({}, DOCX)
    convert()
    pages, total, body = read_pages()
    print("first pass pages:", pages, "total", total, "body start", body + 1)
    build(pages, DOCX)
    convert()
    pages2, total2, body2 = read_pages()
    if pages2 != pages:
        print("pagination shifted, rebuilding:", pages2)
        build(pages2, DOCX)
        convert()
    print("done", DOCX, PDF)
