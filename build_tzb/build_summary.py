# -*- coding: utf-8 -*-
import copy, os
import openpyxl
from openpyxl.styles import Alignment, Font, Border, Side

import content as C

SRC = "/Volumes/Documents/documents/2026挑战杯/西安石油大学2027年“挑战杯”大学生课外学术科技作品竞赛的通知及附件/附件5：西安石油大学2027年“挑战杯”大学生课外学术科技作品竞赛作品汇总表.xlsx"
OUT = "/Volumes/Code/agent_development_workspace/netease-mail-mcp/build_tzb/out/作品汇总表+" + C.DEPT + ".xlsx"

wb = openpyxl.load_workbook(SRC)
ws = wb.active

ws["A3"] = "院（系）：" + C.DEPT
ws["C3"] = "申报作品总数：1"
ws["D3"] = "参赛人数：1"
ws["F3"] = "联系人：" + C.NAME
ws["G3"] = "联系方式：" + C.PHONE
for ref in ("A3", "C3", "D3", "F3", "G3"):
    ws[ref].font = Font(name="仿宋", size=12)

thin = Side(style="thin", color="000000")
border = Border(left=thin, right=thin, top=thin, bottom=thin)
values = [1, C.TITLE, C.DEPT, C.NAME, "B", "科技发明制作B类", "信息技术", C.PHONE]
for i, val in enumerate(values, start=1):
    cell = ws.cell(row=5, column=i, value=val)
    cell.font = Font(name="仿宋", size=12)
    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    cell.border = border
ws.row_dimensions[5].height = 72
ws.column_dimensions["B"].width = 26
ws.column_dimensions["F"].width = 24
ws.column_dimensions["G"].width = 18
ws.column_dimensions["H"].width = 16

wb.save(OUT)
print(OUT)
