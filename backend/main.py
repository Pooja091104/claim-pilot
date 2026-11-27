"""ClaimPilot AI FastAPI Backend (Local + Render Production Ready)."""
import asyncio
import logging
import os
from datetime import date, timedelta
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator

try:
    from backend import db as db_mod
    from backend.db import get_conn, bootstrap_database
    from backend.engine import analyze_claim, copilot_answer, extract_from_text, inr
except ImportError:
    import db as db_mod
    from db import get_conn, bootstrap_database
    from engine import analyze_claim, copilot_answer, extract_from_text, inr

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("claimpilot")

FRONT = os.path.join(os.path.dirname(__file__), "..", "frontend")
SEED_DEMO_DATA = os.getenv("SEED_DEMO_DATA", "1") == "1"
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]


def serialize_json(val):
    """Return raw dict/list for SQLite wrapper or Jsonb-compatible value for PostgreSQL."""
    if db_mod.ACTIVE_ENGINE == "postgresql":
        from psycopg.types.json import Jsonb
        return Jsonb(val)
    return val


def load_reference_data(cur):
    rates = {
        r["item"].lower(): {"benchmark": r["benchmark"], "irdai_non_payable": bool(r["irdai_non_payable"])}
        for r in cur.execute("SELECT * FROM rate_card")
    }
    dx_list = cur.execute("SELECT * FROM dx_info").fetchall()
    hospitals = {h["name"].lower(): h for h in cur.execute("SELECT * FROM hospitals")}
    return rates, dx_list, hospitals


def match_dx(dx_list, diagnosis: str, procedure: str = ""):
    blob = f"{diagnosis} {procedure}".lower()
    return next((r for r in dx_list if r["keyword"] in blob), None)


def count_prior_claims(cur, policy_no: str, discharge_date: date) -> int:
    window_start = discharge_date - timedelta(days=365)
    return cur.execute(
        "SELECT count(*) AS n FROM claims WHERE policy_no=%s AND discharge_date > %s AND discharge_date < %s",
        (policy_no, window_start, discharge_date),
    ).fetchone()["n"]


def insert_claim(cur, c: dict) -> str:
    pol = cur.execute("SELECT * FROM policies WHERE policy_no=%s", (c["policy_no"],)).fetchone()
    if not pol:
        raise HTTPException(404, f"Policy '{c['policy_no']}' not found")

    rates, dx_list, hospitals = load_reference_data(cur)
    dx = match_dx(dx_list, c["diagnosis"], c.get("procedure", ""))
    hosp = hospitals.get(c["hospital"].strip().lower())
    prior = count_prior_claims(cur, c["policy_no"], c["discharge_date"])

    analysis = analyze_claim(c, pol, rates, dx, prior, hosp)
    count = cur.execute("SELECT count(*) AS n FROM claims").fetchone()["n"]
    claim_no = c.get("claim_no") or f"CP-{1001 + count}"

    row = cur.execute(
        """INSERT INTO claims(
               claim_no, claim_type, policy_no, patient_name, hospital, diagnosis,
               icd10_code, procedure, admit_date, discharge_date, room_rent_per_day,
               icu_days, documents, line_items, claimed_amount, approved_amount,
               status, sla_mins, discharge_text, analysis
           ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           RETURNING id""",
        (
            claim_no,
            c.get("claim_type", "Final Discharge"),
            c["policy_no"],
            pol["holder"],
            c["hospital"],
            c["diagnosis"],
            analysis["icd10"],
            c.get("procedure", ""),
            c["admit_date"],
            c["discharge_date"],
            c.get("room_rent_per_day", 0),
            c.get("icu_days", 0),
            c.get("documents", []),
            serialize_json(c["line_items"]),
            analysis["payable"]["claimed"],
            analysis["payable"]["eligible"],
            c.get("status", "Under review"),
            c.get("sla_mins", 45),
            c.get("discharge_text", ""),
            serialize_json(analysis),
        ),
    ).fetchone()

    ev_sql = "INSERT INTO claim_events(claim_id, actor, event, note, patient_visible) VALUES (%s,%s,%s,%s,%s)"
    cur.execute(ev_sql, (row["id"], "hospital", "Cashless claim submitted", f"{c.get('claim_type', 'Final Discharge')} packet uploaded by {c['hospital']}", True))
    cur.execute(ev_sql, (row["id"], "ai", "ClaimPilot AI adjudication completed", analysis["recommendation"]["reason"], False))
    cur.execute(ev_sql, (row["id"], "system", "Assigned to insurer reviewer", f"Routed to {pol['tpa_name']} ({pol['insurer']} desk)", True))

    if analysis["missing_docs"]:
        cur.execute(
            "INSERT INTO claim_messages(claim_id, sender_role, message) VALUES (%s,%s,%s)",
            (row["id"], "ai_copilot", f"Pre-check detected missing document(s): {', '.join(m.replace('_', ' ') for m in analysis['missing_docs'])}."),
        )
    return claim_no


