import asyncio
import logging
import os
import re
import uuid
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Literal, Optional

from dotenv import load_dotenv
from fastapi import APIRouter, Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, EmailStr, Field
from pymongo import ASCENDING, DESCENDING, AsyncMongoClient, IndexModel, ReturnDocument
from starlette.middleware.cors import CORSMiddleware

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

import auth  # noqa: E402
import dictionary as dd  # noqa: E402
import exporter  # noqa: E402
import pdf_report  # noqa: E402
import scores  # noqa: E402
import storage  # noqa: E402

client = AsyncMongoClient(os.environ["MONGO_URL"])
db = client[os.environ["DB_NAME"]]
auth.init_auth(db)

FIELDS = dd.build_fields()
SERIAL_FIELDS = dd.dp.SERIAL_FIELDS
FORMS = dd.build_forms(FIELDS)
PATIENT_FIELDS = [f for f in FIELDS if f["form"] != dd.FOLLOWUP_FORM]
FU_FIELDS = [f for f in FIELDS if f["form"] == dd.FOLLOWUP_FORM]
PATIENT_NAMES = {f["name"] for f in PATIENT_FIELDS}

INDEXES = {
    "users": [IndexModel([("id", ASCENDING)], name="id", unique=True), IndexModel([("email", ASCENDING)], name="email", unique=True)],
    "records": [
        IndexModel([("id", ASCENDING)], name="id", unique=True),
        IndexModel([("registry_id", ASCENDING)], name="registry_id", unique=True),
        IndexModel([("updated_at", DESCENDING)], name="updated_at"),
        IndexModel([("enroll_datetime", DESCENDING)], name="enroll_datetime"),
        IndexModel([("record_status", ASCENDING)], name="record_status"),
    ],
    "followups": [IndexModel([("id", ASCENDING)], name="id", unique=True), IndexModel([("record_id", ASCENDING)], name="record_id")],
    "audit_log": [IndexModel([("ts", DESCENDING)], name="ts")],
    "login_attempts": [IndexModel([("email", ASCENDING), ("ts", DESCENDING)], name="email_ts"), IndexModel([("ip", ASCENDING), ("ts", DESCENDING)], name="ip_ts")],
    "field_definitions": [IndexModel([("name", ASCENDING)], name="name", unique=True)],
    "ecg_files": [IndexModel([("id", ASCENDING)], name="id", unique=True), IndexModel([("record_id", ASCENDING)], name="record_id")],
}

@asynccontextmanager
async def lifespan(_app):
    await startup()
    try:
        yield
    finally:
        await shutdown()


app = FastAPI(title="ED Chest Pain Registry", lifespan=lifespan)
api = APIRouter(prefix="/api")
logger = logging.getLogger("registry")
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
now_iso = auth.now_iso


async def audit(user, action, **details):
    await db.audit_log.insert_one({
        "id": uuid.uuid4().hex, "ts": now_iso(), "action": action,
        "user_email": (user or {}).get("email") if isinstance(user, dict) else user,
        "user_role": (user or {}).get("role") if isinstance(user, dict) else None, "details": details,
    })


@app.exception_handler(Exception)
async def generic_error(request: Request, exc: Exception):
    logger.error("Unhandled error on %s %s: %s", request.method, request.url.path, type(exc).__name__)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


# ---------------- Auth ----------------
class LoginIn(BaseModel):
    email: str
    password: str
    role: Literal["user", "faculty"]


class ChangePwIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=10, max_length=128)


@api.get("/health")
async def health():
    return {"ok": True}


@api.post("/auth/login")
async def login(body: LoginIn, request: Request):
    email, ip = body.email.strip().lower(), auth.client_ip(request)
    if await auth.too_many_failures(email, ip):
        raise HTTPException(429, "Too many failed attempts. Try again in 15 minutes.")
    user = await db.users.find_one({"email": email}, {"_id": 0})
    ok = bool(user) and auth.verify_password(body.password, user["password_hash"])
    if not ok or not user.get("active", True) or user["role"] != body.role:
        if not ok:
            await auth.record_failure(email, ip)
        reason = "bad_credentials" if not ok else ("disabled" if not user.get("active", True) else "role_tab_mismatch")
        await audit(email, "login_failed", reason=reason)
        if ok and user["role"] != body.role and user.get("active", True):
            tab = "Faculty Login" if user["role"] == "faculty" else "User Login"
            raise HTTPException(401, f"This account must sign in using the {tab} tab")
        raise HTTPException(401, "Invalid email or password")
    await auth.clear_failures(email)
    token, exp = auth.create_token(user)
    await audit(user, "login")
    return {"token": token, "expires_at": exp, "user": auth.public_user(user)}


@api.get("/auth/me")
async def me(user=Depends(auth.get_user_any)):
    return auth.public_user(user)


@api.post("/auth/change-password")
async def change_password(body: ChangePwIn, user=Depends(auth.get_user_any)):
    if not auth.verify_password(body.current_password, user["password_hash"]):
        raise HTTPException(400, "Current password is incorrect")
    if body.current_password == body.new_password:
        raise HTTPException(400, "New password must differ from the current one")
    await db.users.update_one({"id": user["id"]}, {"$set": {"password_hash": auth.hash_password(body.new_password), "must_change_password": False}})
    await audit(user, "password_changed", target=user["email"])
    return {"ok": True}


