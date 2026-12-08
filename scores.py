"""Pure cardiac risk-score functions. All points/thresholds live in DEFAULT_SCORING_CONFIG."""
import copy
from datetime import datetime, timedelta

DEFAULT_SCORING_CONFIG = {
    "heart": {
        "age_bands": [[0, 0], [45, 1], [65, 2]],
        "rf_count_bands": [[0, 0], [1, 1], [3, 2]],
        "trop_ratio_low_max": 1.0,
        "trop_ratio_mid_max": 3.0,
        "bmi_obese_gt": 30,
        "risk_bands": [
            {"min": 0, "max": 3, "label": "Low risk", "level": "low"},
            {"min": 4, "max": 6, "label": "Moderate risk", "level": "moderate"},
            {"min": 7, "max": 10, "label": "High risk", "level": "high"},
        ],
    },
    "sveat": {
        "symptoms_points": {"1": 3, "2": 1, "3": -2, "0": 0},
        "hx_points": {"1": 2, "2": 2, "3": 1, "4": 2},
        "ecg_points": {"1": 3, "2": 2, "3": 1, "4": 1, "0": 0, "5": -2},
        "age_points": {"lt30": -1, "30_49": 0, "50_75": 1, "gt75": 2},
        "trop_ratio_multipliers": {"normal_max": 1, "low_max": 3, "high_min": 17.5},
        "trop_points": {"high": 5, "mid": 2, "low": 1, "normal_unclear": 0, "normal_gt4h": -2},
        "recent_event_days": 90,
        "cabg_years": 5,
        "constant_pain_hours": 4,
        "severe_pain_nrs_min": 7,
        "risk_bands": [
            {"min": -7, "max": 3, "label": "Low risk of 30-day MACE (score < 4)", "level": "low"},
            {"min": 4, "max": 15, "label": "High risk of 30-day MACE (score >= 4)", "level": "high"},
        ],
    },
    "grace": {
        "killip_points": {"1": 0, "2": 20, "3": 39, "4": 59},
        "sbp_bands": [[0, 58], [80, 53], [100, 43], [120, 34], [140, 24], [160, 10], [200, 0]],
        "hr_bands": [[0, 0], [50, 3], [70, 9], [90, 15], [110, 24], [150, 38], [200, 46]],
        "age_bands": [[0, 0], [30, 8], [40, 25], [50, 41], [60, 58], [70, 75], [80, 91], [90, 100]],
        "creat_bands": [[0, 1], [0.4, 4], [0.8, 7], [1.2, 10], [1.6, 13], [2.0, 21], [4.0, 28]],
        "arrest_points": 39,
        "st_deviation_points": 28,
        "enzymes_points": 14,
        "mortality_table": [[60, 0.2], [70, 0.3], [80, 0.4], [90, 0.6], [100, 0.8], [110, 1.1], [120, 1.6], [130, 2.1],
                            [140, 2.9], [150, 3.9], [160, 5.4], [170, 7.3], [180, 9.8], [190, 13], [200, 18], [210, 23],
                            [220, 29], [230, 36], [240, 44], [250, 52]],
    },
    "edacs": {
        "age_bands": [[18, 2], [46, 3], [51, 4], [56, 5], [61, 6], [66, 7], [71, 8], [76, 9], [81, 10], [86, 11]],
        "male_points": 6,
        "cad_or_rf_points": 4,
        "cad_or_rf_age_min": 18,
        "cad_or_rf_age_max": 50,
        "rf_count_min": 3,
        "diaphoresis_points": 3,
        "radiation_points": 5,
        "inspiration_points": -4,
        "palpation_points": -6,
        "low_risk_lt": 16,
    },
    "timi_ua": {"age_min": 65, "rf_count_min": 3, "point_each": 1},
    "ses": {"income_bands": []},
    "timi_stemi": {
        "age_65_74": 2, "age_ge75": 3, "dm_htn_angina": 1, "sbp_lt": 100, "sbp_points": 3,
        "hr_gt": 100, "hr_points": 2, "killip_2_4": 2, "weight_lt": 67, "weight_points": 1,
        "ant_ste_lbbb": 1, "delay_gt4h": 1,
    },
}

