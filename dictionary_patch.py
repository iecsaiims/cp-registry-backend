"""v2 changes applied on top of the CSV dictionary (Part 1 change request). Declarative so later parts can extend it."""
import re
from datetime import datetime

ELIG = "[elig_adult_cp] = '1'"
YNU = [{"code": "1", "label": "Yes"}, {"code": "0", "label": "No"}, {"code": "99", "label": "Unknown"}]

FORM_ORDER = ["admin_temporal", "demographics", "risk_factors_pmh", "symptom_phenotype", "physical_exam", "ecg_serial",
              "biomarkers_diagnostics", "risk_scores", "ed_management", "disposition_diagnosis", "longitudinal_followup"]

REMOVE = {"waist_cm", "chief_complaint", "chief_complaint_other", "occupation_activity", "cardiac_arrest_rosc", "trop_99th_url",
          "pocus_lung_blines", "sveat_trop_ngml", "dx_mi_udmi_type", "timi_pre", "timi_post", "ecg1_performed", "ecg1_time", "ecg1_dynamic_change", "ecg2_performed", "ecg2_time", "ecg2_dynamic_change"}


def ch(s):
    out = []
    for part in s.split("|"):
        code, _, label = part.strip().partition(",")
        out.append({"code": code.strip(), "label": label.strip()})
    return out


def new(name, ftype, label, branching=ELIG, choices=None, validation="", vmin="", vmax="", note="", required=False, annotation="", section=""):
    return {"name": name, "form": "", "section_header": section, "type": ftype, "label": label, "choices": choices or [],
            "calculation": "", "slider_labels": [], "note": note, "validation": validation, "min": vmin, "max": vmax,
            "identifier": False, "branching": branching, "required": required, "annotation": annotation, "source": "csv"}


KUPPU_NOTE = "Modified Kuppuswamy scale: the option code equals the score points."
CC = ch("1, Chest Pain | 2, Dyspnea | 3, Syncope or Pre-syncope | 4, Palpitations | 5, Epigastric Discomfort | 6, Diaphoresis | 7, General Weakness | 8, Other")