@api.post("/auth/logout")
async def logout(user=Depends(auth.get_user_any)):
    await audit(user, "logout")
    return {"ok": True}


# ---------------- Accounts (faculty) ----------------
class UserCreate(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    role: Literal["user", "faculty"]
    password: str = Field(min_length=10, max_length=128)


class UserPatch(BaseModel):
    active: Optional[bool] = None
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)


class ResetPw(BaseModel):
    password: str = Field(min_length=10, max_length=128)


@api.get("/users")
async def list_users(user=Depends(auth.require_faculty)):
    users = await db.users.find({}, {"_id": 0, "password_hash": 0}).sort("created_at", 1).to_list(1000)
    return [auth.public_user(u) for u in users]


@api.post("/users")
async def create_user(body: UserCreate, user=Depends(auth.require_faculty)):
    email = body.email.lower()
    if await db.users.find_one({"email": email}):
        raise HTTPException(409, "An account with this email already exists")
    doc = {"id": uuid.uuid4().hex, "email": email, "name": body.name, "role": body.role,
           "password_hash": auth.hash_password(body.password), "active": True, "must_change_password": True,
           "created_at": now_iso(), "created_by": user["email"]}
    await db.users.insert_one(doc)
    await audit(user, "account_created", target=email, role=body.role)
    return auth.public_user(doc)


async def _user_target(uid):
    target = await db.users.find_one({"id": uid}, {"_id": 0})
    if not target:
        raise HTTPException(404, "Account not found")
    if target["role"] != "user":
        raise HTTPException(403, "Only User accounts can be disabled or reset here")
    return target


@api.patch("/users/{uid}")
async def patch_user(uid: str, body: UserPatch, user=Depends(auth.require_faculty)):
    target = await _user_target(uid)
    upd = body.model_dump(exclude_none=True)
    if upd:
        await db.users.update_one({"id": uid}, {"$set": upd})
        await audit(user, "account_updated", target=target["email"], changes=sorted(upd.keys()), active=upd.get("active"))
    return auth.public_user({**target, **upd})


@api.post("/users/{uid}/reset-password")
async def reset_password(uid: str, body: ResetPw, user=Depends(auth.require_faculty)):
    target = await _user_target(uid)
    await db.users.update_one({"id": uid}, {"$set": {"password_hash": auth.hash_password(body.password), "must_change_password": True}})
    await auth.clear_failures(target["email"])
    await audit(user, "password_reset", target=target["email"])
    return {"ok": True}


# ---------------- Dictionary & config ----------------
@api.get("/dictionary")
async def get_dictionary(user=Depends(auth.get_user)):
    fields = await db.field_definitions.find({"form": {"$ne": dd.dp.SERIAL_FORM}}, {"_id": 0}).sort("order", 1).to_list(1000)
    return {"forms": FORMS, "fields": fields or FIELDS, "time_rules": dd.dp.TIME_RULES, "serial_ecg_fields": SERIAL_FIELDS}


# ---------------- Registry settings (lung zones, OMI guide, troponin URL table, lab ranges) ----------------
OMI_DEFAULT_URL = os.environ.get("OMI_DEFAULT_URL", "/omi-pattern.jpg")  # bundled in frontend/public
LAB_DEFAULTS = {
    "lab_hb": [12, 17], "lab_wbc": [4, 11], "lab_plt": [150, 410], "lab_creat": [0.6, 1.3], "lab_egfr": [60, None], "lab_urea": [15, 45],
    "lab_na": [135, 145], "lab_k": [3.5, 5.1], "lab_rbs": [70, 140], "lab_hba1c": [4.0, 5.6], "lab_tc": [None, 200], "lab_ldl": [None, 100],
    "lab_hdl": [40, None], "lab_tg": [None, 150], "lab_inr": [0.8, 1.2], "lab_tsh": [0.4, 4.0], "ntprobnp_val": [None, 125],
    "ddimer_val": [None, 500], "poc_lactate": [0.5, 2.0], "hscrp_val": [None, 3.0],
}
DEFAULT_SETTINGS = {
    "lung_zones": {"Z1": "Upper anterior", "Z2": "Lower anterior", "Z3": "Lateral", "Z4": "Posterior-basal"},
    "omi_guide": {"file_id": None, "content_type": None, "default_url": OMI_DEFAULT_URL, "caption": "Source: [add citation]"},
    "troponin_urls": [],
    "lab_ranges": {k: {"low": lo, "high": hi} for k, (lo, hi) in LAB_DEFAULTS.items()},
    "sveat_citation": "[add SVEAT citation]",
    "udmi_labels": {},
}


async def load_settings():
    doc = await db.config.find_one({"key": "registry_settings"}, {"_id": 0}) or {}
    val = doc.get("value") or {}
    out = {k: val.get(k, v) for k, v in DEFAULT_SETTINGS.items()}
    out["omi_guide"] = {**{k: v for k, v in out["omi_guide"].items() if k != "storage_path"}, "default_url": OMI_DEFAULT_URL}
    return out


async def _raw_settings():
    doc = await db.config.find_one({"key": "registry_settings"}, {"_id": 0}) or {}
    val = doc.get("value") or {}
    return {k: val.get(k, v) for k, v in DEFAULT_SETTINGS.items()}


