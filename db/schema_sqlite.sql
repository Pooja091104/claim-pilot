-- ClaimPilot AI: Zero-Config SQLite Schema & Seed Data

CREATE TABLE IF NOT EXISTS policies (
  policy_no         TEXT PRIMARY KEY,
  holder            TEXT NOT NULL,
  age               INTEGER NOT NULL DEFAULT 35,
  gender            TEXT NOT NULL DEFAULT 'M',
  insurer           TEXT NOT NULL,
  plan              TEXT NOT NULL,
  tpa_name          TEXT NOT NULL DEFAULT 'Medi Assist TPA',
  start_date        TEXT NOT NULL,
  sum_insured       INTEGER NOT NULL,
  utilized_amount   INTEGER NOT NULL DEFAULT 0,
  room_rent_cap     INTEGER NOT NULL,
  icu_cap           INTEGER NOT NULL DEFAULT 10000,
  copay_pct         INTEGER NOT NULL DEFAULT 0,
  waiting_days      INTEGER NOT NULL DEFAULT 30,
  ped_waiting_days  INTEGER NOT NULL DEFAULT 730,
  ped_conditions    TEXT NOT NULL DEFAULT '[]',
  exclusions        TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS hospitals (
  hospital_id          TEXT PRIMARY KEY,
  name                 TEXT UNIQUE NOT NULL,
  city                 TEXT NOT NULL,
  rohini_id            TEXT NOT NULL,
  network_tier         TEXT NOT NULL DEFAULT 'Preferred',
  avg_tat_hours        REAL NOT NULL DEFAULT 2.4,
  historical_flag_rate REAL NOT NULL DEFAULT 4.0,
  flag_reason          TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS rate_card (
  item              TEXT PRIMARY KEY,
  category          TEXT NOT NULL DEFAULT 'procedure',
  benchmark         INTEGER NOT NULL,
  irdai_non_payable INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS dx_info (
  keyword           TEXT PRIMARY KEY,
  icd10_code        TEXT NOT NULL,
  clinical_name     TEXT NOT NULL,
  median_los        INTEGER NOT NULL,
  package_benchmark INTEGER NOT NULL DEFAULT 0,
  required_docs     TEXT NOT NULL,
  clinical_notes    TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS claims (
  id                INTEGER PRIMARY KEY AUTOINCREMENT,
  claim_no          TEXT UNIQUE NOT NULL,
  claim_type        TEXT NOT NULL DEFAULT 'Final Discharge',
  policy_no         TEXT NOT NULL REFERENCES policies(policy_no),
  patient_name      TEXT NOT NULL,
  hospital          TEXT NOT NULL,
  diagnosis         TEXT NOT NULL,
  icd10_code        TEXT NOT NULL DEFAULT '',
  procedure         TEXT NOT NULL DEFAULT '',
  admit_date        TEXT NOT NULL,
  discharge_date    TEXT NOT NULL,
  room_rent_per_day INTEGER NOT NULL DEFAULT 0,
  icu_days          INTEGER NOT NULL DEFAULT 0,
  documents         TEXT NOT NULL DEFAULT '[]',
  line_items        TEXT NOT NULL,
  claimed_amount    INTEGER NOT NULL,
  approved_amount   INTEGER NOT NULL DEFAULT 0,
  status            TEXT NOT NULL DEFAULT 'Under review',
  sla_mins          INTEGER NOT NULL DEFAULT 45,
  discharge_text    TEXT NOT NULL DEFAULT '',
  analysis          TEXT,
  created_at        TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at        TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS claim_events (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  claim_id        INTEGER NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  ts              TEXT NOT NULL DEFAULT (datetime('now')),
  actor           TEXT NOT NULL,
  event           TEXT NOT NULL,
  note            TEXT NOT NULL DEFAULT '',
  patient_visible INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS claim_messages (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  claim_id        INTEGER NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  ts              TEXT NOT NULL DEFAULT (datetime('now')),
  sender_role     TEXT NOT NULL,
  message         TEXT NOT NULL,
  attachments     TEXT NOT NULL DEFAULT '[]'
);

INSERT OR IGNORE INTO policies VALUES
 ('P1001','Arjun Mehta',34,'M','Star Health','Comprehensive Gold','Star Health In-House','2022-04-01',500000,0,5000,10000,0,30,730,'[]','["cosmetic","infertility","dental"]'),
 ('P1002','Meera Nair',62,'F','Niva Bupa','ReAssure 2.0','Medi Assist TPA','2021-06-15',500000,45000,4000,8000,10,30,730,'["hypertension"]','["cosmetic","infertility","dental"]'),
 ('P1003','Karthik Sundaram',58,'M','Care Health','Care Supreme','Care Health Claims','2026-11-01',300000,0,4000,8000,0,30,730,'["diabetes"]','["cosmetic","infertility","dental"]'),
 ('P1004','Ravi Kumar',41,'M','HDFC ERGO','Optima Secure','HDFC ERGO Desk','2024-01-10',400000,40000,5000,10000,0,30,730,'[]','["cosmetic","infertility","dental"]'),
 ('P1005','Sneha Iyer',54,'F','ICICI Lombard','Complete Health iHealth','ICICI Lombard TPA','2020-03-01',1000000,0,6000,14000,0,30,730,'["hypertension"]','["cosmetic","infertility","dental"]'),
 ('P1006','Vikram Malhotra',29,'M','Star Health','Young Star Silver','Medi Assist TPA','2025-05-10',500000,0,5000,10000,0,30,730,'["gallstones"]','["cosmetic","infertility","dental"]');

INSERT OR IGNORE INTO hospitals VALUES
 ('H001','Apollo Hospitals, Greams Road','Chennai','8900080341001','Preferred',1.4,2.1,''),
 ('H002','Fortis Malar Hospital','Chennai','8900080341044','Standard',2.8,6.5,''),
 ('H003','Sankara Nethralaya','Chennai','8900080341099','Preferred',1.2,1.5,''),
 ('H004','Sunrise Multispeciality Hospital','Bengaluru','8900080412887','Watchlist',4.6,28.4,'Elevated LOS inflation & unbundled diagnostics across 14 recent claims'),
 ('H005','Kauvery Hospital','Chennai','8900080341112','Preferred',1.6,3.0,''),
 ('H006','City Care Hospital','Hyderabad','8900080501021','Standard',2.5,5.0,'');

INSERT OR IGNORE INTO rate_card VALUES
 ('room charges','room',5000,0),
 ('icu charges','room',10000,0),
 ('nursing charges','nursing',1200,0),
 ('ot charges','procedure',25000,0),
 ('knee implant','procedure',90000,0),
 ('ct scan','diagnostics',4500,0),
 ('mri','diagnostics',7000,0),
 ('blood tests','diagnostics',2500,0),
 ('dengue panel','diagnostics',1800,0),
 ('iv fluids','pharmacy',800,0),
 ('angioplasty stent','procedure',80000,0),
 ('phaco lens','procedure',12000,0),
 ('laparoscopic cholecystectomy','procedure',48000,0),
 ('consumables','consumables',0,1),
 ('ppe kit','consumables',0,1),
 ('registration fee','consumables',0,1),
 ('admin charges','consumables',0,1);

INSERT OR IGNORE INTO dx_info VALUES
 ('appendic','K35.80','Acute Appendicitis',3,55000,'["discharge_summary","final_bill","id_proof","ot_notes"]','Standard laparoscopic appendectomy requires OT notes & histopathology.'),
 ('knee','M17.11','Osteoarthritis of Knee (TKR)',6,195000,'["discharge_summary","final_bill","id_proof","implant_invoice","xray_report"]','NPPA ceiling applies on knee implants; barcode/invoice mandatory.'),
 ('cataract','H25.9','Senile Cataract',1,35000,'["discharge_summary","final_bill","id_proof"]','Day-care procedure; 24-month specific waiting period may apply on some plans.'),
 ('dengue','A90','Dengue Fever',4,32000,'["discharge_summary","final_bill","id_proof","lab_report"]','Requires NS1/IgM positive lab report and platelet trend chart.'),
 ('angioplasty','I25.10','Coronary Artery Disease (PTCA)',3,165000,'["discharge_summary","final_bill","id_proof","cath_report"]','Requires coronary angiogram / cath lab report and NPPA stent sticker.'),
 ('cholecyst','K80.20','Cholelithiasis (Gallstones)',2,68000,'["discharge_summary","final_bill","id_proof","ot_notes","usg_report"]','Requires USG abdomen confirming gallstones + OT notes.');