MODIFY = {
    "education_level": {"choices": ch("7, Professional degree / Honours | 6, Graduate / Postgraduate | 5, Intermediate / Post-high-school diploma | 4, High school | 3, Middle school | 2, Primary school | 1, Illiterate"),
                        "note": KUPPU_NOTE + " Education: professional/honours 7, graduate/postgraduate 6, intermediate/diploma 5, high school 4, middle school 3, primary 2, illiterate 1."},
    "payer_status": {"note": "Payer is not scored in the Modified Kuppuswamy scale; SES class uses education, occupation and family income."},
    "pmh_hf": {"choices": ch("0, No | 1, HFrEF (LVEF <=40%) | 2, HFmrEF (LVEF 41-49%) | 3, HFpEF (LVEF >=50%) | 99, Unknown")},
    "pmh_baseline_lvef": {"branching": "[pmh_hf] <> '0' and [pmh_hf] <> '' and [pmh_hf] <> '99'"},
    "pmh_afib": {"choices": ch("0, No | 1, Paroxysmal | 2, Persistent | 3, Permanent | 99, Unknown"),
                 "choice_info": {"1": "Terminates spontaneously or with intervention within 7 days.",
                                 "2": "Continuous for more than 7 days, including episodes ended by cardioversion after 7 days or more.",
                                 "3": "Accepted by patient and clinician, with no further attempt at rhythm control."}},
    "pmh_ckd": {"choices": ch("0, No | 1, Stage 1-2 (eGFR >=60) | 2, Stage 3 (30-59) | 3, Stage 4 (15-29) | 4, Stage 5, not on dialysis (<15) | 5, Dialysis-dependent | 99, Unknown")},
    "pmh_base_creat": {"branching": "[pmh_ckd] <> '0' and [pmh_ckd] <> '' and [pmh_base_creat_na(1)] <> '1'"},
    "pmh_prior_mi_date": {"branching": "[pmh_prior_mi] = '1' and [pmh_prior_mi_date_unk(1)] <> '1'"},
    "pmh_prior_pci_date": {"branching": "[pmh_prior_pci] = '1' and [pmh_prior_pci_date_unk(1)] <> '1'"},
    "pmh_prior_cabg_date": {"branching": "[pmh_prior_cabg] = '1' and [pmh_prior_cabg_date_unk(1)] <> '1'"},
    "cp_location": {"type": "checkbox", "append_choices": "98, Other"},
    "assoc_symptoms": {"append_choices": "98, Other"},
    "precip_factors": {"append_choices": "98, Other"},
    "home_meds": {"append_choices": "98, Other"},
    "exam_lungs": {"append_choices": "6, Absent Air Entry (e.g. pneumothorax) | 7, Bronchial Breathing | 98, Other",
                   "note": "Tick each finding, then mark the zones on each side. Bilateral/unilateral is derived automatically."},
    "ecg0_rhythm": {"append_choices": "98, Other"},
    "ecg0_qtc_ms": {"label": "Initial ECG: QT/QTc Interval (ms)"},
    "ecg0_lvh": {"type": "calc", "annotation": "@HASCODE=ecg0_chamber:1 @HIDDEN", "calculation": "",
                 "note": "Derived from Chamber enlargement = LVH (kept for score calculation)."},
    "pocus_pericard_eff": {"choices": ch("0, None | 1, Small (<10 mm) | 2, Moderate (10-20 mm) | 3, Large (>20 mm)")},
    "trop_assay_type": {"required": False, "branching": ELIG + " and [trop_not_done(1)] <> '1'",
                        "required_if": "[trop_0h_val] <> '' or [trop_1_2h_val] <> '' or [trop_3_6h_val] <> ''",
                        "note": "Required only when any troponin value is entered."},
    "trop_0h_val": {"required": False, "branching": ELIG + " and [trop_not_done(1)] <> '1'", "label": "0-Hour Troponin Value"},
    "trop_1_2h_val": {"branching": ELIG + " and [trop_not_done(1)] <> '1'", "label": "1-Hour / 2-Hour Troponin Value", "annotation": "@INTABLE"},
    "trop_1_2h_time": {"annotation": "@INTABLE"},
    "trop_3_6h_val": {"branching": ELIG + " and [trop_not_done(1)] <> '1'", "label": "3-Hour / 6-Hour Troponin Value", "annotation": "@INTABLE"},
    "trop_3_6h_time": {"annotation": "@INTABLE"},
    "calc_trop_abs_delta": {"branching": ELIG + " and [trop_not_done(1)] <> '1'", "annotation": "@TROPDELTA=abs @HIDDEN",
                            "calculation": "", "note": "Latest available minus earliest available troponin.", "label": "Calculated Absolute Troponin Delta (assay unit)"},
    "calc_trop_rel_delta": {"branching": ELIG + " and [trop_not_done(1)] <> '1'", "annotation": "@TROPDELTA=rel @HIDDEN",
                            "calculation": "", "note": "(Latest - earliest) / earliest x 100."},
    "dx_category": {"section_header": "Final Adjudicated Diagnosis"},
    "wells_pe_score": {"type": "calc", "validation": "", "annotation": "@WELLS", "label": "Wells Score for PE (auto total)",
                       "note": "Three-tier: <2 low, 2-6 moderate, >6 high. Two-tier: <=4 PE unlikely, >4 PE likely."},
    "add_rs_score": {"type": "calc", "choices": [], "annotation": "@ADDRS", "label": "ADD-RS (auto: number of risk groups with at least one item, 0-3)",
                     "note": "0 low, 1 intermediate, >=2 high."},
    "time_to_treatment_gt4h": {"type": "calc", "annotation": "@GT4H", "label": "Time from Symptom Onset to Treatment > 4 Hours (auto)",
                               "note": "Yes when onset-to-treatment exceeds 240 minutes; blank when no lysis or wire-crossing time exists."},
    "door_to_needle_min": {"type": "calc", "validation": "", "calculation": "datediff([ts_door_triage], [ts_lysis], 'm', 'ymd')",
                           "branching": "[fibrinolysis_given] = '1' and [ts_lysis] <> '' and [ts_door_triage] <> ''", "label": "Door-to-Needle Time (minutes, auto)"},
    "ed_aspirin": {"append_choices": "3, No (already received aspirin outside / pre-hospital)"},
    "ed_p2y12": {"choices": ch("0, None | 1, Ticagrelor | 2, Clopidogrel | 3, Prasugrel | 98, Other"), "label": "ED P2Y12 Inhibitor (drug)"},
    "ed_vasopressors": {"append_choices": "5, Adrenaline"},
    "reperfusion_90min": {"note": "Clinician confirms the final Yes/No. Suggested Yes when ST resolution >=50% is ticked."},
    "cag_culprit": {"type": "checkbox", "append_choices": "98, No culprit identified", "label": "Culprit Vessel(s)"},
    "cag_intervention": {"append_choices": "98, Other"},
    "discharge_meds": {"append_choices": "98, Other"},
    "fu_timepoint": {"choices": ch("5, 7-Day | 1, 30-Day | 2, 90-Day | 3, 6-Month | 4, 1-Year")},
}
for _n in ("ntprobnp_val", "ddimer_val", "poc_lactate", "hscrp_val", "lab_hb", "lab_wbc", "lab_plt", "lab_creat", "lab_egfr", "lab_urea", "lab_na", "lab_k",
           "lab_rbs", "lab_hba1c", "lab_tc", "lab_ldl", "lab_hdl", "lab_tg", "lab_inr", "lab_tsh"):
    MODIFY[_n] = {"annotation": "@LABTABLE"}
for _n in ("pmh_prior_mi", "pmh_prior_pci", "pmh_prior_cabg", "pmh_pad", "pmh_vte", "pmh_aortic", "pmh_copd_asthma", "pmh_malignancy", "pmh_autoimmune"):
    MODIFY[_n] = {"type": "radio", "choices": YNU}

UNK = ch("1, Date unknown")
ZONE_CHOICES = [{"code": f"{s}{z}", "label": f"{'Right' if s == 'R' else 'Left'} Z{z}"} for s in "RL" for z in range(1, 5)]
LUNG_FINDINGS = [(c["code"], c["label"]) for c in ch("1, Clear | 2, Bibasilar Rales | 3, Diffuse Crackles | 4, Wheezing | 5, Diminished Breath Sounds | "
                                                     "6, Absent Air Entry (e.g. pneumothorax) | 7, Bronchial Breathing | 98, Other")]