async def save_settings_section(section, value, user):
    await db.config.update_one({"key": "registry_settings"}, {"$set": {f"value.{section}": value, "updated_at": now_iso(), "updated_by": user["email"]}}, upsert=True)
    await audit(user, "settings_updated", section=section)


class ZonesIn(BaseModel):
    Z1: str = Field(min_length=1, max_length=40)
    Z2: str = Field(min_length=1, max_length=40)
    Z3: str = Field(min_length=1, max_length=40)
    Z4: str = Field(min_length=1, max_length=40)


class CaptionIn(BaseModel):
    caption: str = Field(max_length=300)


class TropRow(BaseModel):
    id: Optional[str] = None
    assay_type: Literal["1", "2", "3", "4"]
    assay_name: str = Field(default="", max_length=80)
    unit: Literal["ng/L", "ng/mL"]
    url_male: Optional[float] = Field(default=None, ge=0)
    url_female: Optional[float] = Field(default=None, ge=0)
    url_overall: Optional[float] = Field(default=None, ge=0)
    effective_from: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class TropTableIn(BaseModel):
    rows: List[TropRow] = Field(max_length=100)


class LabRange(BaseModel):
    low: Optional[float] = None
    high: Optional[float] = None


@api.get("/settings")
async def get_settings(user=Depends(auth.get_user)):
    return await load_settings()


@api.put("/settings/lung_zones")
async def put_zones(body: ZonesIn, user=Depends(auth.require_faculty)):
    await save_settings_section("lung_zones", body.model_dump(), user)
    return await load_settings()


@api.put("/settings/omi_caption")
async def put_omi_caption(body: CaptionIn, user=Depends(auth.require_faculty)):
    s = await _raw_settings()
    await save_settings_section("omi_guide", {**s["omi_guide"], "caption": body.caption}, user)
    return await load_settings()


@api.put("/settings/sveat_citation")
async def put_sveat_citation(body: CaptionIn, user=Depends(auth.require_faculty)):
    await save_settings_section("sveat_citation", body.caption, user)
    return await load_settings()


@api.put("/settings/udmi_labels")
async def put_udmi_labels(body: dict, user=Depends(auth.require_faculty)):
    by = {f["name"]: f for f in FIELDS}
    out = {}
    for name, labels in body.items():
        if name not in dd.dp.UDMI_FIELDS or not isinstance(labels, dict):
            raise HTTPException(422, f"{name} is not an editable diagnosis list")
        codes = {c["code"] for c in by[name]["choices"]}
        clean = {}
        for code, label in labels.items():
            if code not in codes or not isinstance(label, str) or not 0 < len(label.strip()) <= 200:
                raise HTTPException(422, f"{name}: invalid label for code {code}")
            clean[code] = label.strip()
        out[name] = clean
    await save_settings_section("udmi_labels", out, user)
    return await load_settings()


@api.put("/settings/troponin_urls")
async def put_trop_table(body: TropTableIn, user=Depends(auth.require_faculty)):
    rows = []
    for r in body.rows:
        if r.url_male is None and r.url_female is None and r.url_overall is None:
            raise HTTPException(422, "Each troponin row needs at least one 99th percentile value")
        rows.append({**r.model_dump(), "id": r.id or uuid.uuid4().hex})
    await save_settings_section("troponin_urls", rows, user)
    return await load_settings()


@api.put("/settings/lab_ranges")
async def put_lab_ranges(body: dict, user=Depends(auth.require_faculty)):
    out = {}
    for k, v in body.items():
        if k not in LAB_DEFAULTS:
            raise HTTPException(422, f"Unknown laboratory parameter {k}")
        try:
            r = LabRange(**(v or {}))
        except Exception:
            raise HTTPException(422, f"{k}: low and high must be numbers")
        if r.low is not None and r.high is not None and r.low > r.high:
            raise HTTPException(422, f"{k}: low must not exceed high")
        out[k] = r.model_dump()
    await save_settings_section("lab_ranges", {**(await load_settings())["lab_ranges"], **out}, user)
    return await load_settings()


GUIDE_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


@api.post("/settings/omi-guide")
async def upload_omi_guide(file: UploadFile = File(...), user=Depends(auth.require_faculty)):
    ctype = (file.content_type or "").lower()
    data = await file.read()
    if ctype not in GUIDE_TYPES or not _magic_ok(ctype, data[:16]):
        raise HTTPException(415, "Upload a JPG, PNG or WEBP image")
    if len(data) > ECG_MAX_BYTES:
        raise HTTPException(413, "File is larger than 15 MB")
    fid = uuid.uuid4().hex
    path = f"{storage.PREFIX}/reference/omi_guide_{fid}.{GUIDE_TYPES[ctype]}"
    try:
        result = await asyncio.to_thread(storage.put_object, path, data, ctype)
    except Exception as exc:
        logger.error("OMI guide upload failed: %s", type(exc).__name__)
        raise HTTPException(502, "File storage is unavailable, please try again")
    s = await _raw_settings()
    await save_settings_section("omi_guide", {**s["omi_guide"], "file_id": fid, "storage_path": result["path"], "content_type": ctype}, user)
    return await load_settings()


