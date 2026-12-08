# -*- coding: utf-8 -*-
import os, sys
from docx import Document
from docx.shared import Cm, Pt
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.text.paragraph import Paragraph
from docx.enum.text import WD_ALIGN_PARAGRAPH
import content as C
from common import set_font, fill_cell, clear_paragraph, strip_embedded_fonts

SRC = "/Volumes/Documents/documents/2026挑战杯/西安石油大学2027年“挑战杯”大学生课外学术科技作品竞赛的通知及附件/附件4：西安石油大学2027年“挑战杯”大学生课外学术科技作品竞赛作品申报书.docx"
OUT_DIR = "/Volumes/Code/agent_development_workspace/netease-mail-mcp/build_tzb/out"
os.makedirs(OUT_DIR, exist_ok=True)
OUT = os.path.join(OUT_DIR, "申报书+" + C.DEPT + "+" + C.TITLE + ".docx")

doc = Document(SRC)
paras = doc.paragraphs

# ---------- cover ----------
assert paras[5].text.startswith("    作品名称"), paras[5].text
paras[5].runs[1].text = C.TITLE
paras[5].runs[1].font.underline = False
paras[5].paragraph_format.left_indent = Cm(3.2)
paras[5].paragraph_format.first_line_indent = Cm(-3.2)
paras[7].runs[1].text = C.DEPT
r = paras[9].add_run("：" + C.NAME)
set_font(r, east="楷体_GB2312", size=15, bold=True)
paras[10].runs[1].text = "无"
paras[12].runs[1].text = C.ADVISOR

# remove the fill-in underlines on the cover
for _idx in (5, 7, 9, 10, 12):
    for _r in paras[_idx].runs:
        _r.font.underline = False

# drop blank lines on the cover so the category block stays on page 1
for i in (8, 11, 13):
    paras[i]._p.getparent().remove(paras[i]._p)

# replace numbered category options so the B option can be ticked
anchor = paras[15]._p
old = [paras[16], paras[17], paras[18], paras[19]]
new_texts = ["□ 自然科学类学术论文", "□ 哲学社会科学类社会调查报告",
             "□ 科技发明制作A类", "■ 科技发明制作B类"]
for t in reversed(new_texts):
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Cm(1.27)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.0
    set_font(p.add_run(t), east="楷体_GB2312", size=14)
    anchor.addnext(p._p)
for p in old:
    p._p.getparent().remove(p._p)

# ---------- remove A2 / B1 / B2 ----------
body = doc.element.body
children = list(body.iterchildren())
def ptext(el):
    return Paragraph(el, doc).text.strip() if el.tag == qn("w:p") else ""
start = next(i for i, el in enumerate(children) if ptext(el).startswith("A2申报者情况"))
end = next(i for i, el in enumerate(children) if ptext(el).startswith("B3．申报作品情况"))
for el in children[start:end]:
    body.remove(el)

# remove empty paragraphs between the A1 table and B3 (they would
# otherwise create a blank page before the forced page break)
kids = list(body.iterchildren())
a1_tbl = doc.tables[0]._tbl
b3_par = next(el for el in kids if ptext(el).startswith("B3．申报作品情况"))
between = kids[kids.index(a1_tbl)+1:kids.index(b3_par)]
for el in between:
    if el.tag == qn("w:p") and not ptext(el):
        body.remove(el)

# B3 must start on a new page now
for p in doc.paragraphs:
    if p.text.strip().startswith("B3．申报作品情况"):
        p.paragraph_format.page_break_before = True
        break

# ---------- A3 paper setup ----------
from docx.shared import Cm as _Cm

def _center_table(t, width_cm):
    tblPr = t._tbl.tblPr
    ind = tblPr.find(qn("w:tblInd"))
    if ind is None:
        ind = OxmlElement("w:tblInd")
        tblPr.append(ind)
    ind.set(qn("w:type"), "dxa")
    ind.set(qn("w:w"), str(int((23.7 - width_cm) / 2 * 567)))