def arrest_fields(p, cond, calc_name, ih=False):
    b = lambda extra="": cond + extra  # noqa: E731
    out = [] if ih else [new(f"{p}setting", "radio", "Arrest setting", cond, ch("1, Out-of-hospital | 2, In ED"))]
    out += [new(f"{p}witnessed", "radio", "Witnessed arrest", cond, YNU),
            new(f"{p}bystander_cpr", "radio", "Bystander CPR", cond, YNU),
            new(f"{p}first_rhythm", "radio", "First monitored rhythm", cond, ch("1, VF / pulseless VT | 2, PEA | 3, Asystole | 99, Unknown")),
            new(f"{p}time", "text", "Arrest date-time", cond, validation="datetime_ymd"),
            new(f"{p}rosc", "yesno", "ROSC achieved", cond, ch("1, Yes | 0, No")),
            new(f"{p}rosc_time", "text", "ROSC date-time", b(f" and [{p}rosc] = '1'"), validation="datetime_ymd"),
            new(f"{p}shocks", "text", "Number of shocks", cond, validation="integer", vmin="0", vmax="100"),
            new(f"{p}adrenaline_doses", "text", "Number of adrenaline doses", cond, validation="integer", vmin="0", vmax="100"),
            new(f"{p}airway", "yesno", "Airway secured", cond, ch("1, Yes | 0, No")),
            new(f"{p}gcs", "text", "Post-ROSC GCS (3-15)", b(f" and [{p}rosc] = '1'"), validation="integer", vmin="3", vmax="15"),
            new(f"{p}ttm", "yesno", "Targeted temperature management", b(f" and [{p}rosc] = '1'"), ch("1, Yes | 0, No"))]
    c = new(calc_name, "calc", "Arrest to ROSC (min, auto)", f"[{p}time] <> '' and [{p}rosc_time] <> ''")
    c["calculation"] = f"datediff([{p}time], [{p}rosc_time], 'm', 'ymd')"
    out.append(c)
    out[0]["section_header"] = "In-hospital Cardiac Arrest Details" if ih else "Arrest Details"
    return out


_lung = [new("exam_lungs_other", "text", "Other lung finding", "[exam_lungs(98)] = '1'")]
for _c, _l in LUNG_FINDINGS:
    _lung += [new(f"exam_lung_{_c}_zones", "checkbox", f"{_l}: zones", f"[exam_lungs({_c})] = '1'", ZONE_CHOICES, annotation="@ZONES"),
              new(f"exam_lung_{_c}_side", "calc", f"{_l}: side (auto)", f"[exam_lungs({_c})] = '1'", annotation=f"@SIDE=exam_lung_{_c}_zones")]
_lung[-1]["note"] = ""
P = "[pocus_performed] = '1'"
E0 = ELIG
OMI_CHOICES = ch("1, Hyperacute T waves | 2, De Winter pattern | 3, Aslanger pattern | 4, South African flag sign | 5, New-onset RBBB and LAFB | "
                 "6, Posterior OMI | 7, Terminal QRS distortion | 8, Modified Sgarbossa-Smith criteria | 9, Precordial swirl | 10, Northern OMI | "
                 "11, Reperfusion patterns (Wellens) | 98, Other")
ECG_NEW = {
    "ecg0_adequate": new("ecg0_adequate", "yesno", "Initial ECG: Technically adequate?", E0, ch("1, Yes | 0, No")),
    "ecg0_inadequate_reason": new("ecg0_inadequate_reason", "radio", "Initial ECG: Reason not adequate", "[ecg0_adequate] = '0'",
                                  ch("1, Artefact | 2, Lead misplacement | 3, Baseline wander | 98, Other")),
    "ecg0_inadequate_other": new("ecg0_inadequate_other", "text", "Initial ECG: Other reason", "[ecg0_inadequate_reason] = '98'"),
    "ecg0_rhythm_other": new("ecg0_rhythm_other", "text", "Initial ECG: Other rhythm", "[ecg0_rhythm] = '98'"),
    "ecg0_pr_ms": new("ecg0_pr_ms", "text", "Initial ECG: PR Interval (ms)", E0, validation="integer", vmin="0", vmax="1000"),
    "ecg0_chamber": new("ecg0_chamber", "checkbox", "Initial ECG: Chamber Enlargement", E0, ch("0, None | 1, LVH | 2, RVH | 3, LA enlargement | 4, RA enlargement")),
    "ecg0_avb_degree": new("ecg0_avb_degree", "radio", "Initial ECG: AV Block Degree", "[ecg0_blocks(6)] = '1'", ch("1, 1st degree | 2, 2nd degree | 3, 3rd degree")),
    "ecg0_dx": new("ecg0_dx", "checkbox", "Initial ECG: Specific Diagnoses", E0,
                   ch("1, STEMI pattern | 2, NSTE-ACS pattern | 3, De Winter | 4, Wellens | 5, Hyperacute T waves | 6, Pericarditis pattern | "
                      "7, PE pattern (S1Q3T3, RV strain) | 8, Brugada pattern | 9, Hyperkalaemia pattern | 98, Other")),
    "ecg0_dx_other": new("ecg0_dx_other", "text", "Initial ECG: Other diagnosis", "[ecg0_dx(98)] = '1'"),
    "ecg0_omi": new("ecg0_omi", "yesno", "Initial ECG: Any OMI pattern?", E0, ch("1, Yes | 0, No"), annotation="@OMIGUIDE"),
    "ecg0_omi_patterns": new("ecg0_omi_patterns", "checkbox", "Initial ECG: OMI patterns", "[ecg0_omi] = '1'", OMI_CHOICES),
    "ecg0_omi_other": new("ecg0_omi_other", "text", "Initial ECG: Other OMI pattern", "[ecg0_omi_patterns(98)] = '1'"),
    "ecg0_other_findings": new("ecg0_other_findings", "text", "Initial ECG: Other abnormal findings", E0),
}
ECG0_ORDER = [
    ("", ["ecg0_adequate", "ecg0_inadequate_reason", "ecg0_inadequate_other", "ecg0_rhythm", "ecg0_rhythm_other", "ecg0_rate", "ecg0_axis"]),
    ("Intervals & Chamber Enlargement", ["ecg0_pr_ms", "ecg0_qrs_ms", "ecg0_qtc_ms", "ecg0_chamber", "ecg0_lvh"]),
    ("Conduction Blocks", ["ecg0_blocks", "ecg0_avb_degree"]),
    ("Ischaemia", ["ecg0_ste_terr", "ecg0_ste_max_mm", "ecg0_std_type", "ecg0_std_leads", "ecg0_twave", "ecg0_qwaves", "ecg0_qwave_leads", "ecg0_sgarbossa"]),
    ("Specific Diagnoses & OMI", ["ecg0_dx", "ecg0_dx_other", "ecg0_omi", "ecg0_omi_patterns", "ecg0_omi_other", "ecg0_other_findings"]),
]
WELLS_POINTS = {"1": 3, "2": 3, "3": 1.5, "4": 1.5, "5": 1.5, "6": 1, "7": 1}
WELLS = ch("1, Clinical signs of DVT (+3) | 2, PE is the most likely or equally likely diagnosis (+3) | 3, Heart rate >100 (+1.5) | "
           "4, Immobilisation >=3 days or surgery in previous 4 weeks (+1.5) | 5, Previous DVT/PE (+1.5) | 6, Haemoptysis (+1) | "
           "7, Malignancy (treatment within 6 months or palliative) (+1) | 0, None of these")