@api.get("/settings/omi-guide/image")
async def omi_guide_image(user=Depends(auth.get_user)):
    g = (await _raw_settings())["omi_guide"]
    if not g.get("storage_path"):
        raise HTTPException(404, "No uploaded guide; the default image is used")
    try:
        data, _ = await asyncio.to_thread(storage.get_object, g["storage_path"])
    except Exception as exc:
        logger.error("OMI guide fetch failed: %s", type(exc).__name__)
        raise HTTPException(502, "File storage is unavailable, please try again")
    return Response(content=data, media_type=g["content_type"], headers={"Cache-Control": "no-store"})


def trop_lookup(rows, assay, sex, index_date):
    cands = [r for r in rows if r["assay_type"] == assay and r["effective_from"] <= index_date]
    if not cands:
        return None
    row = max(cands, key=lambda r: r["effective_from"])
    val = {"1": row.get("url_male"), "2": row.get("url_female")}.get(sex)
    val = row.get("url_overall") if val is None else val
    return None if val is None else {"value": val, "unit": row["unit"], "assay": row.get("assay_name") or ""}


TROP_SNAP = ("trop_url_value", "trop_url_unit", "trop_url_assay", "trop_url_key")


async def apply_trop_snapshot(vals, rec):
    """Store the 99th percentile URL once per assay+sex so later table edits never change old records."""
    assay = vals.get("trop_assay_type")
    if not assay or "1" in (vals.get("trop_not_done") or []):
        return {k: None for k in TROP_SNAP}
    key = f"{assay}|{vals.get('bio_sex') or ''}"
    if rec.get("trop_url_key") == key and rec.get("trop_url_value") is not None:
        return {k: rec.get(k) for k in TROP_SNAP}
    index_date = str(vals.get("ts_door_triage") or vals.get("enroll_datetime") or datetime.now(dd.IST).isoformat())[:10]
    hit = trop_lookup((await load_settings())["troponin_urls"], assay, vals.get("bio_sex"), index_date)
    if not hit:
        return {k: None for k in TROP_SNAP}
    return {"trop_url_value": hit["value"], "trop_url_unit": hit["unit"], "trop_url_assay": hit["assay"], "trop_url_key": key}


def validate_serial(items, ctx, status="draft"):
    if not isinstance(items, list) or len(items) > 200:
        return [], [{"field": "serial_ecgs", "message": "Serial ECGs must be a list (max 200)"}]
    out, errors = [], []
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            errors.append({"field": f"serial_ecgs.{i}", "message": "Invalid serial ECG"})
            continue
        vals, errs, _ = dd.validate_values({k: v for k, v in it.items() if k != "ecg_no"}, SERIAL_FIELDS, "draft", parent=ctx)
        errors += [{"field": f"serial_ecgs.{i}.{e['field']}", "message": f"Serial ECG {i + 1}: {e['message']}"} for e in errs]
        if status == "complete" and not vals.get("secg_time"):
            errors.append({"field": f"serial_ecgs.{i}.secg_time", "message": f"Serial ECG {i + 1}: time is required"})
        out.append({"ecg_no": i + 1, **{f["name"]: vals.get(f["name"]) for f in SERIAL_FIELDS}})
    return out, errors + dd.dp.serial_time_errors(out, ctx)


async def load_scoring_config():
    doc = await db.config.find_one({"key": "scoring_config"}, {"_id": 0})
    return scores.get_config(doc["value"] if doc else None)


@api.get("/scoring-config")
async def get_scoring_config(user=Depends(auth.get_user)):
    doc = await db.config.find_one({"key": "scoring_config"}, {"_id": 0})
    return {"config": await load_scoring_config(), "defaults": scores.DEFAULT_SCORING_CONFIG,
            "version": (doc or {}).get("updated_at") or "default"}


class ConfigIn(BaseModel):
    config: dict


@api.put("/scoring-config")
async def put_scoring_config(body: ConfigIn, user=Depends(auth.require_faculty)):
    cfg = scores.get_config(body.config)
    try:
        scores.compute_all({}, cfg)
        for b in cfg["sveat"]["risk_bands"] + cfg["heart"]["risk_bands"]:
            float(b["min"]), float(b["max"]), str(b["label"])
        inc = cfg.get("ses", {}).get("income_bands", [])
        assert not inc or (len(inc) == 7 and sorted(int(b["points"]) for b in inc) == [1, 2, 3, 4, 6, 10, 12] and all(float(b["min_inr"]) >= 0 for b in inc))
    except Exception:
        raise HTTPException(422, "Invalid scoring configuration structure")
    await db.config.update_one({"key": "scoring_config"}, {"$set": {"value": cfg, "updated_at": now_iso(), "updated_by": user["email"]}}, upsert=True)
    await audit(user, "scoring_config_updated")
    return {"config": cfg}


# ---------------- Records ----------------
LIST_FIELDS = ["id", "registry_id", "patient_name", "uhid_mrn", "cc_other_text", "age_years", "bio_sex", "cc_primary", "ed_disposition", "dx_category",
               "dx_acs_subtype", "calc_heart_total", "record_status", "created_by", "created_at", "updated_by", "updated_at",
               "enroll_datetime", "version"]
SORTABLE = {"registry_id", "patient_name", "age_years", "bio_sex", "cc_primary", "ed_disposition", "dx_category", "dx_acs_subtype",
            "calc_heart_total", "record_status", "created_at", "updated_at", "enroll_datetime", "created_by", "updated_by"}


