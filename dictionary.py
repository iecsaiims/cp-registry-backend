import csv
import math
import re
from datetime import datetime, date, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import dictionary_patch as dp

CSV_PATH = Path(__file__).parent / "data" / "ED_Chest_Pain_Registry_REDCap_Data_Dictionary.csv"
ADDED_NOTE = "Added for score calculation"
FOLLOWUP_FORM = "longitudinal_followup"
ELIG = "[elig_adult_cp] = '1'"

CSV_COLUMNS = [
    "Variable / Field Name", "Form Name", "Section Header", "Field Type", "Field Label",
    "Choices, Calculations, OR Slider Labels", "Field Note", "Text Validation Type OR Show Slider Number",
    "Text Validation Min", "Text Validation Max", "Identifier?", "Branching Logic (Show field only if...)",
    "Required Field?", "Custom Alignment", "Question Number (surveys only)", "Matrix Group Name",
    "Matrix Ranking?", "Field Annotation",
]


def parse_choices(raw, ftype):
    if ftype == "yesno":
        return [{"code": "1", "label": "Yes"}, {"code": "0", "label": "No"}]
    if ftype not in ("radio", "dropdown", "checkbox"):
        return []
    out = []
    for part in raw.split("|"):
        part = part.strip()
        if not part:
            continue
        code, _, label = part.partition(",")
        out.append({"code": code.strip(), "label": label.strip()})
    return out


def _row_to_field(row, order):
    ftype = row["Field Type"].strip()
    raw = row["Choices, Calculations, OR Slider Labels"].strip()
    return {
        "name": row["Variable / Field Name"].strip(),
        "form": row["Form Name"].strip(),
        "section_header": row["Section Header"].strip(),
        "type": ftype,
        "label": row["Field Label"].strip(),
        "choices": parse_choices(raw, ftype),
        "calculation": raw if ftype == "calc" else "",
        "slider_labels": [s.strip() for s in raw.split("|")] if ftype == "slider" else [],
        "note": row["Field Note"].strip(),
        "validation": row["Text Validation Type OR Show Slider Number"].strip(),
        "min": row["Text Validation Min"].strip(),
        "max": row["Text Validation Max"].strip(),
        "identifier": row["Identifier?"].strip().lower() == "y",
        "branching": row["Branching Logic (Show field only if...)"].strip(),
        "required": row["Required Field?"].strip().lower() == "y",
        "annotation": row["Field Annotation"].strip(),
        "source": "csv",
        "order": order,
    }


def parse_csv(path=CSV_PATH):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    return [_row_to_field(r, i) for i, r in enumerate(rows)]


def _added(name, form, ftype, label, after, branching=ELIG, choices="", validation="", vmin="", vmax="", note=""):
    return {
        "name": name, "form": form, "section_header": "", "type": ftype, "label": label,
        "choices": parse_choices(choices, ftype), "calculation": "", "slider_labels": [],
        "note": note or ADDED_NOTE, "validation": validation, "min": vmin, "max": vmax,
        "identifier": False, "branching": branching, "required": False,
        "annotation": ADDED_NOTE, "source": "added", "after": after,
    }