def _set_grid(t, cols_cm):
    grid = t._tbl.tblGrid
    for c, cm in zip(grid.gridCol_lst, cols_cm):
        c.set(qn("w:w"), str(int(cm * 567)))
    for row in t.rows:
        idx = 0
        for tc in row._tr.tc_lst:
            span = tc.grid_span or 1
            w = sum(cols_cm[idx:idx + span])
            tcPr = tc.get_or_add_tcPr()
            tcW = tcPr.find(qn("w:tcW"))
            if tcW is None:
                tcW = OxmlElement("w:tcW")
                tcPr.insert(0, tcW)
            tcW.set(qn("w:type"), "dxa")
            tcW.set(qn("w:w"), str(int(w * 567)))
            idx += span
    tblW = t._tbl.tblPr.find(qn("w:tblW"))
    if tblW is None:
        tblW = OxmlElement("w:tblW")
        t._tbl.tblPr.append(tblW)
    tblW.set(qn("w:type"), "dxa")
    tblW.set(qn("w:w"), str(int(sum(cols_cm) * 567)))
    layout = t._tbl.tblPr.find(qn("w:tblLayout"))
    if layout is None:
        layout = OxmlElement("w:tblLayout")
        t._tbl.tblPr.append(layout)
    layout.set(qn("w:type"), "fixed")

for _s in doc.sections:
    _s.page_width = _Cm(29.7)
    _s.page_height = _Cm(42)
    _s.top_margin = _Cm(3)
    _s.bottom_margin = _Cm(2)
_sec1, _sec2 = doc.sections[0], doc.sections[1]
_sec1.left_margin = _Cm(6.5)
_sec1.right_margin = _Cm(6.5)
_sec1.gutter = _Cm(0)
_v = OxmlElement("w:vAlign"); _v.set(qn("w:val"), "center"); _sec1._sectPr.append(_v)
_sec2.left_margin = _Cm(2.5)
_sec2.right_margin = _Cm(2.5)
_sec2.gutter = _Cm(1)

# centre the 说明 text on the wide A3 page
for _p in doc.paragraphs:
    if _p.text.strip() in ("说      明",) or _p.text.strip()[:2] in ("1.", "2.", "3.", "4.", "5.", "6."):
        if _p.text.strip().startswith(("1.", "2.", "3.", "4.", "5.", "6.")) and len(_p.text) > 10:
            _p.paragraph_format.left_indent = _Cm(4.2)
            _p.paragraph_format.right_indent = _Cm(4.2)

# ---------- A1 ----------
a1 = doc.tables[0]
values = {
    (0, 3): C.NAME, (0, 11): C.GENDER, (0, 14): C.BIRTH,
    (1, 3): C.DEPT, (1, 12): "本科",
    (2, 3): C.MAJOR, (2, 10): C.CLASS_NAME, (2, 15): C.ENROLL,
    (3, 4): C.TITLE,
    (4, 4): "—",
    (5, 2): C.ADDR, (5, 15): C.ZIP,
    (6, 2): C.ADDR, (6, 15): C.TEL,
    (7, 2): C.ADDR, (7, 15): C.ZIP,
    (8, 2): C.ADDR, (8, 15): C.TEL,
    (10, 1): "无",
}
for (ri, ci), val in values.items():
    fill_cell(a1.rows[ri].cells[ci], val, size=14)

# ---------- B3 ----------
b3 = doc.tables[1]
fill_cell(b3.rows[0].cells[1], C.TITLE)
fill_cell(b3.rows[2].cells[1], C.B3_R2)
fill_cell(b3.rows[3].cells[2], C.B3_R3)
fill_cell(b3.rows[4].cells[2], C.B3_R4)
fill_cell(b3.rows[6].cells[2], C.B3_R6)
fill_cell(b3.rows[8].cells[2], C.B3_R8)

# category letter (B)
p = b3.rows[1].cells[1].paragraphs[0]
p.runs[0].text = p.runs[0].text.replace("（  ）A．", "（B）A．", 1)

# stage (D, self-filled)
cell = b3.rows[5].cells[2]
cell.paragraphs[0].runs[0].text = cell.paragraphs[0].runs[0].text.replace("（  ）", "（D）", 1)
p1 = cell.paragraphs[1]
clear_paragraph(p1)
p1.paragraph_format.line_spacing = Pt(18)
p1.alignment = WD_ALIGN_PARAGRAPH.LEFT
set_font(p1.add_run("D 可运行原型：已完成真实 163 邮箱端到端验收。"), east="仿宋", size=14)