INPUT_LABELS = {
    "age": "Age", "sex": "Sex", "heart_history": "HEART history", "heart_ecg": "HEART ECG category",
    "htn": "Hypertension", "dm": "Diabetes", "dyslip": "Dyslipidemia", "smoker": "Current smoker (or quit <= 1 yr)",
    "fhx": "Family history of premature CAD", "bmi": "BMI", "athero": "Known atherosclerotic disease",
    "known_cad": "Known CAD (prior MI/PCI/CABG or stenosis >= 50%)", "stenosis50": "Known coronary stenosis >= 50%",
    "trop_0h": "0h troponin", "trop_1_2h": "1-2h troponin", "trop_3_6h": "3-6h troponin", "trop_url": "Troponin 99th percentile URL",
    "sveat_symptoms": "SVEAT symptoms", "sveat_hx": "SVEAT vascular history", "sveat_ecg_cat": "SVEAT ECG category",
    "sveat_trop_ratio": "Troponin ratio to 99th percentile URL", "hr": "Heart rate", "sbp": "Systolic BP", "creat": "Creatinine",
    "killip": "Killip class", "arrest": "Cardiac arrest at admission", "st_dev": "ST-segment deviation",
    "enzymes": "Elevated cardiac enzymes", "diaphoresis": "Diaphoresis", "radiation": "Radiation to arm/shoulder/neck/jaw",
    "pleuritic": "Pain with inspiration (pleuritic)", "palpation": "Pain reproduced by palpation",
    "new_ischemia": "New ischaemia on ECG", "aspirin_home": "Aspirin in prior 7 days (home)",
    "angina2": ">= 2 anginal episodes in 24 h", "st_dev05": "ST deviation >= 0.5 mm", "trop_pos": "Positive troponin",
    "weight": "Weight", "dm_htn_angina": "Diabetes, hypertension or angina history", "ant_ste_lbbb": "Anterior STE or LBBB",
    "delay4h": "Time to treatment > 4 h",
}

RF5 = ["htn", "dyslip", "dm", "smoker", "fhx"]


def get_config(override=None):
    cfg = copy.deepcopy(DEFAULT_SCORING_CONFIG)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(cfg.get(k), dict):
            cfg[k].update(v)
        else:
            cfg[k] = v
    for old in ("trop_normal_max_ngml", "trop_low_max_ngml", "trop_high_min_ngml"):
        cfg["sveat"].pop(old, None)
    return cfg


def _band(v, bands):
    pts = None
    for lo, p in bands:
        if v >= lo:
            pts = p
    return pts


def _blank(v):
    return v is None or v == "" or v == []


def _yn(v):
    return "Yes" if v else "No"


class _Score:
    def __init__(self, name):
        self.name, self.bd, self.missing, self.total = name, [], [], 0

    def add(self, comp, value, pts, missing=None):
        if pts is None:
            self.missing += missing or [comp]
        else:
            self.total += pts
        self.bd.append({"component": comp, "value": value, "points": pts})

    def need(self, inp, *keys):
        miss = [INPUT_LABELS.get(k, k) for k in keys if _blank(inp.get(k))]
        return miss

    def result(self, interp=None, **extra):
        complete = not self.missing
        out = {"name": self.name, "complete": complete, "total": self.total if complete else None,
               "partial_total": self.total, "missing": self.missing, "breakdown": self.bd,
               "interpretation": interp(self.total) if complete and interp else None}
        out.update(extra)
        return out


def _bands_interp(bands):
    def f(total):
        if not bands:
            return {"label": "Risk bands not configured", "level": "none"}
        for b in bands:
            if b["min"] <= total <= b["max"]:
                return {"label": b["label"], "level": b.get("level", "none")}
        return {"label": "Outside configured bands", "level": "none"}
    return f


def _count_flags(inp, keys):
    vals = [inp.get(k) for k in keys]
    return sum(1 for v in vals if v is True), [k for k, v in zip(keys, vals) if v is None]


def _max_trop(inp):
    vals = [inp.get(k) for k in ("trop_0h", "trop_1_2h", "trop_3_6h") if not _blank(inp.get(k))]
    return max(vals) if vals else None