ADDED_FIELDS = [
    _added("angina_episodes_24h_ge2", "symptom_phenotype", "yesno", ">= 2 Anginal Episodes in the Prior 24 Hours?", "precip_factors", note=f"{ADDED_NOTE} (TIMI)"),
    _added("pmh_prior_pci_date", "risk_factors_pmh", "text", "Date of Most Recent Prior PCI", "pmh_prior_pci_details", branching="[pmh_prior_pci] = '1'", validation="date_ymd", note=f"YYYY-MM-DD. {ADDED_NOTE} (SVEAT)"),
    _added("known_cad_stenosis_50", "risk_factors_pmh", "yesno", "Known Coronary Stenosis >= 50% (Prior Angiography)?", "pmh_prior_cabg_date", note=f"{ADDED_NOTE} (EDACS, TIMI)"),
    _added("pmh_periph_carotid_revasc", "risk_factors_pmh", "yesno", "Prior Revascularization for Peripheral or Carotid Disease?", "pmh_pad", note=f"{ADDED_NOTE} (SVEAT)"),
    _added("cardiac_arrest_admission", "physical_exam", "yesno", "Cardiac Arrest at Admission?", "killip_class", note=f"{ADDED_NOTE} (GRACE)"),
    _added("ecg0_lvh", "ecg_serial", "yesno", "Initial ECG: Left Ventricular Hypertrophy (LVH)?", "ecg0_blocks", note=f"{ADDED_NOTE} (HEART, SVEAT)"),
    _added("sveat_symptoms", "risk_scores", "radio", "SVEAT: Symptoms", "grace_mort_pct",
           choices="1, Typical unstable angina pectoris | 2, Stable angina (CCS class I or II) | 3, Non-cardiac chest pain | 0, None of these", note=f"{ADDED_NOTE} (SVEAT)"),
    _added("sveat_hx", "risk_scores", "checkbox", "SVEAT: History of Vascular Disease", "sveat_symptoms",
           choices="1, Recent MI or PCI (< 90 days) | 2, CABG > 5 years ago | 3, Prior coronary event other than the above | 4, Prior revascularization for peripheral or carotid disease", note=f"{ADDED_NOTE} (SVEAT)"),
    _added("sveat_ecg_cat", "risk_scores", "radio", "SVEAT: ECG Category", "sveat_hx",
           choices="1, Dynamic or new ischemic ST/T changes | 2, ST depression of unknown duration without cause | 3, ST changes with LVH, IVCD, digitalis or metabolic issue | 4, Old Q wave (prior MI) or pre-existing ST changes | 0, No ST changes | 5, Normal ECG with severe ongoing chest pain", note=f"{ADDED_NOTE} (SVEAT)"),
    _added("sveat_trop_ngml", "risk_scores", "text", "SVEAT: Troponin I (conventional, ng/mL)", "sveat_ecg_cat", validation="number", vmin="0", vmax="1000", note=f"Conventional troponin I in ng/mL. {ADDED_NOTE} (SVEAT)"),
    _added("sveat_score", "risk_scores", "text", "SVEAT Score", "sveat_trop_ngml", validation="integer", vmin="-7", vmax="20", note=f"{ADDED_NOTE} (SVEAT)"),
    _added("time_to_treatment_gt4h", "ed_management", "yesno", "Time from Symptom Onset to Treatment > 4 Hours?", "door_to_needle_min", note=f"{ADDED_NOTE} (TIMI STEMI)"),
]


def build_fields():
    fields = parse_csv()
    for add in ADDED_FIELDS:
        idx = next(i for i, f in enumerate(fields) if f["name"] == add["after"])
        f = {k: v for k, v in add.items() if k != "after"}
        fields.insert(idx + 1, f)
    fields = dp.apply_patches(fields)
    LABELS.update({f["name"]: f["label"] for f in fields})
    for i, f in enumerate(fields):
        f["order"] = i
        f.setdefault("choice_info", {})
    return fields


def build_forms(fields):
    forms = []
    for f in fields:
        if not forms or forms[-1]["name"] != f["form"]:
            forms.append({"name": f["form"], "label": "", "fields": []})
        forms[-1]["fields"].append(f["name"])
        if not forms[-1]["label"] and f["section_header"]:
            forms[-1]["label"] = re.sub(r"^Section \d+:\s*", "", f["section_header"])
    for i, fm in enumerate(forms):
        fm["number"] = i + 1
        fm["repeating"] = fm["name"] == FOLLOWUP_FORM
    return forms


# ---------- Expression engine (branching + calc), no eval ----------

TOKEN_RE = re.compile(
    r"\s*(?:(?P<var>\[[A-Za-z0-9_]+(?:\([^)\]]*\))?\])|(?P<str>'[^']*'|\"[^\"]*\")|(?P<num>\d+(?:\.\d+)?)"
    r"|(?P<op><>|!=|>=|<=|=|>|<|\(|\)|\+|-|\*|/|\^|,)|(?P<id>[A-Za-z_]+))"
)


class ExprError(ValueError):
    pass


class Missing(Exception):
    pass


def tokenize(src):
    pos, out = 0, []
    src = src.strip()
    while pos < len(src):
        m = TOKEN_RE.match(src, pos)
        if not m or m.end() == pos:
            raise ExprError(f"Unexpected token at {pos}")
        pos = m.end()
        kind = m.lastgroup
        val = m.group(kind)
        if kind == "id" and val.lower() in ("and", "or"):
            out.append(("op", val.lower()))
        else:
            out.append((kind, val))
    return out