ADDRS_GROUPS = [
    ("addrs_conditions", "ADD-RS high-risk conditions", "1, Marfan syndrome or connective tissue disease | 2, Family history of aortic disease | "
     "3, Known aortic valve disease | 4, Recent aortic manipulation | 5, Known thoracic aortic aneurysm | 0, None"),
    ("addrs_pain", "ADD-RS high-risk pain features", "1, Abrupt onset | 2, Severe intensity | 3, Ripping or tearing quality | 0, None"),
    ("addrs_exam", "ADD-RS high-risk examination features", "1, Pulse deficit or systolic BP difference | 2, Focal neurological deficit with pain | "
     "3, New aortic regurgitation murmur with pain | 4, Hypotension or shock | 0, None"),
]
TIMI_FLOW = ch("0, TIMI 0 | 1, TIMI 1 | 2, TIMI 2 | 3, TIMI 3")
VESSELS = ch("1, LMCA | 2, LAD | 3, LCx | 4, RCA | 5, Ramus | 6, Graft")
_timi = []
for _v in VESSELS:
    for _k, _l in (("pre", "Pre-PCI"), ("post", "Post-PCI")):
        _timi.append(new(f"timi_{_k}_{_v['code']}", "radio", f"{_l} TIMI Flow: {_v['label']}", f"[cag_culprit({_v['code']})] = '1'", TIMI_FLOW, annotation="@TIMITABLE"))