# ---------------- HEART ----------------
def heart_score(inp, cfg=None):
    c = get_config(cfg)["heart"]
    s = _Score("HEART")
    for comp, key in (("History", "heart_history"), ("ECG", "heart_ecg")):
        v = inp.get(key)
        s.add(comp, v, None if _blank(v) else int(v), s.need(inp, key))
    age = inp.get("age")
    s.add("Age", age, None if _blank(age) else _band(age, c["age_bands"]), s.need(inp, "age"))
    flags = dict(inp)
    flags["obese"] = None if _blank(inp.get("bmi")) else inp["bmi"] > c["bmi_obese_gt"]
    keys = ["htn", "dm", "dyslip", "smoker", "obese", "fhx"]
    n, unknown = _count_flags(flags, keys)
    athero = inp.get("athero")
    label = f"{n} risk factor(s)" + (", known atherosclerotic disease" if athero else "")
    if athero is True or n >= 3:
        pts = 2
    elif not unknown and athero is False:
        pts = _band(n, c["rf_count_bands"])
    else:
        pts = None
    miss = [INPUT_LABELS.get("bmi" if k == "obese" else k) for k in unknown] + ([INPUT_LABELS["athero"]] if athero is None else [])
    s.add("Risk factors", label, pts, miss)
    mx, url = _max_trop(inp), inp.get("trop_url")
    if mx is None or _blank(url):
        s.add("Troponin", None, None, s.need(inp, "trop_url") + ([] if mx is not None else ["Troponin value (0h, 1-2h or 3-6h)"]))
    else:
        ratio = mx / url
        pts = 0 if ratio <= c["trop_ratio_low_max"] else 1 if ratio <= c["trop_ratio_mid_max"] else 2
        s.add("Troponin", f"{round(ratio, 2)}x URL", pts)
    return s.result(_bands_interp(c["risk_bands"]))


def heart_components(inp, cfg=None):
    """Return the 5 HEART component points (None when missing)."""
    r = heart_score(inp, cfg)
    return {b["component"]: b["points"] for b in r["breakdown"]}


# ---------------- SVEAT ----------------
def sveat_age_points(age, c):
    p = c["age_points"]
    if age > 75:
        return p["gt75"]
    if age >= 50:
        return p["50_75"]
    if age >= 30:
        return p["30_49"]
    return p["lt30"]


def sveat_score(inp, cfg=None):
    c = get_config(cfg)["sveat"]
    s = _Score("SVEAT")
    sym = inp.get("sveat_symptoms")
    s.add("Symptoms", sym, None if _blank(sym) else c["symptoms_points"].get(str(sym)), s.need(inp, "sveat_symptoms"))
    hx = inp.get("sveat_hx")
    s.add("History of vascular disease", hx, None if hx is None else sum(c["hx_points"].get(str(h), 0) for h in hx),
          [INPUT_LABELS["sveat_hx"]])
    ecg = inp.get("sveat_ecg_cat")
    s.add("ECG", ecg, None if _blank(ecg) else c["ecg_points"].get(str(ecg)), s.need(inp, "sveat_ecg_cat"))
    age = inp.get("age")
    s.add("Age", age, None if _blank(age) else sveat_age_points(age, c), s.need(inp, "age"))
    t = inp.get("sveat_trop_ratio")
    note = None
    label = "Troponin (assay-normalised adaptation)"
    if _blank(t):
        has_trop = _max_trop(inp) is not None
        note = ("No troponin value entered" if not has_trop else
                "No 99th percentile URL configured for this assay and sex (Registry settings: troponin reference table)")
        s.add(label, None, None, [INPUT_LABELS["sveat_trop_ratio"]])
    else:
        tp, m = c["trop_points"], c["trop_ratio_multipliers"]
        if t >= m["high_min"]:
            pts = tp["high"]
        elif t > m["low_max"]:
            pts = tp["mid"]
        elif t > m["normal_max"]:
            pts = tp["low"]
        else:
            pts = tp["normal_gt4h"] if inp.get("sveat_trop_normal_gt4h") is True else tp["normal_unclear"]
        s.add(label, f"{t}x URL", pts)
    return s.result(_bands_interp(c["risk_bands"]), troponin_note=note)


# ---------------- GRACE ----------------
def grace_mortality(total, table):
    if total <= table[0][0]:
        return {"pct": table[0][1], "display": f"<{table[0][1]}%"}
    if total >= table[-1][0]:
        return {"pct": table[-1][1], "display": f">={table[-1][1]}%"}
    for (x0, y0), (x1, y1) in zip(table, table[1:]):
        if x0 <= total <= x1:
            pct = round(y0 + (y1 - y0) * (total - x0) / (x1 - x0), 1)
            return {"pct": pct, "display": f"{pct}%"}
    return None


