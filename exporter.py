import csv
import io
import zipfile

from openpyxl import Workbook

from dictionary import CSV_COLUMNS, FOLLOWUP_FORM

META_COLS = ["record_status", "created_by", "created_at", "updated_by", "updated_at"]


def _columns(fields, include_ids):
    cols = []
    for f in fields:
        if (f["identifier"] and not include_ids) or "@INTERNAL" in f["annotation"]:
            continue
        if f["type"] == "checkbox":
            prefix = next((a.split("=", 1)[1] for a in f["annotation"].split() if a.startswith("@EXPORTAS=")), f"{f['name']}___")
            cols += [(f, c["code"], f"{prefix}{c['code']}") for c in f["choices"]]
        else:
            cols.append((f, None, f["name"]))
    return cols


def _cell(f, code, rec, mode):
    v = rec.get(f["name"])
    if code is not None:
        checked = isinstance(v, list) and code in v
        return ("Checked" if checked else "Unchecked") if mode == "labelled" else (1 if checked else 0)
    if v is None or v == "":
        return ""
    if mode == "labelled" and f["choices"]:
        return next((c["label"] for c in f["choices"] if c["code"] == str(v)), v)
    return v


def _table(fields, records, mode, include_ids, lead=(), tail=META_COLS):
    cols = _columns(fields, include_ids)
    header = list(lead) + [c[2] for c in cols] + list(tail)
    rows = [[r.get(k, "") for k in lead] + [_cell(f, code, r, mode) for f, code, _ in cols] + [r.get(k, "") for k in tail]
            for r in records]
    return header, rows


def _dictionary_table(fields):
    header = CSV_COLUMNS + ["Source"]
    rows = []
    for f in fields:
        if f["type"] == "calc":
            choices = f["calculation"]
        elif f["type"] == "slider":
            choices = " | ".join(f["slider_labels"])
        elif f["type"] == "yesno":
            choices = ""
        else:
            choices = " | ".join(f"{c['code']}, {c['label']}" for c in f["choices"])
        rows.append([f["name"], f["form"], f["section_header"], f["type"], f["label"], choices, f["note"],
                     f["validation"], f["min"], f["max"], "y" if f["identifier"] else "", f["branching"],
                     "y" if f["required"] else "", "", "", "", "", f["annotation"],
                     "Added for score calculation" if f["source"] == "added" else "Data dictionary CSV"])
    return header, rows


def build_tables(fields, records, followups, mode, include_ids, serial_fields=()):
    pt_fields = [f for f in fields if f["form"] != FOLLOWUP_FORM]
    fu_fields = [f for f in fields if f["form"] == FOLLOWUP_FORM]
    serial = [{"registry_id": r["registry_id"], **e} for r in records for e in (r.get("serial_ecgs") or [])]
    return {
        "records": _table(pt_fields, records, mode, include_ids),
        "followups": _table(fu_fields, followups, mode, include_ids, lead=("registry_id",)),
        "serial_ecgs": _table(list(serial_fields), serial, mode, include_ids, lead=("registry_id", "ecg_no"), tail=()),
        "data_dictionary": _dictionary_table(list(fields) + list(serial_fields)),
    }


def _csv_bytes(header, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def build_export(fields, records, followups, fmt, mode, include_ids, stamp, serial_fields=()):
    tables = build_tables(fields, records, followups, mode, include_ids, serial_fields)
    base = f"cp_registry_{mode}_{stamp}"
    if fmt == "xlsx":
        wb = Workbook(write_only=True)
        for name, (header, rows) in tables.items():
            ws = wb.create_sheet(name)
            ws.append(header)
            for r in rows:
                ws.append(r)
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue(), f"{base}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, (header, rows) in tables.items():
            z.writestr(f"{name}.csv", _csv_bytes(header, rows))
    return buf.getvalue(), f"{base}_csv.zip", "application/zip"