def mask_uhid(v):
    return None if not v else "•••" + str(v)[-3:]


def present(rec, user, mask=False):
    out = {k: v for k, v in rec.items() if k != "_id"}
    if mask and user["role"] != "faculty":
        out["uhid_mrn"] = mask_uhid(out.get("uhid_mrn"))
    return out


async def next_registry_id():
    year = datetime.now(timezone.utc).year
    doc = await db.counters.find_one_and_update({"key": f"registry_{year}"}, {"$inc": {"seq": 1}}, upsert=True,
                                                return_document=ReturnDocument.AFTER)
    return f"CPR-{year}-{doc['seq']:05d}"


class Filters(BaseModel):
    q: Optional[str] = None
    status: Optional[Literal["draft", "complete"]] = None
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    sex: Optional[str] = None
    dx_category: Optional[str] = None
    disposition: Optional[str] = None


def build_query(flt: Filters, user):
    q = {}
    if flt.status:
        q["record_status"] = flt.status
    for key, field in (("sex", "bio_sex"), ("dx_category", "dx_category"), ("disposition", "ed_disposition")):
        val = getattr(flt, key)
        if val:
            q[field] = str(val)
    if flt.date_from or flt.date_to:
        rng = {}
        if flt.date_from:
            rng["$gte"] = flt.date_from[:10]
        if flt.date_to:
            rng["$lte"] = flt.date_to[:10] + "T23:59"
        q["enroll_datetime"] = rng
    if flt.q and flt.q.strip():
        term = flt.q.strip()[:60]
        rx = {"$regex": re.escape(term), "$options": "i"}
        ors = [{"registry_id": rx}, {"patient_name": rx}, {"dx_icd10_code": rx}, {"created_by": rx}, {"updated_by": rx}]
        ors.append({"uhid_mrn": rx} if user["role"] == "faculty" else {"uhid_mrn": term})
        q["$or"] = ors
    return q


@api.get("/records")
async def list_records(page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200),
                       sort: str = "updated_at", order: Literal["asc", "desc"] = "desc",
                       q: Optional[str] = None, status: Optional[Literal["draft", "complete"]] = None,
                       date_from: Optional[str] = None, date_to: Optional[str] = None, sex: Optional[str] = None,
                       dx_category: Optional[str] = None, disposition: Optional[str] = None,
                       user=Depends(auth.get_user)):
    query = build_query(Filters(q=q, status=status, date_from=date_from, date_to=date_to, sex=sex,
                                dx_category=dx_category, disposition=disposition), user)
    sort_key = sort if sort in SORTABLE else "updated_at"
    total = await db.records.count_documents(query)
    proj = {k: 1 for k in LIST_FIELDS} | {"_id": 0}
    cur = db.records.find(query, proj).sort(sort_key, 1 if order == "asc" else -1).skip((page - 1) * page_size).limit(page_size)
    rows = [present(r, user, mask=True) for r in await cur.to_list(page_size)]
    return {"items": rows, "total": total, "page": page, "page_size": page_size}


class RecordCreate(BaseModel):
    enroll_datetime: Optional[str] = None


@api.post("/records")
async def create_record(body: RecordCreate = RecordCreate(), user=Depends(auth.get_user)):
    ts = now_iso()
    vals = {f["name"]: ([] if f["type"] == "checkbox" else None) for f in PATIENT_FIELDS}
    enroll, err = dd.coerce_value(next(f for f in PATIENT_FIELDS if f["name"] == "enroll_datetime"), body.enroll_datetime)
    if err:
        raise HTTPException(422, "Invalid enrollment date-time")
    vals["registry_id"] = await next_registry_id()
    vals["enroll_datetime"] = enroll or datetime.now(dd.IST).strftime("%Y-%m-%dT%H:%M")
    vals, _ = dd.apply_logic(vals, PATIENT_FIELDS)
    doc = {**vals, "id": uuid.uuid4().hex, "record_status": "draft", "version": 1,
           "created_by": user["email"], "created_at": ts, "updated_by": user["email"], "updated_at": ts}
    await db.records.insert_one(doc)
    await audit(user, "record_created", registry_id=doc["registry_id"])
    return present(doc, user)


async def _get_record(rid):
    rec = await db.records.find_one({"id": rid}, {"_id": 0})
    if not rec:
        raise HTTPException(404, "Record not found")
    return rec


@api.get("/records/{rid}")
async def get_record(rid: str, user=Depends(auth.get_user)):
    return present(await _get_record(rid), user)


class RecordSave(BaseModel):
    values: dict
    status: Literal["draft", "complete"]
    version: int
    force: bool = False


async def ses_bands():
    return (await load_scoring_config()).get("ses", {}).get("income_bands", [])