D1 = "[dx_category] = '1'"
UDMI = [
    new("dx_mi_5udmi", "radio", "Fifth Universal Definition of MI (2026) Classification", D1,
        ch("1, Primary MI | 2, Secondary MI | 3, Procedure-related MI | 4, Acute myocardial injury (not MI) | "
           "5, Myocardial injury with non-obstructive coronary arteries (provisional, cause pending) | 99, N/A (unstable angina)")),
    new("dx_mi_primary_cause", "radio", "Primary MI mechanism", "[dx_mi_5udmi] = '1'",
        ch("1, Plaque rupture or erosion (atherothrombosis) | 2, Spontaneous coronary artery dissection | 3, Coronary vasospasm | 4, Coronary embolism | "
           "5, Stent thrombosis or restenosis >30 days after the procedure | 6, Graft failure >30 days after surgery | 7, Other / undetermined")),
    new("dx_mi_secondary_cond", "checkbox", "Secondary MI: acute precipitating condition", "[dx_mi_5udmi] = '2'",
        ch("1, Tachyarrhythmia | 2, Bradyarrhythmia | 3, Severe hypotension / shock | 4, Severe hypertension | 5, Hypoxaemia / respiratory failure | "
           "6, Severe anaemia | 7, Sepsis | 98, Other")),
    new("dx_mi_secondary_other", "text", "Other precipitating condition", "[dx_mi_secondary_cond(98)] = '1'"),
    new("dx_mi_proc_type", "radio", "Procedure-related MI: procedure", "[dx_mi_5udmi] = '3'", ch("1, PCI-related | 2, CABG-related | 3, Other cardiac procedure"),
        note="Procedure-related MI requires MI within 30 days of the procedure."),
    new("dx_mi_proc_date", "text", "Procedure date", "[dx_mi_5udmi] = '3'", validation="date_ymd"),
]
_dpd = new("calc_mi_proc_days", "calc", "Days from procedure to index presentation (must be <=30)", "[dx_mi_proc_date] <> '' and [ts_door_triage] <> ''")
_dpd["calculation"] = "round(datediff([dx_mi_proc_date], [ts_door_triage], 'd', 'ymd'), 0)"
UDMI.append(_dpd)
UDMI_FIELDS = ("dx_mi_5udmi", "dx_mi_primary_cause", "dx_mi_secondary_cond", "dx_mi_proc_type")
SERIAL_FORM = "serial_ecg"
SERIAL_FIELDS = []
SERIAL_HEAD = ["secg_time", "secg_reason", "secg_reason_other", "secg_dynamic_change"]
INSERT_AFTER = {
    "education_level": [new("occupation_type", "dropdown", "Occupation (Modified Kuppuswamy)", choices=ch("10, Professional | 6, Semi-professional | 5, Clerical / Shop owner / Farm owner | 4, Skilled worker | 3, Semi-skilled worker | 2, Unskilled worker | 1, Unemployed"),
                            note=KUPPU_NOTE + " Occupation: professional 10, semi-professional 6, clerical/shop/farm owner 5, skilled 4, semi-skilled 3, unskilled 2, unemployed 1."),
                        new("family_income_monthly_inr", "text", "Total Family Income per Month (INR)", validation="number", vmin="0", vmax="100000000",
                            note="Optional. Used for the Kuppuswamy income points (bands set by Faculty in Score settings)."),
                        new("calc_ses_class", "calc", "Socioeconomic Class (Modified Kuppuswamy, auto)", annotation="@SES",
                            note="Education + occupation + income points: Upper 26-29, Upper-middle 16-25, Lower-middle 11-15, Upper-lower 5-10, Lower <5."),
                        new("physical_activity_level", "radio", "Usual Physical Activity (before this illness)", choices=ch("1, Sedentary | 2, Moderate | 3, Heavy"))],
    "pmh_prior_mi_date": [new("pmh_prior_mi_date_unk", "checkbox", "Prior MI date", "[pmh_prior_mi] = '1'", choices=UNK)],
    "pmh_prior_pci_date": [new("pmh_prior_pci_date_unk", "checkbox", "Prior PCI date", "[pmh_prior_pci] = '1'", choices=UNK)],
    "pmh_prior_cabg_date": [new("pmh_prior_cabg_date_unk", "checkbox", "Prior CABG date", "[pmh_prior_cabg] = '1'", choices=UNK)],
    "pmh_base_creat": [new("pmh_base_creat_na", "checkbox", "Baseline creatinine", "[pmh_ckd] <> '0' and [pmh_ckd] <> ''", choices=ch("1, N/A / not available"))],
    "home_meds": [new("home_meds_other", "text", "Other home medication(s)", "[home_meds(98)] = '1'")],
    "cp_location": [new("cp_location_other", "text", "Other pain location", "[cp_location(98)] = '1'")],
    "symptom_course": [new("symptom_course_details", "text", "Symptom course details", "[symptom_course] <> ''")],
    "assoc_symptoms": [new("assoc_symptoms_other", "text", "Other associated symptom(s)", "[assoc_symptoms(98)] = '1'")],
    "precip_factors": [new("precip_factors_other", "text", "Other precipitating factor(s)", "[precip_factors(98)] = '1'"),
                       new("relieving_factors", "text", "Relieving Factors", annotation="@QUICKFILL=Rest|Nitroglycerin|Antacid|Position change|None")],
    "cardiac_arrest_admission": arrest_fields("arrest_", "[cardiac_arrest_admission] = '1'", "calc_arrest_to_rosc_min"),
    "inhosp_complications": arrest_fields("arrest_ih_", "[inhosp_complications(4)] = '1'", "calc_arrest_ih_to_rosc_min", ih=True),
    "exam_lungs": _lung,
    "sveat_ecg_cat": [new("sveat_trop_ratio", "calc", "SVEAT troponin: highest value / 99th percentile URL (assay-normalised adaptation)", annotation="@TROPRATIO")],
    "ed_aspirin_time": [new("ed_aspirin_pre_place", "text", "Pre-hospital aspirin: where given", "[ed_aspirin] = '3'"),
                        new("ed_aspirin_pre_dose", "text", "Pre-hospital aspirin dose (mg)", "[ed_aspirin] = '3'", validation="integer", vmin="0", vmax="1000"),
                        new("ed_aspirin_pre_time", "text", "Pre-hospital aspirin: approximate time", "[ed_aspirin] = '3'", validation="datetime_ymd")],
    "ed_p2y12": [new("ed_p2y12_other", "text", "Other P2Y12 inhibitor", "[ed_p2y12] = '98'"),
                 new("ed_p2y12_dose", "text", "P2Y12 dose", "[ed_p2y12] <> '0' and [ed_p2y12] <> ''")],
    "ed_anticoag": [new("ed_anticoag_dose", "text", "Anticoagulation dose / regimen (e.g. bolus + infusion)", "[ed_anticoag] <> '0' and [ed_anticoag] <> ''")],
    "fibrinolytic_agent": [new("fibrinolysis_dose", "text", "Fibrinolytic dose (with units)", "[fibrinolysis_given] = '1'"),
                           new("ts_lysis", "text", "Time of Lysis", "[fibrinolysis_given] = '1'", validation="datetime_ymd")],
    "cag_culprit": _timi,
    "cag_intervention": [new("cag_intervention_other", "text", "Other revascularisation strategy", "[cag_intervention] = '98'")],
    "dx_acs_subtype": UDMI,
    "discharge_meds": [new("discharge_meds_other", "text", "Other discharge medications", "[discharge_meds(98)] = '1'")],
    "trop_assay_type": [new("trop_url_value", "text", "99th Percentile URL (snapshot from Faculty table)", ELIG + " and [trop_not_done(1)] <> '1'",
                            validation="number", annotation="@READONLY @HIDDEN"),
                        new("trop_url_unit", "text", "99th Percentile URL unit (snapshot)", ELIG + " and [trop_not_done(1)] <> '1'", annotation="@READONLY @HIDDEN"),
                        new("trop_url_assay", "text", "Troponin assay (snapshot)", ELIG + " and [trop_not_done(1)] <> '1'", annotation="@READONLY @HIDDEN"),
                        new("trop_url_key", "text", "URL snapshot key (assay|sex)", ELIG + " and [trop_not_done(1)] <> '1'", annotation="@READONLY @HIDDEN @INTERNAL")],
    "pocus_pericard_eff": [new("pocus_pericard_depth_mm", "text", "Pericardial effusion: measured depth (mm)", "[pocus_pericard_eff] <> '0' and [pocus_pericard_eff] <> ''",
                               validation="number", vmin="0", vmax="80")],
    "pocus_intimal_flap": [new("pocus_lus_bline_zones", "checkbox", "Lung ultrasound: B-lines positive (>=3 per zone)", P, ZONE_CHOICES, annotation="@ZONES"),
                           new("pocus_lus_pattern", "calc", "Lung ultrasound B-line pattern (auto)", P, annotation="@LUSPATTERN=pocus_lus_bline_zones",
                               note="None: no positive zone. Focal: 1-2 zones on one side. Diffuse bilateral: 2 or more zones on each side. Asymmetric: any other combination."),
                           new("pocus_lus_findings", "checkbox", "Lung ultrasound: other findings", P,
                               ch("1, Absent lung sliding | 2, Lung point | 3, Pleural effusion (right) | 4, Pleural effusion (left) | 5, Consolidation | 6, A-line pattern | 98, Other")),
                           new("pocus_lus_findings_other", "text", "Other lung ultrasound finding", "[pocus_lus_findings(98)] = '1'")],
}
_cc_fields = [new("cc", "checkbox", "Chief Complaint(s)", choices=CC, required=True, annotation="@EXPORTAS=cc_",
                  note="Tick every presenting complaint, enter its duration, then mark one as primary.")]
