"""Typed spreadsheet tables. Only locally constructed formulas are executable."""
from datetime import date
import math
import operator
import re

from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.chart.axis import ChartLines
from openpyxl.chart.label import DataLabelList
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.drawing.line import LineProperties
from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, TwoCellAnchor
from openpyxl.utils import get_column_letter as letter

from .office_design import PALETTES, display_width, matrix, text

FORMATS = {
    "integer": "#,##0;[Red](#,##0);0", "decimal": "#,##0.00;[Red](#,##0.00);0.00",
    "percent": "0.0%;[Red](0.0%);0.0%", "date": "dd mmm yyyy", "text": "@",
    "money": "#,##0.00;[Red](#,##0.00);0.00", "auto": "General",
}
for currency, symbol in zip(("usd","eur","gbp","inr"), "$€£₹"):
    FORMATS[currency] = f'"{symbol}"#,##0.00;[Red]("{symbol}"#,##0.00);"{symbol}"0.00'
OPS = {"add": "+", "subtract": "-", "multiply": "*", "divide": "/"}


def verify_calculation(rows, column, left, right, operation):
    """A model may provide both static results and the formula that produced them."""
    calculate = {"+":operator.add, "-":operator.sub, "*":operator.mul, "/":operator.truediv}[operation]
    for row in rows[1:]:
        value = row[column-1]
        if value in ("", None):
            continue
        a, b = row[left-1], row[right-1]
        if (any(type(v) not in (int,float) for v in (a,b,value)) or
                (operation=="/" and not b) or
                not math.isclose(calculate(a,b), value, rel_tol=1e-12, abs_tol=1e-10)):
            raise ValueError(f"Calculation conflicts with supplied values in {rows[0][column-1]}")


def subtotal_row(rows, headers, totals):
    """Replace a redundant total row only when every value is an exact sum."""
    if len(rows)<3 or str(rows[-1][0]).strip().casefold()!="total":
        return rows, totals
    matched = []
    for j, value in enumerate(rows[-1][1:],1):
        if value in ("",None):
            continue
        values = [r[j] for r in rows[1:-1]]
        if (type(value) not in (int,float) or any(type(v) not in (int,float) for v in values)
                or not math.isclose(sum(values), value, rel_tol=1e-12, abs_tol=1e-10)):
            if totals:
                raise ValueError("Supply data rows only when using automatic totals")
            return rows, totals
        matched.append(headers[j])
    if not matched:
        return rows, totals
    return rows[:-1], list(dict.fromkeys(totals + matched))