def grace_score(inp, cfg=None):
    c = get_config(cfg)["grace"]
    s = _Score("GRACE")
    for comp, key, bands in (("Age", "age", "age_bands"), ("Heart rate", "hr", "hr_bands"),
                             ("Systolic BP", "sbp", "sbp_bands"), ("Creatinine (mg/dL)", "creat", "creat_bands")):
        v = inp.get(key)
        s.add(comp, v, None if _blank(v) else _band(v, c[bands]), s.need(inp, key))
    k = inp.get("killip")
    s.add("Killip class", k, None if _blank(k) else c["killip_points"].get(str(k)), s.need(inp, "killip"))
    for comp, key, pk in (("Cardiac arrest at admission", "arrest", "arrest_points"),
                          ("ST-segment deviation", "st_dev", "st_deviation_points"),
                          ("Elevated cardiac enzymes", "enzymes", "enzymes_points")):
        v = inp.get(key)
        s.add(comp, None if v is None else _yn(v), None if v is None else (c[pk] if v else 0), s.need(inp, key))
    res = s.result()
    mort = grace_mortality(res["total"], c["mortality_table"]) if res["complete"] else None
    res["mortality"] = mort
    if mort:
        res["interpretation"] = {"label": f"Predicted in-hospital mortality {mort['display']}", "level": "none"}
    return res


# ---------------- EDACS ----------------
def edacs_score(inp, cfg=None):
    c = get_config(cfg)["edacs"]
    s = _Score("EDACS")
    age = inp.get("age")
    if _blank(age):
        s.add("Age", None, None, [INPUT_LABELS["age"]])
    elif age < 18:
        s.add("Age", age, None, ["Age must be >= 18"])
    else:
        s.add("Age", age, _band(age, c["age_bands"]))
    sex = inp.get("sex")
    s.add("Male sex", None if _blank(sex) else _yn(str(sex) == "1"),
          None if _blank(sex) else (c["male_points"] if str(sex) == "1" else 0), s.need(inp, "sex"))
    comp = "Known CAD or >= 3 risk factors (age 18-50 only)"
    if _blank(age):
        s.add(comp, None, None, [])
    elif not (c["cad_or_rf_age_min"] <= age <= c["cad_or_rf_age_max"]):
        s.add(comp, "Not applicable (age outside 18-50)", 0)
    else:
        n, unknown = _count_flags(inp, RF5)
        kc = inp.get("known_cad")
        if kc is True or n >= c["rf_count_min"]:
            s.add(comp, f"Known CAD: {_yn(kc)}; {n} risk factor(s)", c["cad_or_rf_points"])
        elif kc is False and n + len(unknown) < c["rf_count_min"]:
            s.add(comp, f"Known CAD: No; {n} risk factor(s)", 0)
        else:
            s.add(comp, None, None, [INPUT_LABELS[k] for k in unknown] + ([INPUT_LABELS["known_cad"]] if kc is None else []))
    for comp, key, pk in (("Diaphoresis", "diaphoresis", "diaphoresis_points"),
                          ("Pain radiates to arm, shoulder, neck or jaw", "radiation", "radiation_points"),
                          ("Pain occurred/worsened with inspiration", "pleuritic", "inspiration_points"),
                          ("Pain reproduced by palpation", "palpation", "palpation_points")):
        v = inp.get(key)
        s.add(comp, None if v is None else _yn(v), None if v is None else (c[pk] if v else 0), s.need(inp, key))
    ni = inp.get("new_ischemia")
    ecg_cond = "not_evaluable" if ni is None else ("not_met" if ni else "met")
    url, t0, t2 = inp.get("trop_url"), inp.get("trop_0h"), inp.get("trop_1_2h")
    if _blank(url) or _blank(t0) or _blank(t2):
        trop_cond = "not_evaluable"
    else:
        trop_cond = "met" if (t0 < url and t2 < url) else "not_met"
    conditions = [{"label": "No new ischaemia on ECG", "status": ecg_cond},
                  {"label": "Troponin at 0h and 2h below 99th percentile", "status": trop_cond}]

    def interp(total):
        if total >= c["low_risk_lt"] or "not_met" in (ecg_cond, trop_cond):
            return {"label": "Not low risk", "level": "high"}
        if "not_evaluable" in (ecg_cond, trop_cond):
            return {"label": "Not evaluable (low-risk conditions incomplete)", "level": "none"}
        return {"label": "Low risk", "level": "low"}
    return s.result(interp, conditions=conditions)