for _c in CC:
    _cc_fields.append(new(f"cc_{_c['code']}_dur_min", "text", f"{_c['label']}: duration", f"[cc({_c['code']})] = '1'",
                          validation="number", vmin="0", vmax="5256000", annotation="@DURATION", note="Stored in minutes."))
_cc_fields += [new("cc_other_text", "text", "Other chief complaint (specify)", "[cc(8)] = '1'", required=True),
               new("cc_primary", "radio", "Primary Chief Complaint", "[cc] <> ''", choices=CC, required=True, annotation="@CHOICES_FROM=cc")]
INSERT_BEFORE = {"cp_character": _cc_fields,
                 "exam_jvp": [new("exam_general", "checkbox", "General Examination", choices=ch("1, Pallor | 2, Icterus | 3, Cyanosis | 4, Clubbing | 98, Other | 0, None"),
                                  section="General & Chest Examination"),
                              new("exam_general_other", "text", "Other general finding", "[exam_general(98)] = '1'")],
                 "trop_assay_type": [new("trop_not_done", "checkbox", "Troponin", choices=ch("1, Troponin not done"))],
                 "wells_pe_score": [new("wells_items", "checkbox", "Wells criteria for PE", choices=WELLS)],
                 "add_rs_score": [new(n, "checkbox", l, choices=ch(c)) for n, l, c in ADDRS_GROUPS],
                 "time_to_treatment_gt4h": [new("calc_onset_to_treatment_min", "calc", "Onset-to-Treatment (min, auto)", annotation="@ONSETTX @HM",
                                                 note="Earlier of time of lysis and wire crossing, minus symptom onset.")],
                 "reperfusion_90min": [new("reperfusion_criteria", "checkbox", "Reperfusion criteria at 60-90 min", "[fibrinolysis_given] = '1'",
                                           ch("1, ST-segment resolution >=50% in the lead with greatest elevation at 60-90 min | 2, Chest-pain relief | "
                                              "3, Haemodynamic and electrical stability | 4, Reperfusion arrhythmia (e.g. accelerated idioventricular rhythm) | 0, None met")),
                                       new("reperfusion_st_ecg", "text", "Serial ECG used for ST resolution (ECG number)", "[reperfusion_criteria(1)] = '1'",
                                           validation="integer", vmin="1", vmax="200", annotation="@SERIALPICK")]}
PHYS_INFO = {"1": "Mostly sitting, little walking, under about 150 min/week of moderate activity.",
             "2": "About 150-300 min/week of brisk walking or equivalent.",
             "3": "Manual labour or vigorous activity, more than about 300 min/week."}

