"""xlsx_reader.py: read the first sheet of an .xlsx file with the standard library only.

A Pipe runs under launchd with no pip packages (a missing PyYAML once hid ten
tasks from the Command Deck with exit 0), so this reads the zip and its XML
directly. It reads what an export from accounting or shop software holds:
text, numbers, booleans, and dates (a number whose cell style is a date
format). Formulas give their cached value. Anything it cannot read raises
XlsxError; it never guesses.

    rows = read_xlsx(path)   # [[cell, ...], ...], first row first
"""
import datetime
import re
import zipfile
import xml.etree.ElementTree as ET

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "rel": "http://schemas.openxmlformats.org/package/2006/relationships"}
R_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
# Built-in number formats that are dates or times (ECMA-376, 18.8.30).
DATE_FORMAT_IDS = set(range(14, 23)) | {27, 30, 36, 45, 46, 47, 50, 57}


class XlsxError(Exception):
    pass


def _col_index(ref):
    letters = re.match(r"([A-Z]+)", ref or "")
    if not letters:
        raise XlsxError("a cell without a reference")
    n = 0
    for ch in letters.group(1):
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _is_date_format(code):
    # Drop quoted text and [colour]/[$-locale] blocks, then look for date or
    # time letters. "0.00" is not a date; "dd/mm/yyyy" and "h:mm" are.
    code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", code or "")
    return bool(re.search(r"[dmyhs]", code, re.I)) and not re.fullmatch(r"[#0.,%\s]*", code)


def _serial_to_datetime(value, date1904):
    base = datetime.datetime(1904, 1, 1) if date1904 else datetime.datetime(1899, 12, 30)
    return base + datetime.timedelta(days=float(value))


def read_xlsx(path):
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise XlsxError("not a readable .xlsx file (%s)" % exc)
    with z:
        names = set(z.namelist())
        try:
            wb = ET.fromstring(z.read("xl/workbook.xml"))
        except KeyError:
            raise XlsxError("no workbook inside the file")
        pr = wb.find("m:workbookPr", NS)
        date1904 = pr is not None and pr.get("date1904") in ("1", "true")
        sheets = wb.findall("m:sheets/m:sheet", NS)
        if not sheets:
            raise XlsxError("the workbook has no sheet")
        rid = sheets[0].get(R_ID)
        target = None
        if "xl/_rels/workbook.xml.rels" in names:
            rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
            for rel in rels.findall("rel:Relationship", NS):
                if rel.get("Id") == rid:
                    target = rel.get("Target")
        if not target:
            raise XlsxError("cannot find the first sheet")
        target = target.lstrip("/")
        sheet_path = target if target.startswith("xl/") else "xl/" + target
        shared = []
        if "xl/sharedStrings.xml" in names:
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
                shared.append("".join(t.text or "" for t in si.iter("{%s}t" % NS["m"])))
        date_styles = set()
        if "xl/styles.xml" in names:
            st = ET.fromstring(z.read("xl/styles.xml"))
            custom = {int(f.get("numFmtId")): f.get("formatCode")
                      for f in st.findall("m:numFmts/m:numFmt", NS)}
            for i, xf in enumerate(st.findall("m:cellXfs/m:xf", NS)):
                fid = int(xf.get("numFmtId") or 0)
                if fid in DATE_FORMAT_IDS or (fid in custom and _is_date_format(custom[fid])):
                    date_styles.add(i)
        try:
            sheet = ET.fromstring(z.read(sheet_path))
        except KeyError:
            raise XlsxError("the first sheet is missing from the file")
        rows = []
        for row in sheet.findall("m:sheetData/m:row", NS):
            cells = {}
            for c in row.findall("m:c", NS):
                kind = c.get("t")
                v = c.find("m:v", NS)
                text = v.text if v is not None else None
                if kind == "s":
                    value = shared[int(text)] if text is not None else ""
                elif kind == "inlineStr":
                    value = "".join(t.text or "" for t in c.iter("{%s}t" % NS["m"]))
                elif kind == "b":
                    value = text == "1"
                elif kind in ("str", "e"):
                    value = text or ""
                elif text is None:
                    value = None
                else:
                    num = float(text)
                    if int(c.get("s") or 0) in date_styles:
                        value = _serial_to_datetime(num, date1904)
                    else:
                        value = int(num) if num.is_integer() and "." not in text and "E" not in text.upper() else num
                # Some writers leave out the cell reference: then cells sit in order.
                cells[_col_index(c.get("r")) if c.get("r") else (max(cells) + 1 if cells else 0)] = value
            if cells:
                width = max(cells) + 1
                rows.append([cells.get(i) for i in range(width)])
            else:
                rows.append([])
        return rows