# ---------------- TIMI ----------------
def timi_ua_score(inp, cfg=None):
    c = get_config(cfg)["timi_ua"]
    p = c["point_each"]
    s = _Score("TIMI (UA/NSTEMI)")
    age = inp.get("age")
    s.add("Age >= 65", age, None if _blank(age) else (p if age >= c["age_min"] else 0), s.need(inp, "age"))
    n, unknown = _count_flags(inp, RF5)
    if n >= c["rf_count_min"]:
        s.add(">= 3 CAD risk factors", f"{n} risk factor(s)", p)
    elif n + len(unknown) < c["rf_count_min"]:
        s.add(">= 3 CAD risk factors", f"{n} risk factor(s)", 0)
    else:
        s.add(">= 3 CAD risk factors", None, None, [INPUT_LABELS[k] for k in unknown])
    for comp, key in (("Known coronary stenosis >= 50%", "stenosis50"), ("Aspirin use in past 7 days", "aspirin_home"),
                      (">= 2 anginal episodes in 24 h", "angina2"), ("ST deviation >= 0.5 mm", "st_dev05"),
                      ("Positive troponin", "trop_pos")):
        v = inp.get(key)
        s.add(comp, None if v is None else _yn(v), None if v is None else (p if v else 0), s.need(inp, key))
    return s.result(version="ua")


def timi_stemi_score(inp, cfg=None):
    c = get_config(cfg)["timi_stemi"]
    s = _Score("TIMI (STEMI)")
    age = inp.get("age")
    s.add("Age", age, None if _blank(age) else (c["age_ge75"] if age >= 75 else c["age_65_74"] if age >= 65 else 0), s.need(inp, "age"))
    v = inp.get("dm_htn_angina")
    s.add("Diabetes, hypertension or angina", None if v is None else _yn(v), None if v is None else (c["dm_htn_angina"] if v else 0), s.need(inp, "dm_htn_angina"))
    sbp = inp.get("sbp")
    s.add("SBP < 100", sbp, None if _blank(sbp) else (c["sbp_points"] if sbp < c["sbp_lt"] else 0), s.need(inp, "sbp"))
    hr = inp.get("hr")
    s.add("HR > 100", hr, None if _blank(hr) else (c["hr_points"] if hr > c["hr_gt"] else 0), s.need(inp, "hr"))
    k = inp.get("killip")
    s.add("Killip II-IV", k, None if _blank(k) else (c["killip_2_4"] if str(k) in ("2", "3", "4") else 0), s.need(inp, "killip"))
    w = inp.get("weight")
    s.add("Weight < 67 kg", w, None if _blank(w) else (c["weight_points"] if w < c["weight_lt"] else 0), s.need(inp, "weight"))
    for comp, key, pk in (("Anterior STE or LBBB", "ant_ste_lbbb", "ant_ste_lbbb"), ("Time to treatment > 4 h", "delay4h", "delay_gt4h")):
        v = inp.get(key)
        s.add(comp, None if v is None else _yn(v), None if v is None else (c[pk] if v else 0), s.need(inp, key))
    return s.result(version="stemi")


def timi_score(inp, cfg=None):
    return timi_stemi_score(inp, cfg) if inp.get("timi_version") == "stemi" else timi_ua_score(inp, cfg)


def compute_all(inp, cfg=None):
    return {"heart": heart_score(inp, cfg), "sveat": sveat_score(inp, cfg), "grace": grace_score(inp, cfg),
            "edacs": edacs_score(inp, cfg), "timi": timi_score(inp, cfg)}


# ---------------- Record -> inputs ----------------
def _num(v):
    if _blank(v):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _code(v):
    return None if _blank(v) else str(v)


def _flag(v, yes, no):
    c = _code(v)
    if c in yes:
        return True
    if c in no:
        return False
    return None


def _any_flag(vals):
    if any(v is True for v in vals):
        return True
    if all(v is False for v in vals):
        return False
    return None


def _d(v):
    try:
        return datetime.fromisoformat(str(v).replace(" ", "T")[:16]) if not _blank(v) else None
    except ValueError:
        return None