async def _save_record(rid, incoming, status, version, force, user, action="record_updated"):
    rec = await _get_record(rid)
    if not force and rec["version"] != version:
        raise HTTPException(409, detail={"message": "This record was changed by someone else since you opened it.",
                                         "updated_by": rec["updated_by"], "updated_at": rec["updated_at"],
                                         "current_version": rec["version"]})
    existing = {k: rec.get(k) for k in PATIENT_NAMES}
    incoming = dict(incoming or {})
    serial_in = incoming.pop("serial_ecgs", None)
    vals, errors, missing = dd.validate_values(incoming, PATIENT_FIELDS, status, existing=existing, ses_bands=await ses_bands())
    serial, s_err = validate_serial((rec.get("serial_ecgs") or []) if serial_in is None else serial_in, vals, status)
    errors += s_err
    if errors or missing:
        raise HTTPException(422, detail={"message": "Validation failed", "errors": errors, "missing_required": missing})
    vals.update(await apply_trop_snapshot(vals, rec))
    vals, _ = dd.apply_logic(vals, PATIENT_FIELDS, None, await ses_bands())
    ts = now_iso()
    upd = {**vals, "serial_ecgs": serial, "record_status": status, "updated_by": user["email"], "updated_at": ts, "version": rec["version"] + 1}
    match = {"id": rid} if force else {"id": rid, "version": version}
    res = await db.records.update_one(match, {"$set": upd})
    if res.matched_count == 0:
        raise HTTPException(409, detail={"message": "This record was changed by someone else since you opened it."})
    await audit(user, action, registry_id=rec["registry_id"], status=status, forced=force)
    return {**rec, **upd}


@api.put("/records/{rid}")
async def update_record(rid: str, body: RecordSave, user=Depends(auth.get_user)):
    return present(await _save_record(rid, body.values, body.status, body.version, body.force, user), user)


class ScoresSave(BaseModel):
    values: dict
    version: int


SCORE_FIELDS = {"heart_history", "heart_ecg", "heart_age", "heart_rf", "heart_trop", "edacs_score", "timi_score",
                "grace_score", "grace_mort_pct", "sveat_symptoms", "sveat_hx", "sveat_ecg_cat", "sveat_score",
                "wells_items", "addrs_conditions", "addrs_pain", "addrs_exam"}


@api.post("/records/{rid}/scores")
async def save_scores(rid: str, body: ScoresSave, user=Depends(auth.get_user)):
    bad = set(body.values) - SCORE_FIELDS
    if bad:
        raise HTTPException(422, "Only score fields can be saved from the calculator")
    rec = await _get_record(rid)
    saved = await _save_record(rid, body.values, rec["record_status"], body.version, False, user, action="scores_saved")
    return present(saved, user)


class DeleteIn(BaseModel):
    ids: List[str] = Field(min_length=1, max_length=1000)
    confirm: str


@api.post("/records/delete")
async def delete_records(body: DeleteIn, user=Depends(auth.require_faculty)):
    if body.confirm != "DELETE":
        raise HTTPException(400, "Type DELETE to confirm")
    recs = await db.records.find({"id": {"$in": body.ids}}, {"_id": 0, "id": 1, "registry_id": 1}).to_list(1000)
    if not recs:
        raise HTTPException(404, "No matching records")
    ids = [r["id"] for r in recs]
    await audit(user, "records_deleted", registry_ids=sorted(r["registry_id"] for r in recs), count=len(recs))
    await db.ecg_files.update_many({"record_id": {"$in": ids}}, {"$set": {"is_deleted": True, "deleted_at": now_iso()}})
    fu = await db.followups.delete_many({"record_id": {"$in": ids}})
    res = await db.records.delete_many({"id": {"$in": ids}})
    return {"deleted": res.deleted_count, "followups_deleted": fu.deleted_count}


# ---------------- Follow-ups ----------------
class FollowupSave(BaseModel):
    values: dict
    version: Optional[int] = None
    force: bool = False


def _parent_ctx(rec):
    return {k: rec.get(k) for k in PATIENT_NAMES}


@api.get("/records/{rid}/followups")
async def list_followups(rid: str, user=Depends(auth.get_user)):
    await _get_record(rid)
    return await db.followups.find({"record_id": rid}, {"_id": 0}).sort("created_at", 1).to_list(100)


@api.post("/records/{rid}/followups")
async def create_followup(rid: str, body: FollowupSave, user=Depends(auth.get_user)):
    rec = await _get_record(rid)
    vals, errors, missing = dd.validate_values(body.values, FU_FIELDS, "complete", parent=_parent_ctx(rec))
    if errors or missing:
        raise HTTPException(422, detail={"message": "Validation failed", "errors": errors, "missing_required": missing})
    ts = now_iso()
    doc = {**vals, "id": uuid.uuid4().hex, "record_id": rid, "registry_id": rec["registry_id"], "version": 1,
           "record_status": "complete", "created_by": user["email"], "created_at": ts, "updated_by": user["email"], "updated_at": ts}
    await db.followups.insert_one(doc)
    await audit(user, "followup_created", registry_id=rec["registry_id"])
    return {k: v for k, v in doc.items() if k != "_id"}