class Parser:
    def __init__(self, src):
        self.toks = tokenize(src)
        self.i = 0

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else (None, None)

    def take(self, val=None):
        tok = self.peek()
        if tok[0] is None or (val is not None and tok[1] != val):
            raise ExprError(f"Expected {val}")
        self.i += 1
        return tok

    def parse(self):
        node = self.or_expr()
        if self.i != len(self.toks):
            raise ExprError("Trailing tokens")
        return node

    def or_expr(self):
        node = self.and_expr()
        while self.peek() == ("op", "or"):
            self.take()
            node = ("or", node, self.and_expr())
        return node

    def and_expr(self):
        node = self.cmp()
        while self.peek() == ("op", "and"):
            self.take()
            node = ("and", node, self.cmp())
        return node

    def cmp(self):
        node = self.add()
        tok = self.peek()
        if tok[0] == "op" and tok[1] in ("=", "<>", "!=", ">", "<", ">=", "<="):
            self.take()
            node = ("cmp", tok[1], node, self.add())
        return node

    def add(self):
        node = self.mul()
        while self.peek()[0] == "op" and self.peek()[1] in ("+", "-"):
            op = self.take()[1]
            node = ("bin", op, node, self.mul())
        return node

    def mul(self):
        node = self.pow()
        while self.peek()[0] == "op" and self.peek()[1] in ("*", "/"):
            op = self.take()[1]
            node = ("bin", op, node, self.pow())
        return node

    def pow(self):
        node = self.unary()
        while self.peek() == ("op", "^"):
            self.take()
            node = ("bin", "^", node, self.unary())
        return node

    def unary(self):
        if self.peek() == ("op", "-"):
            self.take()
            return ("neg", self.unary())
        return self.primary()

    def primary(self):
        kind, val = self.peek()
        if kind == "num":
            self.take()
            return ("lit", val)
        if kind == "str":
            self.take()
            return ("lit", val[1:-1])
        if kind == "var":
            self.take()
            m = re.match(r"\[([A-Za-z0-9_]+)(?:\(([^)]*)\))?\]", val)
            return ("var", m.group(1), m.group(2))
        if kind == "id":
            self.take()
            self.take("(")
            args = [self.or_expr()]
            while self.peek() == ("op", ","):
                self.take()
                args.append(self.or_expr())
            self.take(")")
            return ("fn", val.lower(), args)
        if (kind, val) == ("op", "("):
            self.take()
            node = self.or_expr()
            self.take(")")
            return node
        raise ExprError("Unexpected token")


_AST_CACHE = {}


def parse_expr(src):
    if src not in _AST_CACHE:
        _AST_CACHE[src] = Parser(src).parse()
    return _AST_CACHE[src]


def referenced_vars(src):
    out = []

    def walk(n):
        if n[0] == "var":
            out.append(n[1])
        for c in n[1:]:
            if isinstance(c, tuple):
                walk(c)
            elif isinstance(c, list):
                for x in c:
                    walk(x)
    walk(parse_expr(src))
    return out


def _to_num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


def _is_blank(v):
    return v is None or v == "" or v == []


def parse_dt(v):
    s = str(v).strip().replace(" ", "T")
    if len(s) == 10:
        s += "T00:00"
    return datetime.fromisoformat(s[:16])


def round_half_up(x, n=0):
    f = 10 ** int(n)
    return math.copysign(math.floor(abs(x) * f + 0.5) / f, x)


def _var_value(ctx, name, code):
    v = ctx.get(name)
    if code is not None:
        return "1" if isinstance(v, list) and code in v else "0"
    if isinstance(v, list):
        return "" if not v else v[0]
    return "" if v is None else v


def _compare(op, a, b):
    na, nb = _to_num(a), _to_num(b)
    numeric = na is not None and nb is not None and a != "" and b != ""
    if op in ("=", "<>", "!="):
        eq = (na == nb) if numeric else (str(a) == str(b))
        return eq if op == "=" else not eq
    if not numeric:
        return False
    return {">": na > nb, "<": na < nb, ">=": na >= nb, "<=": na <= nb}[op]