# ---- Chronological rules: (earlier, later, report_on, unless_branching) ----
_DOOR_AFTER = ["ts_first_ecg", "ts_physician_assess", "ts_trop_draw_0h", "ts_ed_disp", "ts_wire_cross", "ed_aspirin_time",
               "ed_p2y12_time", "ed_anticoag_time", "trop_1_2h_time", "trop_3_6h_time"]
TIME_RULES = (
    [{"early": "ts_symptom_onset", "late": "ts_fmc"}, {"early": "ts_fmc", "late": "ts_door_triage"},
     {"early": "ts_symptom_onset", "late": "ts_door_triage"}]
    + [{"early": "ts_door_triage", "late": f} for f in _DOOR_AFTER]
    + [{"early": f, "late": "ts_ed_disp"} for f in ("ts_first_ecg", "ts_physician_assess", "ts_trop_draw_0h", "ed_aspirin_time", "ed_p2y12_time")]
    + [{"early": "ts_trop_draw_0h", "late": "ts_trop_res_0h"}, {"early": "ts_trop_draw_0h", "late": "trop_1_2h_time"},
       {"early": "trop_1_2h_time", "late": "trop_3_6h_time"}, {"early": "ts_trop_draw_0h", "late": "trop_3_6h_time"},
       {"early": "ts_fmc", "late": "ts_cath_activate"}, {"early": "ts_cath_activate", "late": "ts_wire_cross"},
       {"early": "ts_door_triage", "late": "ts_cath_activate", "unless": "[prehosp_ecg] = '1'"}]
    + [{"early": f, "late": "ts_symptom_onset", "report": "early"} for f in ("pmh_prior_mi_date", "pmh_prior_pci_date", "pmh_prior_cabg_date")]
    + [{"early": "ts_door_triage", "late": f} for f in ("fu_date", "fu_recurrent_mi_date", "fu_unplanned_revasc_date", "fu_hf_hosp_date",
                                                         "fu_stroke_tia_date", "fu_death_date")]
    + [{"early": "ts_symptom_onset", "late": "arrest_time"}, {"early": "arrest_time", "late": "arrest_rosc_time"},
       {"early": "ts_symptom_onset", "late": "arrest_ih_time"}, {"early": "arrest_ih_time", "late": "arrest_ih_rosc_time"},
       {"early": "ts_door_triage", "late": "ts_lysis"}, {"early": "ts_ed_disp", "late": "fu_date"},
       {"early": "dx_mi_proc_date", "late": "ts_door_triage", "report": "early"}]
)


def apply_patches(fields):
    by = {f["name"]: f for f in fields}
    for name, mod in MODIFY.items():
        f = by[name]
        for k, v in mod.items():
            if k == "append_choices":
                f["choices"] = f["choices"] + ch(v)
            else:
                f[k] = v
    dyn_choices = by["ecg1_dynamic_change"]["choices"]
    out, pending = [], ""
    for f in fields:
        if f["name"] in REMOVE:
            pending = pending or f["section_header"]
            continue
        before = [{**nf, "form": f["form"]} for nf in INSERT_BEFORE.get(f["name"], [])]
        if before and f["section_header"] and not before[0]["section_header"]:
            before[0]["section_header"], f["section_header"] = f["section_header"], ""
        for nf in before + [f]:
            if pending and not nf["section_header"]:
                nf["section_header"] = pending
            pending = ""
            out.append(nf)
        for nf in INSERT_AFTER.get(f["name"], []):
            out.append({**nf, "form": f["form"]})
    for f in out:
        if f["name"] == "physical_activity_level":
            f["choice_info"] = PHYS_INFO
    out = _reorder_ecg(out)
    _build_serial(out, dyn_choices)
    out.sort(key=lambda f: FORM_ORDER.index(f["form"]))
    n = {name: i + 1 for i, name in enumerate(FORM_ORDER)}
    for f in out:
        if f["section_header"].startswith("Section "):
            f["section_header"] = re.sub(r"^Section \d+:", f"Section {n[f['form']]}:", f["section_header"])
    return out


def _reorder_ecg(out):
    by = {f["name"]: f for f in out}
    for n, nf in ECG_NEW.items():
        by[n] = {**nf, "form": "ecg_serial"}
    first = next(f for f in out if f["form"] == "ecg_serial")
    head = first["section_header"]
    ecg = []
    for title, names in ECG0_ORDER:
        for i, n in enumerate(names):
            by[n]["section_header"] = (title or head) if i == 0 else ""
            ecg.append(by[n])
    listed = {f["name"] for f in ecg}
    rest = [f for f in out if f["form"] == "ecg_serial" and f["name"] not in listed]
    idx = out.index(first)
    others = [f for f in out if f["form"] != "ecg_serial"]
    return others[:idx] + ecg + rest + others[idx:]