@api.put("/followups/{fid}")
async def update_followup(fid: str, body: FollowupSave, user=Depends(auth.get_user)):
    fu = await db.followups.find_one({"id": fid}, {"_id": 0})
    if not fu:
        raise HTTPException(404, "Follow-up not found")
    if not body.force and body.version != fu["version"]:
        raise HTTPException(409, detail={"message": "This follow-up was changed by someone else since you opened it.",
                                         "updated_by": fu["updated_by"], "updated_at": fu["updated_at"]})
    rec = await _get_record(fu["record_id"])
    existing = {f["name"]: fu.get(f["name"]) for f in FU_FIELDS}
    vals, errors, missing = dd.validate_values(body.values, FU_FIELDS, "complete", parent=_parent_ctx(rec), existing=existing)
    if errors or missing:
        raise HTTPException(422, detail={"message": "Validation failed", "errors": errors, "missing_required": missing})
    upd = {**vals, "updated_by": user["email"], "updated_at": now_iso(), "version": fu["version"] + 1}
    await db.followups.update_one({"id": fid}, {"$set": upd})
    await audit(user, "followup_updated", registry_id=fu["registry_id"])
    return {**fu, **upd}


# ---------------- ECG uploads ----------------
ECG_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/heic": "heic", "image/heif": "heif", "image/webp": "webp", "application/pdf": "pdf"}
ECG_MAX_BYTES = 15 * 1024 * 1024
ECG_PUBLIC = ("id", "record_id", "registry_id", "category", "label", "original_filename", "content_type", "size", "uploaded_by", "uploaded_at")
CATEGORIES = {"ecg": "ECG", "thrombolysis_chart": "Thrombolysis monitoring chart"}


def _cat_query(category):
    return {"$or": [{"category": "ecg"}, {"category": {"$exists": False}}]} if category == "ecg" else {"category": category}


def _magic_ok(ctype, head):
    if ctype == "image/jpeg":
        return head.startswith(b"\xff\xd8\xff")
    if ctype == "image/png":
        return head.startswith(b"\x89PNG")
    if ctype == "application/pdf":
        return head.startswith(b"%PDF")
    if ctype == "image/webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    return head[4:8] == b"ftyp"


@api.get("/records/{rid}/ecg-files")
async def list_ecg_files(rid: str, category: Literal["ecg", "thrombolysis_chart"] = "ecg", user=Depends(auth.get_user)):
    await _get_record(rid)
    files = await db.ecg_files.find({"record_id": rid, "is_deleted": False, **_cat_query(category)}, {"_id": 0}).sort("uploaded_at", 1).to_list(200)
    return [{**{k: f.get(k) for k in ECG_PUBLIC}, "category": f.get("category", "ecg")} for f in files]


@api.post("/records/{rid}/ecg-files")
async def upload_ecg_file(rid: str, file: UploadFile = File(...), label: str = Form(""),
                          category: Literal["ecg", "thrombolysis_chart"] = Form("ecg"), user=Depends(auth.get_user)):
    rec = await _get_record(rid)
    ctype = (file.content_type or "").lower()
    if ctype not in ECG_TYPES:
        raise HTTPException(415, "Only JPG, PNG, HEIC, WEBP or PDF files are allowed")
    data = await file.read()
    if not data:
        raise HTTPException(400, "Empty file")
    if len(data) > ECG_MAX_BYTES:
        raise HTTPException(413, "File is larger than 15 MB")
    if not _magic_ok(ctype, data[:16]):
        raise HTTPException(415, "File content does not match its type")
    if str(rec.get("elig_adult_cp")) == "0":
        raise HTTPException(409, "Not eligible for registry: uploads are disabled")
    if category == "thrombolysis_chart" and str(rec.get("fibrinolysis_given")) != "1":
        raise HTTPException(409, "Thrombolysis chart can be uploaded only when fibrinolytic therapy was given")
    fid = uuid.uuid4().hex
    path = f"{storage.PREFIX}/{category}/{rid}/{fid}.{ECG_TYPES[ctype]}"
    try:
        result = await asyncio.to_thread(storage.put_object, path, data, ctype)
    except Exception as exc:
        logger.error("ECG upload failed: %s", type(exc).__name__)
        raise HTTPException(502, "File storage is unavailable, please try again")
    doc = {"id": fid, "record_id": rid, "registry_id": rec["registry_id"], "category": category, "label": label[:120], "storage_path": result["path"],
           "original_filename": (file.filename or "ecg")[:200], "content_type": ctype, "size": len(data),
           "uploaded_by": user["email"], "uploaded_at": now_iso(), "is_deleted": False}
    await db.ecg_files.insert_one(doc)
    await audit(user, "file_uploaded", registry_id=rec["registry_id"], file_id=fid, category=category)
    return {k: doc.get(k) for k in ECG_PUBLIC}


async def _get_ecg(fid):
    f = await db.ecg_files.find_one({"id": fid, "is_deleted": False}, {"_id": 0})
    if not f:
        raise HTTPException(404, "File not found")
    return f


@api.get("/ecg-files/{fid}/download")
async def download_ecg_file(fid: str, user=Depends(auth.get_user)):
    f = await _get_ecg(fid)
    try:
        data, _ = await asyncio.to_thread(storage.get_object, f["storage_path"])
    except Exception as exc:
        logger.error("ECG download failed: %s", type(exc).__name__)
        raise HTTPException(502, "File storage is unavailable, please try again")
    return Response(content=data, media_type=f["content_type"], headers={"Cache-Control": "no-store"})


@api.delete("/ecg-files/{fid}")
async def delete_ecg_file(fid: str, user=Depends(auth.get_user)):
    f = await _get_ecg(fid)
    if user["role"] != "faculty" and f["uploaded_by"] != user["email"]:
        raise HTTPException(403, "Only the uploader or Faculty can remove this file")
    await db.ecg_files.update_one({"id": fid}, {"$set": {"is_deleted": True, "deleted_at": now_iso(), "deleted_by": user["email"]}})
    await audit(user, "file_removed", registry_id=f["registry_id"], file_id=fid)
    return {"ok": True}