def inferred(header, values):
    if values and all(isinstance(v, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", v) for v in values):
        try:
            for v in values:
                date.fromisoformat(v)
            return "date"
        except ValueError:
            pass
    if not values or not all(type(v) in (int, float) for v in values):
        return "auto"
    currency = re.search(r"\b(USD|EUR|GBP|INR)\b", header, re.I)
    if currency:
        return currency[0].lower()
    if ("%" in header or "percent" in header.lower()) and all(abs(v) <= 1 for v in values):
        return "percent"
    if any(abs(v) >= 1e12 or abs(v - round(v, 2)) > 1e-10 for v in values):
        return "auto"
    return "integer" if all(int(v) == v for v in values) else "decimal"


def build(buffer, title, sheets, theme, repair=False):
    if not isinstance(sheets, list) or not 1 <= len(sheets) <= 12:
        raise ValueError("Supply between 1 and 12 worksheets")
    palette = PALETTES[theme]
    book = Workbook()
    book.remove(book.active)
    book.properties.title = title
    book.properties.creator = ""
    count = 0
    for spec in sheets:
        if not isinstance(spec, dict):
            raise ValueError("Supply an object per sheet")
        name = text(spec.get("name") or ("Data" if len(sheets) == 1 else ""), 31)
        if not name or re.search(r"[\\/*?:\[\]]", name) or name.casefold() in [n.casefold() for n in book.sheetnames]:
            raise ValueError("Use a distinct valid name for each sheet")
        rows = matrix(spec.get("rows"))
        headers = [str(v).strip() for v in rows[0]]
        calcs = spec.get("calculations", [])
        if not isinstance(calcs, list) or len(calcs) > 64 or len(headers) > 64:
            raise ValueError("Use at most 64 columns including calculations")
        formulas = {}
        for calc in calcs:
            if not isinstance(calc, dict) or calc.get("operation") not in OPS:
                raise ValueError("Choose add, subtract, multiply or divide")
            columns = []
            for field in ("left", "right"):
                if calc.get(field) not in headers:
                    raise ValueError("Calculation inputs must match earlier column labels")
                columns.append(headers.index(calc[field]) + 1)
            label = text(calc.get("name"), 100)
            operation = OPS[calc["operation"]]
            if label in headers:
                target = headers.index(label) + 1
                if target in formulas or target <= max(columns):
                    raise ValueError("Calculated columns must follow their inputs and be distinct")
                verify_calculation(rows, target, *columns, operation)
            else:
                headers.append(label)
                target = len(headers)
                if target > 64:
                    raise ValueError("Use at most 64 columns including calculations")
            formulas[target] = (*columns, operation)
        if not all(headers) or len({h.casefold() for h in headers}) != len(headers):
            raise ValueError("Use distinct column labels")
        count += len(rows) * len(headers)
        if count > 320000:
            raise ValueError("Use at most 320000 cells per workbook")
        totals = spec.get("totals", [])
        if isinstance(totals, list):
            totals = [h for h in totals if h != ""]
        formats = spec.get("formats", [])
        if not isinstance(totals, list) or any(h not in headers for h in totals):
            raise ValueError("Use matching column names in totals")
        rows, totals = subtotal_row(rows, headers, totals)
        if not isinstance(formats, list) or len(formats) > len(headers):
            raise ValueError("Supply one format per column")
        if (totals or calcs or spec.get("chart")) and len(rows) == 1:
            raise ValueError("Include at least one data or input row for calculations or a chart")
        ws = book.create_sheet(name)
        ws.sheet_view.showGridLines = False
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.sheet_properties.tabColor = palette.accent
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.page_setup.orientation = "landscape" if len(headers) > 5 else "portrait"
        ws.print_title_rows = "1:1"
        ws.freeze_panes = "B2" if len(headers) > 5 or theme == "tracker" else "A2"
        ws.auto_filter.ref = f"A1:{letter(len(headers))}{len(rows)}"
        ws.oddFooter.center.text = "Page &P of &N"
        types, valid_numeric, widths = [], set(), []
        for j, header in enumerate(headers, 1):
            values = [r[j-1] for r in rows[1:] if j <= len(r) and r[j-1] not in (None, "")]
            fmt = formats[j-1].lower() if j <= len(formats) else "auto"
            if fmt not in FORMATS:
                raise ValueError("Unsupported number format. Use auto or a supported format")
            if fmt == "auto":
                if j in formulas:
                    a, b, op = formulas[j]
                    inputs = types[a-1], types[b-1]
                    fmt = "integer" if inputs == ("integer", "integer") and op != "/" else "decimal"
                    if op in ("+", "-") and inputs[0] == inputs[1] and inputs[0] in ("usd","eur","gbp","inr","percent"):
                        fmt = inputs[0]
                else:
                    fmt = inferred(header, values)
            types.append(fmt)
            if fmt not in ("text", "date") and all(type(v) in (int, float) for v in values):
                valid_numeric.add(j)
            if j not in valid_numeric and (header in totals or any(j in op[:2] for op in formulas.values())):
                raise ValueError(f"Use numeric inputs or blanks for calculations on {header}")
            width = min(49, max(17 if fmt != "auto" else 13, display_width(header)+6,
                                max((display_width(v)+3 for v in values), default=0)))
            if repair and j in valid_numeric:
                width = min(60, width+10)
            widths.append(width)
            ws.column_dimensions[letter(j)].width = width
            if theme == "tracker" and header.lower() in ("status", "state") and len(rows)>1:
                for state, color in (("Done","CFECDD"), ("Complete","CFECDD"), ("Blocked","FDE0DC"), ("In progress","FFF0BE")):
                    ws.conditional_formatting.add(f"{letter(j)}2:{letter(j)}{len(rows)}",
                        CellIsRule(operator="equal", formula=[f'"{state}"'], fill=PatternFill("solid", fgColor=color)))
        # A single fit-to-width page can reduce wide workbooks to 2 pt text.
        # Split across landscape pages and repeat row labels instead.
        span = sum(widths)
        if span > 105 or repair:
            ws.page_setup.orientation = "landscape"
            ws.page_margins.left = ws.page_margins.right = .35
        capacity = 136 if repair else 170
        if span > capacity:
            ws.print_title_cols = "A:A"
            ws.page_setup.fitToWidth = math.ceil((span - widths[0]) / (capacity - widths[0]))
        header_fill, stripe = [PatternFill("solid", fgColor=c) for c in (palette.ink,palette.tint)]
        total_border = Border(top=Side(style="thin", color=palette.accent))
        fonts = [Font(name=palette.body, size=11, bold=bold, color=color)
                 for bold,color in [(True,"FFFFFF"), (False,"202F3B"), (False,palette.accent), (True,palette.ink)]]
        for i in range(1, len(rows) + 1 + bool(totals)):
            total = i > len(rows)
            height = 32 if i == 1 else 27 if total else 23
            for j, header in enumerate(headers, 1):
                cell = ws.cell(i, j)
                fmt = types[j-1]
                formula = None
                if i == 1:
                    value = header
                elif total:
                    value = "Total" if j == 1 and header not in totals else None
                    if header in totals:
                        formula = f"=SUBTOTAL(109,{letter(j)}2:{letter(j)}{len(rows)})"
                elif j in formulas:
                    a,b,op = formulas[j]
                    left, right = f"{letter(a)}{i}", f"{letter(b)}{i}"
                    guard = f'COUNT({left},{right})<2'
                    if op == "/":
                        guard = f"OR({guard},{right}=0)"
                    formula = f'=IF({guard},"",{left}{op}{right})'
                    value = None
                else:
                    value = rows[i-1][j-1]
                    if fmt == "date" and value not in (None, ""):
                        value = date.fromisoformat(value)
                cell.value = formula or value
                if isinstance(value, str):
                    cell.data_type = "s"
                    wrapped = sum(max(1, math.ceil(display_width(s)/(widths[j-1] - 4))) for s in value.split("\n"))
                    if wrapped > 24:
                        raise ValueError("Split long spreadsheet notes across rows to keep them visible")
                    height = max(height, 16 * wrapped + 6)
                if i == 1:
                    cell.fill = header_fill
                elif total or i % 2 == 0:
                    cell.fill = stripe
                if total:
                    cell.border = total_border
                if i > 1:
                    cell.number_format = FORMATS[fmt]
                cell.font = fonts[0 if i == 1 else 3 if total else 2 if formula else 1]
                cell.alignment = Alignment(vertical="center", horizontal="right" if j in valid_numeric else "left",
                                           indent=1, wrap_text=True)
            ws.row_dimensions[i].height = height
        chart = spec.get("chart")
        if chart:
            series = sorted(valid_numeric - {1} - set(formulas))
            if chart not in ("bar","line") or not 1 <= len(series) <= 6 or len(rows) > 81:
                raise ValueError("For a bar or line chart use a label column, 1–6 numeric input series and up to 80 records")
            graph = BarChart() if chart == "bar" else LineChart()
            graph.title = name if name != "Data" else title
            graph.legend.position = "b"
            graph.legend.overlay = graph.title.overlay = False
            graph.x_axis.delete = graph.y_axis.delete = False
            graph.y_axis.majorGridlines = ChartLines(spPr=GraphicalProperties(
                ln=LineProperties(solidFill="DFE6EB", w=8000)))
            if chart == "bar":
                graph.gapWidth = 70
                if len(series)*(len(rows)-1)<=10 and all(
                        len(str(row[j-1]))<=8 for row in rows[1:] for j in series):
                    graph.dLbls=DataLabelList()
                    graph.dLbls.showVal=True
                    graph.dLbls.showLegendKey=False
            for j in series:
                graph.add_data(Reference(ws, min_col=j, min_row=1, max_row=len(rows)), titles_from_data=True)
            graph.set_categories(Reference(ws, min_col=1, min_row=2, max_row=len(rows)))
            for item, color in zip(graph.series, palette.series):
                props = item.graphicalProperties
                if chart == "line":
                    props.line.solidFill = color
                    props.line.width = 32000
                    item.smooth = False
                else:
                    props.solidFill = color
                    props.line.noFill = True
            # Keep compact reports legible when printed on a portrait page.
            if repair or span > 105 or (len(headers) <= 6 and sum(d.height for d in ws.row_dimensions.values()) < 340):
                start = len(rows) + 1 + bool(totals)
                if 58 <= sum(widths) <= 112:
                    graph.anchor = TwoCellAnchor(_from=AnchorMarker(col=0, row=start),
                                                 to=AnchorMarker(col=len(headers), row=start+16))
                    ws.add_chart(graph)
                else:
                    graph.width, graph.height = 16, 9
                    ws.add_chart(graph, f"A{start+1}")
            else:
                ws.add_chart(graph, f"{letter(len(headers)+2)}2")
    book.save(buffer)
    return len(book.worksheets)
