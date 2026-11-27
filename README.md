# ClaimPilot AI

> **Explainable AI-powered cashless claims, fraud detection and real-time claim tracking**

Enterprise cashless health-insurance adjudication, forensic billing, and discharge status copilot built for insurers & TPAs (**Star Health, Niva Bupa, Care Health, HDFC ERGO, ICICI Lombard, Medi Assist**), hospitals, and patients.

---

## Deploy to Render (Production + Managed PostgreSQL)

Everything required for Render is pre-configured in **`render.yaml`**, **`Procfile`**, **`runtime.txt`**, and **`requirements.txt`**.

### Option A: 1-Click Render Blueprint (Recommended)
1. Push this folder to a **GitHub** (or GitLab) repository.
2. In the **Render Dashboard**, click **New + → Blueprint**.
3. Connect your repository — Render automatically reads [`render.yaml`](render.yaml) and provisions:
   - **`claimpilot-db`**: Managed PostgreSQL database (`claimpilot`).
   - **`claimpilot-ai`**: Python Web Service running:
     - Build: `pip install --upgrade pip && pip install -r requirements.txt`
     - Start: `uvicorn backend.main:app --host 0.0.0.0 --port $PORT --workers 2`
     - Health Check: `/api/health`
     - Env Vars: `DATABASE_URL` (auto-linked), `REQUIRE_POSTGRES=1`, `SEED_DEMO_DATA=1`
4. Click **Apply** — on first boot, ClaimPilot AI acquires a PostgreSQL advisory lock, applies `db/schema.sql`, seeds all sample claims, and goes live.

### Option B: Manual Render Setup
If creating services manually in Render:
1. Create a **PostgreSQL** database (`claimpilot`) and copy its **Internal Database URL**.
2. Create a **Web Service** pointing to your repo:
   - **Runtime**: `Python 3`
   - **Build Command**: `pip install --upgrade pip && pip install -r requirements.txt`
   - **Start Command**: `uvicorn backend.main:app --host 0.0.0.0 --port $PORT --workers 2`
   - **Health Check Path**: `/api/health`
   - **Environment Variables**:
     - `DATABASE_URL` = `<your Render Internal Database URL>`
     - `PYTHON_VERSION` = `3.12.10`
     - `REQUIRE_POSTGRES` = `1`
     - `SEED_DEMO_DATA` = `1`
     - `CORS_ORIGINS` = `*`

---

## Run Locally (One Command — Zero Setup)

Run either of these from the `claimpilot` folder:

```powershell
# PowerShell
.\run.ps1
```

Or double-click **`run.bat`**, or run directly:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --port 8000
```

Open **http://localhost:8000** in your browser.

### Dual-Database Architecture
- **Production (Render)**: Connects to PostgreSQL via `DATABASE_URL` (`postgres://` and `postgresql://` both supported), enforces `REQUIRE_POSTGRES=1`, and uses PostgreSQL advisory locks (`pg_advisory_lock`) so multi-worker startups initialize `db/schema.sql` safely.
- **Local Zero-Config**: Automatically falls back to `db/claimpilot.db` (`db/schema_sqlite.sql`) if PostgreSQL is not running locally.

---

## Hackathon Demo Flow (4 Minutes)

1. **Insurer Reviewer · `CP-1001` (Star Health · Appendicitis)**: Clean claim, 0 deductions, Risk 0/100 → **Fast-Track STP Approval** in 1 click.
2. **Insurer Reviewer · `CP-1002` (Niva Bupa / Medi Assist · Total Knee Replacement)**:
   - Missing `implant_invoice`, room rent ₹7,500/day vs ₹4,000/day cap (**IRDAI proportionate deduction math shown**), knee implant billed at ₹1,48,000 vs ₹90,000 NPPA benchmark, ₹6,400 IRDAI non-payable consumables, 10% co-pay.
   - Use **What-If Adjudication Simulator** on the right to preview what happens if the hospital uploads the implant invoice or stays within room cap.
   - Click **Draft query** in the **ClaimPilot AI Copilot** to generate a ready-to-send hospital query.
3. **Insurer Reviewer · `CP-1003` (Care Health · Cataract) & `CP-1006` (Star Health · Gallstones)**:
   - `CP-1003`: Admitted 19 days after policy inception → **Clause 4.1 (30-Day Initial Waiting Period)** violation.
   - `CP-1006`: Declared PED (`gallstones`) within 730-day waiting period → **Clause 4.2 (PED Waiting Period)** violation.
4. **Insurer Reviewer · `CP-1004` (HDFC ERGO · Dengue at Watchlist Hospital)**:
   - High Fraud Risk (**95/100**): `REPEAT_CLAIMANT`, `LOS_ANOMALY` (9d vs 4d median), `BILL_INFLATION`, `ROUND_TOTAL` (₹1,00,000), `WATCHLIST_HOSPITAL` (`28.4%` flag rate), `DOC_GAPS`.
   - Click **SIU brief** in AI Copilot → **Escalate SIU**.
5. **Hospital Desk**:
   - Switch to **Hospital Desk**, open `CP-1002`, upload the missing `implant_invoice` in the **Action Required** card, and watch AI **re-adjudicate live**!
   - Click **+ New Claim**, load a clinical preset or paste discharge summary text → **Auto-Fill from Summary** → **Submit & Run AI Adjudication**.
6. **Patient Tracker**:
   - Switch to **Patient Tracker** and look up `CP-1002` or `CP-1004`: privacy-isolated `/api/track/{no}` shows a clean 4-stage milestone stepper and plain-language updates — **zero fraud scores or internal SIU notes ever exposed**.
7. **TPA Analytics**:
   - View live **Leakage & Overbilling Saved**, **SIU Fraud Flagged**, **AI Turnaround Speed**, insurer breakdown, and **ROHINI Hospital Risk Registry**.