def _eval(n, ctx, strict):
    t = n[0]
    if t == "lit":
        return n[1]
    if t == "var":
        v = _var_value(ctx, n[1], n[2])
        if strict and v == "":
            raise Missing(n[1])
        return v
    if t == "or":
        return bool(_eval(n[1], ctx, strict)) or bool(_eval(n[2], ctx, strict))
    if t == "and":
        return bool(_eval(n[1], ctx, strict)) and bool(_eval(n[2], ctx, strict))
    if t == "cmp":
        return _compare(n[1], _eval(n[2], ctx, False), _eval(n[3], ctx, False))
    if t == "neg":
        return -_num(_eval(n[1], ctx, strict))
    if t == "bin":
        a, b = _num(_eval(n[2], ctx, strict)), _num(_eval(n[3], ctx, strict))
        op = n[1]
        if op == "+":
            return a + b
        if op == "-":
            return a - b
        if op == "*":
            return a * b
        if op == "/":
            if b == 0:
                raise Missing("division by zero")
            return a / b
        return a ** b
    if t == "fn":
        name, args = n[1], n[2]
        if name == "datediff":
            d1, d2 = parse_dt(_eval(args[0], ctx, strict)), parse_dt(_eval(args[1], ctx, strict))
            unit = str(_eval(args[2], ctx, False)) if len(args) > 2 else "d"
            secs = abs((d2 - d1).total_seconds())
            return secs / {"s": 1, "m": 60, "h": 3600, "d": 86400, "y": 31536000}.get(unit, 86400)
        if name == "round":
            digits = _num(_eval(args[1], ctx, strict)) if len(args) > 1 else 0
            return round_half_up(_num(_eval(args[0], ctx, strict)), digits)
        if name == "abs":
            return abs(_num(_eval(args[0], ctx, strict)))
        raise ExprError(f"Unknown function {name}")
    raise ExprError("Bad node")


def _num(v):
    x = _to_num(v)
    if x is None:
        raise Missing("non-numeric")
    return x


def eval_branching(src, ctx):
    if not src:
        return True
    return bool(_eval(parse_expr(src), ctx, False))


def eval_calc(src, ctx):
    try:
        val = _num(_eval(parse_expr(src), ctx, True))
    except (Missing, ValueError, TypeError):
        return None
    if math.isnan(val) or math.isinf(val):
        return None
    return int(val) if float(val).is_integer() else round(val, 6)


def _calc_value(f, ctx, ses_bands):
    if "@SES" in f["annotation"]:
        return dp.ses_class(ctx, ses_bands)
    if any(t in f["annotation"] for t in dp.DERIVED_TAGS):
        return dp.derived(f, ctx)
    return eval_calc(f["calculation"], ctx)


def apply_logic(values, fields, parent=None, ses_bands=None):
    """Recompute calcs, clear hidden values; returns (values, visible_names)."""
    vals = dict(values)
    parent = parent or {}
    visible = set()
    for _ in range(10):
        changed = False
        ctx = {**parent, **vals}
        visible = set()
        for f in fields:
            name = f["name"]
            shown = eval_branching(f["branching"], ctx)
            if f["type"] == "calc":
                new = _calc_value(f, ctx, ses_bands) if shown else None
                if vals.get(name) != new:
                    vals[name] = new
                    ctx[name] = new
                    changed = True
            elif not shown and not _is_blank(vals.get(name)):
                vals[name] = [] if f["type"] == "checkbox" else None
                ctx[name] = vals[name]
                changed = True
            if shown:
                visible.add(name)
        if not changed:
            break
    return vals, visible


# ---------- Server-side validation ----------

def _check_range(f, x):
    if f["min"] != "" and x < float(f["min"]):
        return f"must be at least {f['min']}"
    if f["max"] != "" and x > float(f["max"]):
        return f"must be at most {f['max']}"
    return None


def coerce_value(f, v):
    """Returns (value, error)."""
    ftype = f["type"]
    if ftype == "checkbox":
        if v in (None, ""):
            return [], None
        if not isinstance(v, list):
            return None, "must be a list of choice codes"
        codes = [c["code"] for c in f["choices"]]
        vs = [str(x) for x in v]
        if any(x not in codes for x in vs):
            return None, "contains an invalid choice"
        none = next((c for c in f["choices"] if c["code"] == "0" and re.match(r"^(None|Normal|Not Done)\b", c["label"], re.I)), None)
        if none and "0" in vs and len(set(vs)) > 1:
            return None, f"cannot combine '{none['label']}' with other options"
        return [c for c in codes if c in vs], None
    if _is_blank(v):
        return None, None
    if ftype in ("radio", "dropdown", "yesno"):
        s = str(v)
        if s not in [c["code"] for c in f["choices"]]:
            return None, "is not a valid choice"
        return s, None
    val = f["validation"]
    if ftype == "slider" or val in ("integer", "number"):
        x = _to_num(v)
        if x is None:
            return None, "must be a number"
        if val == "integer" and not float(x).is_integer():
            return None, "must be a whole number"
        lo_hi = f if ftype != "slider" else {**f, "min": f["min"] or "0", "max": f["max"] or "10"}
        err = _check_range(lo_hi, x)
        if err:
            return None, err
        return (int(x) if float(x).is_integer() else x), None
    if val == "date_ymd":
        try:
            return date.fromisoformat(str(v)[:10]).isoformat(), None
        except ValueError:
            return None, "must be a date (YYYY-MM-DD)"
    if val == "datetime_ymd":
        try:
            return parse_dt(v).strftime("%Y-%m-%dT%H:%M"), None
        except ValueError:
            return None, "must be a date-time (YYYY-MM-DD HH:MM)"
    s = str(v)
    if len(s) > 1000:
        return None, "is too long"
    return s, None