def seed_initial_claims(cur):
    if not SEED_DEMO_DATA:
        return
    if cur.execute("SELECT count(*) AS n FROM claims").fetchone()["n"] > 0:
        return
    logger.info("Seeding initial ClaimPilot AI demo claims...")
    d = date.fromisoformat
    it = lambda n, cat, q, a: {"name": n, "category": cat, "qty": q, "amount": a}
    core_docs = ["discharge_summary", "final_bill", "id_proof"]

    for no, adm, dis in [("CP-0901", "2026-03-02", "2026-03-04"), ("CP-0902", "2026-07-08", "2026-07-10")]:
        insert_claim(cur, {
            "claim_no": no,
            "policy_no": "P1004",
            "hospital": "City Care Hospital",
            "diagnosis": "Viral fever",
            "admit_date": d(adm),
            "discharge_date": d(dis),
            "room_rent_per_day": 5000,
            "documents": core_docs,
            "line_items": [it("Pharmacy", "pharmacy", 1, 20000)],
            "status": "Settled",
        })

    samples = [
        {
            "claim_no": "CP-1001",
            "claim_type": "Final Discharge",
            "policy_no": "P1001",
            "hospital": "Apollo Hospitals, Greams Road",
            "diagnosis": "Acute appendicitis",
            "procedure": "Laparoscopic appendectomy",
            "admit_date": d("2026-11-10"),
            "discharge_date": d("2026-11-13"),
            "room_rent_per_day": 4500,
            "documents": core_docs + ["ot_notes"],
            "sla_mins": 22,
            "line_items": [
                it("Room charges", "room", 3, 13500),
                it("OT charges", "procedure", 1, 24000),
                it("Blood tests", "diagnostics", 1, 2200),
                it("Pharmacy", "pharmacy", 1, 9800),
            ],
        },
        {
            "claim_no": "CP-1002",
            "claim_type": "Final Discharge",
            "policy_no": "P1002",
            "hospital": "Fortis Malar Hospital",
            "diagnosis": "Osteoarthritis knee",
            "procedure": "Total knee replacement",
            "admit_date": d("2026-11-12"),
            "discharge_date": d("2026-11-18"),
            "room_rent_per_day": 7500,
            "documents": core_docs + ["xray_report"],
            "sla_mins": 18,
            "line_items": [
                it("Room charges", "room", 6, 45000),
                it("OT charges", "procedure", 1, 38000),
                it("Knee implant", "procedure", 1, 148000),
                it("Consumables", "consumables", 1, 6400),
                it("Physiotherapy", "other", 1, 9000),
                it("Pharmacy", "pharmacy", 1, 14500),
            ],
        },
        {
            "claim_no": "CP-1003",
            "claim_type": "Pre-Auth",
            "policy_no": "P1003",
            "hospital": "Sankara Nethralaya",
            "diagnosis": "Senile cataract",
            "procedure": "Phacoemulsification with IOL",
            "admit_date": d("2026-11-20"),
            "discharge_date": d("2026-11-21"),
            "room_rent_per_day": 3500,
            "documents": core_docs,
            "sla_mins": 34,
            "line_items": [
                it("Room charges", "room", 1, 3500),
                it("OT charges", "procedure", 1, 18000),
                it("Phaco lens", "procedure", 1, 11000),
                it("Pharmacy", "pharmacy", 1, 2500),
            ],
        },
        {
            "claim_no": "CP-1004",
            "claim_type": "Final Discharge",
            "policy_no": "P1004",
            "hospital": "Sunrise Multispeciality Hospital",
            "diagnosis": "Dengue fever with thrombocytopenia",
            "procedure": "",
            "admit_date": d("2026-11-02"),
            "discharge_date": d("2026-11-11"),
            "room_rent_per_day": 5000,
            "documents": core_docs,
            "sla_mins": 11,
            "line_items": [
                it("Room charges", "room", 9, 45000),
                it("Dengue panel", "diagnostics", 1, 9500),
                it("IV fluids", "pharmacy", 1, 6000),
                it("Pharmacy", "pharmacy", 1, 27000),
                it("Doctor visits", "other", 1, 12500),
            ],
        },
        {
            "claim_no": "CP-1005",
            "claim_type": "Final Discharge",
            "policy_no": "P1005",
            "hospital": "Kauvery Hospital",
            "diagnosis": "Coronary artery disease",
            "procedure": "Coronary angioplasty with stent",
            "admit_date": d("2026-11-22"),
            "discharge_date": d("2026-11-25"),
            "room_rent_per_day": 6000,
            "documents": core_docs + ["cath_report"],
            "sla_mins": 29,
            "line_items": [
                it("Room charges", "room", 3, 18000),
                it("OT charges", "procedure", 1, 30000),
                it("Angioplasty stent", "procedure", 1, 78000),
                it("Blood tests", "diagnostics", 1, 3000),
                it("Pharmacy", "pharmacy", 1, 12000),
                it("Consumables", "consumables", 1, 2500),
            ],
        },
        {
            "claim_no": "CP-1006",
            "claim_type": "Enhancement",
            "policy_no": "P1006",
            "hospital": "City Care Hospital",
            "diagnosis": "Cholelithiasis (Gallstones)",
            "procedure": "Laparoscopic cholecystectomy",
            "admit_date": d("2026-11-23"),
            "discharge_date": d("2026-11-25"),
            "room_rent_per_day": 4500,
            "documents": core_docs + ["ot_notes", "usg_report"],
            "sla_mins": 38,
            "line_items": [
                it("Room charges", "room", 2, 9000),
                it("Laparoscopic cholecystectomy", "procedure", 1, 46000),
                it("Blood tests", "diagnostics", 1, 2400),
                it("Pharmacy", "pharmacy", 1, 7600),
            ],
        },
    ]
    for s in samples:
        insert_claim(cur, s)