# ---------------- Patient PDF ----------------
@api.get("/records/{rid}/pdf")
async def record_pdf(rid: str, user=Depends(auth.get_user)):
    rec = await _get_record(rid)
    if rec.get("record_status") != "complete":
        raise HTTPException(409, "Mark the record complete before downloading the PDF")
    followups = await db.followups.find({"record_id": rid}, {"_id": 0}).sort("created_at", 1).to_list(100)
    files = await db.ecg_files.find({"record_id": rid, "is_deleted": False}, {"_id": 0}).sort("uploaded_at", 1).to_list(50)
    attachments = []
    for f in files:
        if f.get("category") == "thrombolysis_chart" and str(rec.get("fibrinolysis_given")) != "1":
            continue
        try:
            data, _ = await asyncio.to_thread(storage.get_object, f["storage_path"])
        except Exception as exc:
            logger.error("PDF attachment fetch failed: %s", type(exc).__name__)
            data = b""
        attachments.append({**f, "data": data, "category_label": CATEGORIES.get(f.get("category", "ecg"), "File")})
    pdf = await asyncio.to_thread(pdf_report.build_record_pdf, FORMS, FIELDS, rec, followups, attachments, user["email"], SERIAL_FIELDS)
    await audit(user, "pdf_downloaded", registry_id=rec["registry_id"])
    return Response(content=pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{rec["registry_id"]}.pdf"', "Cache-Control": "no-store",
        "Access-Control-Expose-Headers": "Content-Disposition"})


# ---------------- Export ----------------
class ExportIn(BaseModel):
    format: Literal["csv", "xlsx"]
    mode: Literal["coded", "labelled"] = "coded"
    include_identifiers: bool = False
    filtered: bool = False
    filters: Filters = Filters()


@api.post("/export")
async def export_data(body: ExportIn, user=Depends(auth.require_faculty)):
    query = build_query(body.filters, user) if body.filtered else {}
    records = await db.records.find(query, {"_id": 0}).sort("registry_id", 1).to_list(100000)
    ids = [r["id"] for r in records]
    followups = await db.followups.find({"record_id": {"$in": ids}}, {"_id": 0}).sort([("registry_id", 1), ("created_at", 1)]).to_list(500000)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    data, filename, media = exporter.build_export(FIELDS, records, followups, body.format, body.mode, body.include_identifiers, stamp, SERIAL_FIELDS)
    await audit(user, "export", format=body.format, mode=body.mode, row_count=len(records), followup_count=len(followups),
                identifiers_included=body.include_identifiers, filtered=body.filtered)
    return Response(content=data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{filename}"',
                                                             "Access-Control-Expose-Headers": "Content-Disposition"})


# ---------------- Audit ----------------
@api.get("/audit")
async def get_audit(page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200), action: Optional[str] = None,
                    user=Depends(auth.require_faculty)):
    q = {"action": action} if action else {}
    total = await db.audit_log.count_documents(q)
    items = await db.audit_log.find(q, {"_id": 0}).sort("ts", -1).skip((page - 1) * page_size).limit(page_size).to_list(page_size)
    return {"items": items, "total": total, "page": page, "page_size": page_size}


app.include_router(api)
app.add_middleware(CORSMiddleware, allow_credentials=True, allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
                   allow_methods=["*"], allow_headers=["*"])


async def ensure_indexes():
    for coll, models in INDEXES.items():
        for m in models:
            try:
                await db[coll].create_indexes([m])
            except Exception as exc:
                logger.error("ensure_indexes(%s.%s): %s", coll, m.document["name"], exc)


async def sync_dictionary():
    for f in FIELDS + SERIAL_FIELDS:
        await db.field_definitions.replace_one({"name": f["name"]}, f, upsert=True)
    await db.field_definitions.delete_many({"name": {"$nin": [f["name"] for f in FIELDS + SERIAL_FIELDS]}})


async def seed_faculty():
    email, pw = os.environ.get("SEED_FACULTY_EMAIL"), os.environ.get("SEED_FACULTY_PASSWORD")
    if not email or not pw:
        logger.warning("SEED_FACULTY_EMAIL / SEED_FACULTY_PASSWORD not set; no faculty seeded")
        return
    email = email.strip().lower()
    if await db.users.find_one({"email": email}):
        return
    await db.users.insert_one({"id": uuid.uuid4().hex, "email": email, "name": "Seeded Faculty", "role": "faculty",
                               "password_hash": auth.hash_password(pw), "active": True, "must_change_password": True,
                               "created_at": now_iso(), "created_by": "system"})
    logger.info("Seeded faculty account")


async def startup():
    await sync_dictionary()
    await seed_faculty()
    try:
        await asyncio.to_thread(storage.init_storage)
    except Exception as exc:
        logger.error("Storage init failed: %s", type(exc).__name__)
    app.state.index_task = asyncio.create_task(ensure_indexes())


async def shutdown():
    app.state.index_task.cancel()
    with suppress(asyncio.CancelledError):
        await app.state.index_task
    await client.close()
