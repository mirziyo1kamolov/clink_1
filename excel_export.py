from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

STATUS = {"pending": "Kutilmoqda", "arrived": "Keldi", "absent": "Kelmadi", "cancelled": "Bekor qilindi"}
HEAD_FILL = PatternFill("solid", fgColor="DDEBF7")


def _style_header(ws, widths):
    for col, w in enumerate(widths, start=1):
        cell = ws.cell(row=1, column=col)
        cell.font = Font(bold=True)
        cell.fill = HEAD_FILL
        cell.alignment = Alignment(horizontal="center")
        ws.column_dimensions[cell.column_letter].width = w
    ws.freeze_panes = "A2"


def build_report(rows: list) -> bytes:
    wb = Workbook()

    ws = wb.active
    ws.title = "Yo'llanmalar"
    ws.append(["ID", "Sana", "Vrach", "Mutaxassislik", "Ish joyi", "Bemor", "Telefon",
               "Tekshiruv", "Holat", "Bonus", "To'langan summa", "Qoldiq", "To'liq to'langan", "To'lov sanasi"])
    for r in rows:
        ws.append([
            r["id"], r["created_at"], r["doctor"], r["specialty"], r.get("workplace"), r["patient_name"],
            r["patient_phone"], r["exam_name"], STATUS[r["status"]], r["bonus"],
            r["paid_amount"], r["balance"], "Ha" if r["paid"] else "Yo'q", r["paid_at"],
        ])
    _style_header(ws, [7, 20, 26, 20, 24, 26, 16, 22, 13, 12, 15, 12, 15, 20])

    ws2 = wb.create_sheet("Vrachlar")
    ws2.append(["Vrach", "Jami", "Keldi", "Kelmadi", "Kutilmoqda", "Bekor qilindi", "Jami bonus", "To'lanmagan bonus"])
    agg = {}
    for r in rows:
        a = agg.setdefault(r["doctor"], {"total": 0, "arrived": 0, "absent": 0,
                                         "pending": 0, "cancelled": 0, "bonus": 0, "unpaid": 0})
        a["total"] += 1
        a[r["status"]] += 1
        if r["status"] == "arrived":
            a["bonus"] += r["bonus"]
            a["unpaid"] += r["balance"]
    for name, a in sorted(agg.items(), key=lambda x: -x[1]["arrived"]):
        ws2.append([name, a["total"], a["arrived"], a["absent"], a["pending"], a["cancelled"], a["bonus"], a["unpaid"]])
    ws2.append([])
    n = ws2.max_row + 1
    ws2.append(["JAMI",
                sum(a["total"] for a in agg.values()),
                sum(a["arrived"] for a in agg.values()),
                sum(a["absent"] for a in agg.values()),
                sum(a["pending"] for a in agg.values()),
                sum(a["cancelled"] for a in agg.values()),
                sum(a["bonus"] for a in agg.values()),
                sum(a["unpaid"] for a in agg.values())])
    for c in ws2[n]:
        c.font = Font(bold=True)
    _style_header(ws2, [28, 9, 9, 10, 12, 13, 14, 18])

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