def derive_inputs(r, cfg=None):
    """Map a registry record to calculator inputs. Returns (inputs, suggestions)."""
    c = get_config(cfg)
    cb = lambda k: r.get(k) or []  # noqa: E731
    yn = lambda k: _flag(r.get(k), ("1",), ("0",))  # noqa: E731
    age = _num(r.get("age_years"))
    ste_terr, std = cb("ecg0_ste_terr"), _code(r.get("ecg0_std_type"))
    ste = any(x in ste_terr for x in ("1", "2", "3", "4", "5")) if ste_terr else None
    std_present = None if std is None else std != "0"
    blocks, twave = cb("ecg0_blocks"), cb("ecg0_twave")
    lvh, qrs, rhythm = yn("ecg0_lvh"), _num(r.get("ecg0_qrs_ms")), _code(r.get("ecg0_rhythm"))
    dyn = [_code(e.get("secg_dynamic_change")) for e in (r.get("serial_ecgs") or [])]
    dynamic = any(d in ("1", "2", "3") for d in dyn)
    st_dev = True if (ste or std_present) else (False if ste is False and std_present is False else None)

    heart_ecg_sugg = None
    if ste or std_present or "1" in blocks:
        heart_ecg_sugg = 2
    elif any(t != "0" for t in twave) or "2" in blocks or rhythm == "6" or lvh is True:
        heart_ecg_sugg = 1
    elif ste is False and std_present is False:
        heart_ecg_sugg = 0

    has_block = any(b != "0" for b in blocks)
    normal_ecg = (ste is False and std_present is False and not any(t != "0" for t in twave)
                  and not has_block and yn("ecg0_qwaves") is False and lvh is not True)
    sveat_ecg_sugg = None
    if dynamic:
        sveat_ecg_sugg = "1"
    elif (ste or std_present) and lvh is not True and (qrs is None or qrs < 120):
        sveat_ecg_sugg = "2"
    elif (ste or std_present or any(t != "0" for t in twave)) and (lvh is True or (qrs is not None and qrs >= 120) or has_block):
        sveat_ecg_sugg = "3"
    elif yn("ecg0_qwaves") is True:
        sveat_ecg_sugg = "4"
    elif normal_ecg and _code(r.get("symptom_course")) == "1" and (_num(r.get("cp_severity_nrs")) or 0) >= c["sveat"]["severe_pain_nrs_min"]:
        sveat_ecg_sugg = "5"
    elif ste is False and std_present is False:
        sveat_ecg_sugg = "0"

    enroll = _d(r.get("enroll_datetime")) or datetime.now()
    mi, pci, cabg = yn("pmh_prior_mi"), yn("pmh_prior_pci"), yn("pmh_prior_cabg")
    mi_d, pci_d, cabg_d = _d(r.get("pmh_prior_mi_date")), _d(r.get("pmh_prior_pci_date")), _d(r.get("pmh_prior_cabg_date"))
    recent = timedelta(days=c["sveat"]["recent_event_days"])
    recent_mi = bool(mi and mi_d and timedelta(0) <= enroll - mi_d < recent)
    recent_pci = bool(pci and pci_d and timedelta(0) <= enroll - pci_d < recent)
    old_cabg = bool(cabg and cabg_d and enroll - cabg_d > timedelta(days=365.25 * c["sveat"]["cabg_years"]))
    periph = yn("pmh_periph_carotid_revasc")
    hx = []
    if recent_mi or recent_pci:
        hx.append("1")
    if old_cabg:
        hx.append("2")
    if (mi and not recent_mi) or (pci and not recent_pci) or (cabg and not old_cabg):
        hx.append("3")
    if periph:
        hx.append("4")
    hx_known = all(v is not None for v in (mi, pci, cabg, periph))
    date_unknown = any("1" in cb(k) for k, flag in (("pmh_prior_mi_date_unk", mi), ("pmh_prior_pci_date_unk", pci), ("pmh_prior_cabg_date_unk", cabg)) if flag)
    sveat_hx_sugg = None if date_unknown else (hx if (hx or hx_known) else None)

    t0, t12, t36, url = _num(r.get("trop_0h_val")), _num(r.get("trop_1_2h_val")), _num(r.get("trop_3_6h_val")), _num(r.get("trop_url_value"))
    tvals = [t for t in (t0, t12, t36) if t is not None]
    trop_pos = None if (url is None or not tvals) else max(tvals) > url
    assay = _code(r.get("trop_assay_type"))
    sveat_trop_sugg = round(max(tvals) / url, 2) if (tvals and url) else None
    onset, draw = _d(r.get("ts_symptom_onset")), _d(r.get("ts_trop_draw_0h"))
    gt4h = bool(onset and draw and (draw - onset) > timedelta(hours=c["sveat"]["constant_pain_hours"])
                and _code(r.get("symptom_course")) == "1")

    htn = _flag(r.get("rf_htn"), ("1", "2"), ("0",))
    dm = _flag(r.get("rf_dm"), ("1", "2", "3"), ("0",))
    bmi = _num(r.get("calc_bmi"))
    athero = _any_flag([mi, pci, cabg, _flag(r.get("pmh_stroke_tia"), ("1", "2", "3"), ("0",)), yn("pmh_pad")])
    known_cad = _any_flag([mi, pci, cabg, yn("known_cad_stenosis_50")])
    home = cb("home_meds")
    assoc, rad, ch = cb("assoc_symptoms"), cb("cp_radiation"), cb("cp_character")
    stemi = _code(r.get("dx_acs_subtype")) == "1" or bool(ste)
    ant = True if ("1" in ste_terr or "1" in blocks or "2" in blocks) else (False if (ste_terr and blocks) else None)

    sv_sym = _code(r.get("sveat_symptoms"))
    sv_hx = r.get("sveat_hx") if r.get("sveat_hx") else sveat_hx_sugg
    sv_ecg = _code(r.get("sveat_ecg_cat")) or sveat_ecg_sugg
    sv_trop = sveat_trop_sugg
    inp = {
        "age": age, "sex": _code(r.get("bio_sex")),
        "heart_history": _num(r.get("heart_history")),
        "heart_ecg": _num(r.get("heart_ecg")) if not _blank(r.get("heart_ecg")) else heart_ecg_sugg,
        "htn": htn, "dm": dm, "dyslip": _flag(r.get("rf_dyslip"), ("1", "2"), ("0",)),
        "smoker": _flag(r.get("rf_tobacco"), ("1",), ("0", "2", "3")), "fhx": _flag(r.get("rf_fhx_cad"), ("1",), ("0",)),
        "bmi": bmi, "athero": athero, "known_cad": known_cad, "stenosis50": yn("known_cad_stenosis_50"),
        "trop_0h": t0, "trop_1_2h": t12, "trop_3_6h": t36, "trop_url": url, "trop_assay": assay,
        "sveat_symptoms": sv_sym, "sveat_hx": sv_hx, "sveat_ecg_cat": sv_ecg,
        "sveat_trop_ratio": sv_trop, "sveat_trop_normal_gt4h": False,
        "hr": _num(r.get("hr_bpm")), "sbp": _num(r.get("sbp_right")), "creat": _num(r.get("lab_creat")),
        "killip": _code(r.get("killip_class")), "arrest": yn("cardiac_arrest_admission"), "st_dev": st_dev,
        "enzymes": trop_pos,
        "diaphoresis": "1" in assoc, "radiation": any(x in rad for x in ("1", "2", "3", "4")),
        "pleuritic": "7" in ch, "palpation": "9" in ch,
        "new_ischemia": True if (heart_ecg_sugg == 2 or dynamic) else (False if heart_ecg_sugg is not None else None),
        "aspirin_home": ("1" in home) if home else None, "angina2": yn("angina_episodes_24h_ge2"),
        "st_dev05": st_dev, "trop_pos": trop_pos, "weight": _num(r.get("weight_kg")),
        "dm_htn_angina": True if (dm or htn) else None, "ant_ste_lbbb": ant, "delay4h": yn("time_to_treatment_gt4h"),
        "timi_version": "stemi" if stemi else "ua",
    }
    sugg = {"heart_ecg": heart_ecg_sugg, "sveat_ecg_cat": sveat_ecg_sugg, "sveat_hx": sveat_hx_sugg,
            "sveat_trop_ratio": sveat_trop_sugg, "sveat_trop_normal_gt4h": gt4h, "st_dev05": st_dev,
            "sveat_hx_note": "Date unknown: select manually" if date_unknown else None}
    return inp, sugg