# display forms
cell = b3.rows[7].cells[2]
t = cell.paragraphs[0].runs[0].text
for a, b in [("□实物、产品", "☑实物、产品"), ("□磁盘", "☑磁盘"),
             ("□现场演示", "☑现场演示"), ("□录像", "☑录像")]:
    t = t.replace(a, b)
cell.paragraphs[0].runs[0].text = t

# patent: none filed
cell = b3.rows[9].cells[2]
for p in cell.paragraphs:
    if "未提出专利申请" in p.text:
        p.runs[0].text = p.runs[0].text.replace("□未提出专利申请", "☑未提出专利申请")

# compact patent block into three lines
_pcell = b3.rows[9].cells[2]
for _p in list(_pcell.paragraphs)[1:]:
    _p._element.getparent().remove(_p._element)
_first = _pcell.paragraphs[0]
for _r in list(_first.runs):
    _r._element.getparent().remove(_r._element)
set_font(_first.add_run("□提出专利申报    申报号：            申报日期：    年  月  日"), east="仿宋", size=14)
set_font(_pcell.add_paragraph().add_run("□已获专利权批准  批准号：            批准日期：    年  月  日"), east="仿宋", size=14)
set_font(_pcell.add_paragraph().add_run("☑未提出专利申请"), east="仿宋", size=14)
for _p in _pcell.paragraphs:
    _p.paragraph_format.space_before = Pt(0)
    _p.paragraph_format.space_after = Pt(0)
    _p.paragraph_format.line_spacing = Pt(16)

# ---------- C ----------
c_tbl = doc.tables[2]
fill_cell(c_tbl.rows[0].cells[0], C.C_TEXT)

# compact the category options so the third row fits on the page
for _p in b3.rows[1].cells[1].paragraphs:
    for _r in _p.runs:
        _r.font.size = Pt(14)
    _p.paragraph_format.line_spacing = Pt(16)
    _p.paragraph_format.space_before = Pt(0)
    _p.paragraph_format.space_after = Pt(0)

_last = b3.rows[1].cells[1].paragraphs[-1]
_last.paragraph_format.space_after = Pt(4)

# let B3 rows size to their content and split across pages
for _row in b3.rows:
    _trPr = _row._tr.trPr
    if _trPr is None:
        continue
    for _tag in ("w:trHeight", "w:cantSplit"):
        _el = _trPr.find(qn(_tag))
        if _el is not None:
            _trPr.remove(_el)

# small top/bottom padding so text does not touch row borders
for _t in (a1, b3, c_tbl, doc.tables[3]):
    _mar = _t._tbl.tblPr.find(qn("w:tblCellMar"))
    if _mar is None:
        continue
    for _edge in ("top", "bottom"):
        _el = _mar.find(qn("w:" + _edge))
        if _el is not None:
            _el.set(qn("w:w"), "36")

# ---------- widths for A3 ----------
_a1_sum = sum(int(c.get(qn("w:w"))) for c in a1._tbl.tblGrid.gridCol_lst) / 567
_a1_cols = [int(c.get(qn("w:w"))) / 567 * (23.5 / _a1_sum) for c in a1._tbl.tblGrid.gridCol_lst]
_set_grid(a1, _a1_cols)
_center_table(a1, 23.5)
_set_grid(b3, [4.2, 0.2, 19.1])
_center_table(b3, 23.5)
_set_grid(c_tbl, [23.5])
_center_table(c_tbl, 23.5)
_d = doc.tables[3]
_d_sum = sum(int(c.get(qn("w:w"))) for c in _d._tbl.tblGrid.gridCol_lst) / 567
_d_cols = [int(c.get(qn("w:w"))) / 567 * (23.5 / _d_sum) for c in _d._tbl.tblGrid.gridCol_lst]
_set_grid(_d, _d_cols)
_center_table(_d, 23.5)

# each 表 starts on its own page
for _p in doc.paragraphs:
    if _p.text.strip().startswith(("A1．", "C.", "D.")):
        _p.paragraph_format.page_break_before = True

doc.save(OUT)
strip_embedded_fonts(OUT)
print(OUT)