RENDER_URL = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")
KEEP_ALIVE_INTERVAL = int(os.getenv("KEEP_ALIVE_INTERVAL", "600"))  # seconds (default 10 min)


async def _keep_alive_loop():
    """Ping our own /api/health every KEEP_ALIVE_INTERVAL seconds to prevent Render spin-down."""
    if not RENDER_URL:
        return  # local dev — skip
    await asyncio.sleep(30)  # wait for startup to complete
    logger.info("Keep-alive pinger started → %s/api/health every %ds", RENDER_URL, KEEP_ALIVE_INTERVAL)
    async with httpx.AsyncClient(timeout=10) as client:
        while True:
            try:
                r = await client.get(f"{RENDER_URL}/api/health")
                logger.debug("Keep-alive ping: %s", r.status_code)
            except Exception as exc:
                logger.warning("Keep-alive ping failed: %s", exc)
            await asyncio.sleep(KEEP_ALIVE_INTERVAL)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    bootstrap_database(seed_initial_claims)
    task = asyncio.create_task(_keep_alive_loop())
    yield
    task.cancel()


app = FastAPI(title="ClaimPilot AI", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


class ClaimIn(BaseModel):
    policy_no: str = Field(min_length=1)
    hospital: str = Field(min_length=1)
    diagnosis: str = Field(min_length=1)
    procedure: str = ""
    claim_type: str = "Final Discharge"
    admit_date: date
    discharge_date: date
    room_rent_per_day: int = Field(default=0, ge=0)
    icu_days: int = Field(default=0, ge=0)
    documents: list[str] = []
    line_items: list[dict] = Field(min_length=1)
    discharge_text: str = ""

    @model_validator(mode="after")
    def validate_dates(self):
        if self.discharge_date < self.admit_date:
            raise ValueError("discharge_date cannot be earlier than admit_date")
        return self


class DecisionIn(BaseModel):
    action: str
    note: str = ""


class CopilotIn(BaseModel):
    question: str = Field(min_length=1)
    role: str = "reviewer"


class SimulateIn(BaseModel):
    documents: list[str] | None = None
    room_rent_per_day: int | None = None


class HospitalReplyIn(BaseModel):
    message: str = Field(min_length=1)
    added_documents: list[str] = []


@app.get("/api/health")
def health():
    try:
        with get_conn() as conn:
            n = conn.execute("SELECT count(*) AS n FROM claims").fetchone()["n"]
        return {
            "status": "ok",
            "version": "2.0.0",
            "database": db_mod.ACTIVE_ENGINE,
            "claims_count": n,
        }
    except Exception as exc:
        logger.exception("Healthcheck failed")
        return JSONResponse(status_code=503, content={"status": "unhealthy", "detail": str(exc)})


@app.get("/api/policies")
def list_policies():
    with get_conn() as conn:
        return conn.execute(
            "SELECT policy_no, holder, insurer, plan, sum_insured, utilized_amount, room_rent_cap, copay_pct, tpa_name FROM policies ORDER BY policy_no"
        ).fetchall()


@app.get("/api/hospitals")
def list_hospitals():
    with get_conn() as conn:
        return conn.execute("SELECT * FROM hospitals ORDER BY hospital_id").fetchall()


@app.get("/api/claims")
def list_claims(insurer: str | None = Query(None), risk: str | None = Query(None)):
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT c.claim_no, c.claim_type, c.patient_name, c.hospital, c.diagnosis, c.icd10_code,
                      c.status, c.claimed_amount, c.approved_amount, c.sla_mins, c.analysis,
                      p.insurer, p.plan, p.tpa_name
               FROM claims c
               JOIN policies p ON p.policy_no = c.policy_no
               WHERE c.status <> 'Settled'
               ORDER BY c.id DESC"""
        ).fetchall()

    out = []
    for r in rows:
        a = r.pop("analysis") or {}
        fraud = a.get("fraud", {})
        rec = a.get("recommendation", {})
        pay = a.get("payable", {})
        r["risk"] = fraud.get("score", 0)
        r["risk_band"] = fraud.get("band", "low")
        r["action"] = rec.get("action", "fast_track")
        r["eligible_amount"] = pay.get("eligible", r["approved_amount"])
        if insurer and insurer != "All" and r["insurer"] != insurer:
            continue
        if risk and risk != "All" and r["risk_band"] != risk.lower():
            continue
        out.append(r)
    return out


@app.get("/api/claims/{no}")
def get_claim(no: str):
    with get_conn() as conn:
        c = conn.execute(
            """SELECT c.*, p.insurer, p.plan, p.tpa_name, p.sum_insured, p.utilized_amount,
                      p.room_rent_cap, p.copay_pct, p.start_date AS policy_start, p.age, p.gender
               FROM claims c JOIN policies p ON p.policy_no = c.policy_no
               WHERE c.claim_no=%s""",
            (no.upper(),),
        ).fetchone()
        if not c:
            raise HTTPException(404, "Claim not found")
        c["events"] = conn.execute(
            "SELECT ts, actor, event, note, patient_visible FROM claim_events WHERE claim_id=%s ORDER BY id",
            (c["id"],),
        ).fetchall()
        c["messages"] = conn.execute(
            "SELECT ts, sender_role, message, attachments FROM claim_messages WHERE claim_id=%s ORDER BY id",
            (c["id"],),
        ).fetchall()
        return c


@app.post("/api/claims")
def submit_claim(c: ClaimIn):
    with get_conn() as conn:
        no = insert_claim(conn.cursor(), c.model_dump())
        conn.commit()
        return {"claim_no": no}


STATUS_MAP = {
    "approve": "Approved",
    "query": "Query raised",
    "reject": "Rejected",
    "escalate": "Under SIU review",
}


@app.post("/api/claims/{no}/decision")
def decide_claim(no: str, d: DecisionIn):
    if d.action not in STATUS_MAP:
        raise HTTPException(400, "Unknown reviewer action")
    with get_conn() as conn:
        c = conn.execute(
            "UPDATE claims SET status=%s, updated_at=CURRENT_TIMESTAMP WHERE claim_no=%s RETURNING id, analysis",
            (STATUS_MAP[d.action], no.upper()),
        ).fetchone()
        if not c:
            raise HTTPException(404, "Claim not found")
        default_note = {
            "approve": f"Cashless authorization issued for {inr(c['analysis']['payable']['eligible'])}.",
            "query": "Clarification / missing documents requested from hospital desk.",
            "reject": "Claim declined per policy terms cited in decision trace.",
            "escalate": "Flagged for Special Investigation Unit (SIU) field verification.",
        }[d.action]
        note = d.note.strip() or default_note
        conn.execute(
            "INSERT INTO claim_events(claim_id, actor, event, note, patient_visible) VALUES (%s,'reviewer',%s,%s,%s)",
            (c["id"], STATUS_MAP[d.action], note, d.action != "escalate"),
        )
        if d.action == "query":
            conn.execute(
                "INSERT INTO claim_messages(claim_id, sender_role, message) VALUES (%s,'reviewer',%s)",
                (c["id"], note),
            )
        conn.commit()
    return {"status": STATUS_MAP[d.action]}


@app.post("/api/claims/{no}/hospital-reply")
def hospital_reply(no: str, body: HospitalReplyIn):
    """Hospital responds to a query or uploads missing docs -> re-runs AI adjudication automatically."""
    with get_conn() as conn:
        c = conn.execute("SELECT * FROM claims WHERE claim_no=%s", (no.upper(),)).fetchone()
        if not c:
            raise HTTPException(404, "Claim not found")
        pol = conn.execute("SELECT * FROM policies WHERE policy_no=%s", (c["policy_no"],)).fetchone()
        rates, dx_list, hospitals = load_reference_data(conn.cursor())
        dx = match_dx(dx_list, c["diagnosis"], c["procedure"])
        hosp = hospitals.get(c["hospital"].strip().lower())
        prior = count_prior_claims(conn.cursor(), c["policy_no"], c["discharge_date"])

        updated_docs = sorted(set(c["documents"]) | set(body.added_documents))
        c_copy = dict(c, documents=updated_docs)
        new_analysis = analyze_claim(c_copy, pol, rates, dx, prior, hosp)

        conn.execute(
            """UPDATE claims SET documents=%s, analysis=%s, approved_amount=%s, status='Under review', updated_at=CURRENT_TIMESTAMP
               WHERE id=%s""",
            (updated_docs, serialize_json(new_analysis), new_analysis["payable"]["eligible"], c["id"]),
        )
        conn.execute(
            "INSERT INTO claim_messages(claim_id, sender_role, message, attachments) VALUES (%s,'hospital',%s,%s)",
            (c["id"], body.message, body.added_documents),
        )
        conn.execute(
            "INSERT INTO claim_events(claim_id, actor, event, note, patient_visible) VALUES (%s,'hospital',%s,%s,%s)",
            (c["id"], "Hospital submitted clarification", body.message, True),
        )
        conn.execute(
            "INSERT INTO claim_events(claim_id, actor, event, note, patient_visible) VALUES (%s,'ai',%s,%s,%s)",
            (c["id"], "AI re-adjudication completed", new_analysis["recommendation"]["reason"], False),
        )
        conn.commit()
    return {"status": "Under review", "analysis": new_analysis}


@app.post("/api/claims/{no}/simulate")
def simulate_claim(no: str, sim: SimulateIn):
    """Non-destructive counterfactual What-If simulation for reviewer decision support."""
    with get_conn() as conn:
        c = conn.execute("SELECT * FROM claims WHERE claim_no=%s", (no.upper(),)).fetchone()
        if not c:
            raise HTTPException(404, "Claim not found")
        pol = conn.execute("SELECT * FROM policies WHERE policy_no=%s", (c["policy_no"],)).fetchone()
        rates, dx_list, hospitals = load_reference_data(conn.cursor())
        dx = match_dx(dx_list, c["diagnosis"], c["procedure"])
        hosp = hospitals.get(c["hospital"].strip().lower())
        prior = count_prior_claims(conn.cursor(), c["policy_no"], c["discharge_date"])

        c_sim = dict(c)
        if sim.documents is not None:
            c_sim["documents"] = sim.documents
        if sim.room_rent_per_day is not None:
            c_sim["room_rent_per_day"] = sim.room_rent_per_day
        return analyze_claim(c_sim, pol, rates, dx, prior, hosp)


@app.post("/api/claims/{no}/copilot")
def ask_copilot(no: str, body: CopilotIn):
    with get_conn() as conn:
        c = conn.execute("SELECT * FROM claims WHERE claim_no=%s", (no.upper(),)).fetchone()
        if not c:
            raise HTTPException(404, "Claim not found")
        pol = conn.execute("SELECT * FROM policies WHERE policy_no=%s", (c["policy_no"],)).fetchone()
    return copilot_answer(c, pol, body.question, body.role)


@app.get("/api/track/{no}")
def track_claim(no: str):
    """Privacy-isolated patient portal endpoint: zero fraud scores, zero internal notes."""
    with get_conn() as conn:
        c = conn.execute(
            """SELECT c.id, c.claim_no, c.patient_name, c.hospital, c.diagnosis, c.status,
                      c.claimed_amount, c.approved_amount, c.analysis, p.insurer, p.plan
               FROM claims c JOIN policies p ON p.policy_no = c.policy_no
               WHERE c.claim_no=%s""",
            (no.upper(),),
        ).fetchone()
        if not c:
            raise HTTPException(404, "No cashless claim found with that number")
        a = c.pop("analysis") or {}
        c["missing_docs"] = a.get("missing_docs", [])
        c["events"] = conn.execute(
            "SELECT ts, event, note FROM claim_events WHERE claim_id=%s AND patient_visible=%s ORDER BY id",
            (c.pop("id"), True),
        ).fetchall()
        return c


@app.post("/api/extract")
def extract_summary(body: dict):
    return extract_from_text(body.get("text", ""))


@app.get("/api/analytics")
def analytics():
    """Executive TPA & Insurer Command Analytics."""
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT c.claim_no, c.claimed_amount, c.approved_amount, c.status, c.hospital,
                      p.insurer, c.analysis
               FROM claims c JOIN policies p ON p.policy_no = c.policy_no
               WHERE c.status <> 'Settled'"""
        ).fetchall()

    total_claimed = sum(r["claimed_amount"] for r in rows)
    total_eligible = sum((r["analysis"]["payable"]["eligible"] if r["analysis"] else 0) for r in rows)
    leakage_prevented = sum((r["analysis"]["payable"]["deducted"] if r["analysis"] else 0) for r in rows)
    fraud_flagged_amt = sum(
        r["claimed_amount"] for r in rows
        if r["analysis"] and r["analysis"]["fraud"]["score"] >= 60
    )
    stp_count = sum(
        1 for r in rows
        if r["analysis"] and r["analysis"]["recommendation"]["action"] in ("fast_track", "partial_approve")
    )
    by_insurer = {}
    for r in rows:
        ins = r["insurer"]
        b = by_insurer.setdefault(ins, {"insurer": ins, "claims": 0, "claimed": 0, "leakage_saved": 0})
        b["claims"] += 1
        b["claimed"] += r["claimed_amount"]
        if r["analysis"]:
            b["leakage_saved"] += r["analysis"]["payable"]["deducted"]

    return {
        "active_claims": len(rows),
        "total_claimed": total_claimed,
        "total_eligible": total_eligible,
        "leakage_prevented": leakage_prevented,
        "fraud_flagged_amount": fraud_flagged_amt,
        "auto_triage_pct": round((stp_count / len(rows) * 100) if rows else 0),
        "avg_ai_tat_mins": 1.8,
        "industry_tat_mins": 240,
        "by_insurer": list(by_insurer.values()),
    }


app.mount("/static", StaticFiles(directory=FRONT), name="static")


@app.get("/")
def index():
    return FileResponse(os.path.join(FRONT, "index.html"))