def _build_serial(out, dyn_choices):
    SERIAL_FIELDS.clear()
    t = new("secg_time", "text", "Serial ECG time", validation="datetime_ymd", section="Serial ECG")
    SERIAL_FIELDS.extend([t, new("secg_reason", "radio", "Reason", choices=ch("1, Routine serial | 2, Recurrent pain | 3, 90-minute post-lysis | 4, Post-PCI | 98, Other")),
                      new("secg_reason_other", "text", "Other reason", "[secg_reason] = '98'"),
                      new("secg_dynamic_change", "radio", "Dynamic Ischemic Evolution?", choices=dyn_choices)])
    for f in out:
        if f["form"] != "ecg_serial" or not f["name"].startswith("ecg0_"):
            continue
        c = {**f, "name": f["name"].replace("ecg0_", "secg_"), "label": f["label"].replace("Initial ECG: ", ""),
             "branching": f["branching"].replace("[ecg0_", "[secg_"), "annotation": f["annotation"].replace("ecg0_", "secg_"), "required": False}
        if c["section_header"].startswith("Section "):
            c["section_header"] = "Changes since previous ECG: rhythm, rate & axis"
        SERIAL_FIELDS.append(c)
    for i, f in enumerate(SERIAL_FIELDS):
        f["form"], f["order"] = SERIAL_FORM, 10000 + i
        f.setdefault("choice_info", {})


def _zones(ctx, src):
    return [z for z in (ctx.get(src) or []) if isinstance(z, str)]


def derived(f, ctx):
    """Annotation-driven calc values (shared rules mirrored in frontend expr.js)."""
    a = f["annotation"]
    m = re.search(r"@HASCODE=(\w+):(\w+)", a)
    if m:
        v = ctx.get(m.group(1)) or []
        return None if not v else ("1" if m.group(2) in v else "0")
    m = re.search(r"@SIDE=(\w+)", a)
    if m:
        z = _zones(ctx, m.group(1))
        r, l_ = any(x.startswith("R") for x in z), any(x.startswith("L") for x in z)
        return "Bilateral" if r and l_ else "Right" if r else "Left" if l_ else None
    m = re.search(r"@LUSPATTERN=(\w+)", a)
    if m:
        z = _zones(ctx, m.group(1))
        r, l_ = sum(x.startswith("R") for x in z), sum(x.startswith("L") for x in z)
        if r + l_ == 0:
            return "None"
        if (r == 0 or l_ == 0) and r + l_ <= 2:
            return "Focal"
        return "Diffuse bilateral" if r >= 2 and l_ >= 2 else "Asymmetric"
    if "@TROPRATIO" in a:
        vals = [_f(ctx.get(k)) for k in ("trop_0h_val", "trop_1_2h_val", "trop_3_6h_val")]
        vals, url = [v for v in vals if v is not None], _f(ctx.get("trop_url_value"))
        return round(max(vals) / url, 2) if vals and url else None
    if "@WELLS" in a:
        items = ctx.get("wells_items") or []
        return None if not items else sum(WELLS_POINTS.get(c, 0) for c in items)
    if "@ADDRS" in a:
        groups = [ctx.get(n) or [] for n, _, _ in ADDRS_GROUPS]
        return None if not any(groups) else sum(1 for g in groups if any(c != "0" for c in g))
    if "@ONSETTX" in a:
        onset = _dt(ctx.get("ts_symptom_onset"))
        tx = [t for t in (_dt(ctx.get("ts_lysis")), _dt(ctx.get("ts_wire_cross"))) if t]
        return int((min(tx) - onset).total_seconds() // 60) if onset and tx else None
    if "@GT4H" in a:
        v = _f(ctx.get("calc_onset_to_treatment_min"))
        return None if v is None else ("1" if v > 240 else "0")
    m = re.search(r"@TROPDELTA=(\w+)", a)
    if m:
        vals = []
        for k in ("trop_0h_val", "trop_1_2h_val", "trop_3_6h_val"):
            try:
                vals.append(float(ctx.get(k)))
            except (TypeError, ValueError):
                pass
        if len(vals) < 2:
            return None
        d = vals[-1] - vals[0]
        if m.group(1) == "abs":
            return round(d, 3)
        return round(d / vals[0] * 100, 1) if vals[0] > 0 else None
    return None


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _dt(v):
    try:
        return datetime.fromisoformat(str(v).replace(" ", "T")[:16])
    except (TypeError, ValueError):
        return None


DERIVED_TAGS = ("@HASCODE", "@SIDE", "@LUSPATTERN", "@TROPDELTA", "@TROPRATIO", "@WELLS", "@ADDRS", "@ONSETTX", "@GT4H")


def serial_time_errors(items, ctx):
    """Serial ECG times must ascend and be on/after the first ECG."""
    errs, prev, prev_label = [], ctx.get("ts_first_ecg"), "First ECG Time"
    for i, it in enumerate(items):
        t = it.get("secg_time")
        if not t:
            continue
        if prev and t < prev:
            errs.append({"field": f"serial_ecgs.{i}.secg_time", "message": f"Serial ECG {i + 1} time cannot be before {prev_label} ({prev[11:16]})"})
        prev, prev_label = t, f"Serial ECG {i + 1}"
    return errs


SES_CLASSES = [(26, "Upper"), (16, "Upper-middle"), (11, "Lower-middle"), (5, "Upper-lower"), (-1000, "Lower")]


def ses_class(ctx, bands):
    try:
        edu, occ, inc = int(ctx.get("education_level")), int(ctx.get("occupation_type")), float(ctx.get("family_income_monthly_inr"))
    except (TypeError, ValueError):
        return None
    if not bands:
        return None
    pts = next((int(b["points"]) for b in sorted(bands, key=lambda b: -float(b["min_inr"])) if inc >= float(b["min_inr"])), 1)
    total = edu + occ + pts
    return next(f"{label} ({total})" for lo, label in SES_CLASSES if total >= lo)