IST = ZoneInfo("Asia/Kolkata")
LABELS = {}


def _fmt_time(v, full=False):
    s = str(v)
    if full:
        return s.replace("T", " ")[:16]
    return s[11:16] if len(s) > 10 else s


def time_errors(vals, by_name, visible, parent=None):
    """Future-time and chronological-order violations: list of {field, message}."""
    ctx = {**(parent or {}), **vals}
    errs = []
    now = datetime.now(IST).replace(tzinfo=None) + timedelta(minutes=2)
    for name in visible:
        f = by_name.get(name)
        if f and f["validation"] in ("date_ymd", "datetime_ymd") and not _is_blank(vals.get(name)):
            limit = now if f["validation"] == "datetime_ymd" else now.replace(hour=23, minute=59)
            if parse_dt(vals[name]) > limit:
                errs.append({"field": name, "message": f"{f['label']} cannot be in the future"})
    for r in dp.TIME_RULES:
        e, l = r["early"], r["late"]
        if e not in ctx or l not in ctx or _is_blank(ctx.get(e)) or _is_blank(ctx.get(l)):
            continue
        if r.get("unless") and eval_branching(r["unless"], ctx):
            continue
        fe, fl = by_name.get(e) or {"label": LABELS.get(e, e)}, by_name.get(l) or {"label": LABELS.get(l, l)}
        date_only = "date_ymd" in (fe.get("validation"), fl.get("validation"))
        de, dl = parse_dt(ctx[e]), parse_dt(ctx[l])
        if date_only:
            de, dl = de.date(), dl.date()
        if dl < de:
            if r.get("report") == "early" and e in by_name:
                errs.append({"field": e, "message": f"{fe.get('label', e)} cannot be after {fl.get('label', l)} ({_fmt_time(ctx[l], date_only)})"})
            elif l in by_name:
                errs.append({"field": l, "message": f"{fl.get('label', l)} cannot be before {fe.get('label', e)} ({_fmt_time(ctx[e], date_only)})"})
    return errs


def validate_values(incoming, fields, status, parent=None, existing=None, ses_bands=None):
    """Validate and normalise. Returns (values, errors, missing_required)."""
    by_name = {f["name"]: f for f in fields}
    errors = []
    vals = dict(existing or {})
    for k, v in (incoming or {}).items():
        f = by_name.get(k)
        if f is None:
            errors.append({"field": k, "message": "is not a registry field"})
            continue
        if f["type"] == "calc" or "@READONLY" in f["annotation"]:
            continue
        cv, err = coerce_value(f, v)
        if err:
            errors.append({"field": k, "message": f"{f['label']} {err}"})
        else:
            vals[k] = cv
    vals, visible = apply_logic(vals, fields, parent, ses_bands)
    errors += time_errors(vals, by_name, visible, parent)
    if "cc_primary" in visible and vals.get("cc_primary") and vals.get("cc_primary") not in (vals.get("cc") or []):
        errors.append({"field": "cc_primary", "message": "Primary chief complaint must be one of the ticked complaints"})
    missing = []
    if status == "complete":
        for f in fields:
            req = f["required"] or (f.get("required_if") and eval_branching(f["required_if"], {**(parent or {}), **vals}))
            if req and f["name"] in visible and _is_blank(vals.get(f["name"])):
                missing.append(f["name"])
        if "elig_adult_cp" in by_name and str(vals.get("elig_adult_cp")) == "0":
            errors.append({"field": "elig_adult_cp", "message": "Not eligible for registry: record cannot be marked complete"})
    return vals, errors, missing


def unresolved_branching_refs(fields):
    names = {f["name"] for f in fields}
    bad = []
    for f in fields:
        for src in (f["branching"], f["calculation"]):
            if src:
                bad += [(f["name"], v) for v in referenced_vars(src) if v not in names]
    return bad
