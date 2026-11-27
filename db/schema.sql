-- ClaimPilot AI: Enterprise PostgreSQL Schema & Reference Data
-- Compatible with PostgreSQL 14+

CREATE TABLE IF NOT EXISTS policies (
  policy_no         text PRIMARY KEY,
  holder            text NOT NULL,
  age               int  NOT NULL DEFAULT 35,
  gender            text NOT NULL DEFAULT 'M',
  insurer           text NOT NULL,
  plan              text NOT NULL,
  tpa_name          text NOT NULL DEFAULT 'Medi Assist TPA',
  start_date        date NOT NULL,
  sum_insured       int  NOT NULL,
  utilized_amount   int  NOT NULL DEFAULT 0,
  room_rent_cap     int  NOT NULL,            -- INR per day
  icu_cap           int  NOT NULL DEFAULT 10000,
  copay_pct         int  NOT NULL DEFAULT 0,
  waiting_days      int  NOT NULL DEFAULT 30,
  ped_waiting_days  int  NOT NULL DEFAULT 730,
  ped_conditions    text[] NOT NULL DEFAULT '{}',
  exclusions        text[] NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS hospitals (
  hospital_id       text PRIMARY KEY,
  name              text UNIQUE NOT NULL,
  city              text NOT NULL,
  rohini_id         text NOT NULL,
  network_tier      text NOT NULL DEFAULT 'Preferred', -- Preferred | Standard | Watchlist
  avg_tat_hours     numeric(4,1) NOT NULL DEFAULT 2.4,
  historical_flag_rate numeric(4,1) NOT NULL DEFAULT 4.0,
  flag_reason       text NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS rate_card (
  item              text PRIMARY KEY,
  category          text NOT NULL DEFAULT 'procedure',
  benchmark         int  NOT NULL,
  irdai_non_payable boolean NOT NULL DEFAULT false
);

CREATE TABLE IF NOT EXISTS dx_info (
  keyword           text PRIMARY KEY,
  icd10_code        text NOT NULL,
  clinical_name     text NOT NULL,
  median_los        int  NOT NULL,
  package_benchmark int  NOT NULL DEFAULT 0,
  required_docs     text[] NOT NULL,
  clinical_notes    text NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS claims (
  id                serial PRIMARY KEY,
  claim_no          text UNIQUE NOT NULL,
  claim_type        text NOT NULL DEFAULT 'Final Discharge', -- Pre-Auth | Enhancement | Final Discharge
  policy_no         text NOT NULL REFERENCES policies(policy_no),
  patient_name      text NOT NULL,
  hospital          text NOT NULL,
  diagnosis         text NOT NULL,
  icd10_code        text NOT NULL DEFAULT '',
  procedure         text NOT NULL DEFAULT '',
  admit_date        date NOT NULL,
  discharge_date    date NOT NULL,
  room_rent_per_day int  NOT NULL DEFAULT 0,
  icu_days          int  NOT NULL DEFAULT 0,
  documents         text[] NOT NULL DEFAULT '{}',
  line_items        jsonb NOT NULL,
  claimed_amount    int  NOT NULL,
  approved_amount   int  NOT NULL DEFAULT 0,
  status            text NOT NULL DEFAULT 'Under review',
  sla_mins          int  NOT NULL DEFAULT 45,
  discharge_text    text NOT NULL DEFAULT '',
  analysis          jsonb,
  created_at        timestamptz NOT NULL DEFAULT now(),
  updated_at        timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS claims_policy_idx ON claims(policy_no, discharge_date);
CREATE INDEX IF NOT EXISTS claims_status_idx ON claims(status);

CREATE TABLE IF NOT EXISTS claim_events (
  id              serial PRIMARY KEY,
  claim_id        int NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  ts              timestamptz NOT NULL DEFAULT now(),
  actor           text NOT NULL,   -- hospital | ai | reviewer | siu | system
  event           text NOT NULL,
  note            text NOT NULL DEFAULT '',
  patient_visible boolean NOT NULL DEFAULT true
);

CREATE TABLE IF NOT EXISTS claim_messages (
  id              serial PRIMARY KEY,
  claim_id        int NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  ts              timestamptz NOT NULL DEFAULT now(),
  sender_role     text NOT NULL,   -- hospital | reviewer | ai_copilot
  message         text NOT NULL,
  attachments     text[] NOT NULL DEFAULT '{}'
);

-- Seed Policies across leading Indian health insurers
INSERT INTO policies (policy_no, holder, age, gender, insurer, plan, tpa_name, start_date, sum_insured, utilized_amount, room_rent_cap, icu_cap, copay_pct, waiting_days, ped_waiting_days, ped_conditions, exclusions) VALUES
 ('P1001','Arjun Mehta',34,'M','Star Health','Comprehensive Gold','Star Health In-House','2022-04-01',500000,0,5000,10000,0,30,730,'{}','{cosmetic,infertility,dental}'),
 ('P1002','Meera Nair',62,'F','Niva Bupa','ReAssure 2.0','Medi Assist TPA','2021-06-15',500000,45000,4000,8000,10,30,730,'{hypertension}','{cosmetic,infertility,dental}'),
 ('P1003','Karthik Sundaram',58,'M','Care Health','Care Supreme','Care Health Claims','2026-11-01',300000,0,4000,8000,0,30,730,'{diabetes}','{cosmetic,infertility,dental}'),
 ('P1004','Ravi Kumar',41,'M','HDFC ERGO','Optima Secure','HDFC ERGO Desk','2024-01-10',400000,40000,5000,10000,0,30,730,'{}','{cosmetic,infertility,dental}'),
 ('P1005','Sneha Iyer',54,'F','ICICI Lombard','Complete Health iHealth','ICICI Lombard TPA','2020-03-01',1000000,0,6000,14000,0,30,730,'{hypertension}','{cosmetic,infertility,dental}'),
 ('P1006','Vikram Malhotra',29,'M','Star Health','Young Star Silver','Medi Assist TPA','2025-05-10',500000,0,5000,10000,0,30,730,'{gallstones}','{cosmetic,infertility,dental}')
ON CONFLICT (policy_no) DO NOTHING;

-- Seed Hospital Network Master (with ROHINI IDs and Risk Tiers)
INSERT INTO hospitals (hospital_id, name, city, rohini_id, network_tier, avg_tat_hours, historical_flag_rate, flag_reason) VALUES
 ('H001','Apollo Hospitals, Greams Road','Chennai','8900080341001','Preferred',1.4,2.1,''),
 ('H002','Fortis Malar Hospital','Chennai','8900080341044','Standard',2.8,6.5,''),
 ('H003','Sankara Nethralaya','Chennai','8900080341099','Preferred',1.2,1.5,''),
 ('H004','Sunrise Multispeciality Hospital','Bengaluru','8900080412887','Watchlist',4.6,28.4,'Elevated LOS inflation & unbundled diagnostics across 14 recent claims'),
 ('H005','Kauvery Hospital','Chennai','8900080341112','Preferred',1.6,3.0,''),
 ('H006','City Care Hospital','Hyderabad','8900080501021','Standard',2.5,5.0,'')
ON CONFLICT (hospital_id) DO NOTHING;

-- Seed IRDAI & Insurer Benchmark Rate Card
INSERT INTO rate_card (item, category, benchmark, irdai_non_payable) VALUES
 ('room charges','room',5000,false),
 ('icu charges','room',10000,false),
 ('nursing charges','nursing',1200,false),
 ('ot charges','procedure',25000,false),
 ('knee implant','procedure',90000,false),
 ('ct scan','diagnostics',4500,false),
 ('mri','diagnostics',7000,false),
 ('blood tests','diagnostics',2500,false),
 ('dengue panel','diagnostics',1800,false),
 ('iv fluids','pharmacy',800,false),
 ('angioplasty stent','procedure',80000,false),
 ('phaco lens','procedure',12000,false),
 ('laparoscopic cholecystectomy','procedure',48000,false),
 ('consumables','consumables',0,true),
 ('ppe kit','consumables',0,true),
 ('registration fee','consumables',0,true),
 ('admin charges','consumables',0,true)
ON CONFLICT (item) DO NOTHING;

-- Seed Clinical Norms & ICD-10 Protocols
INSERT INTO dx_info (keyword, icd10_code, clinical_name, median_los, package_benchmark, required_docs, clinical_notes) VALUES
 ('appendic','K35.80','Acute Appendicitis',3,55000,'{discharge_summary,final_bill,id_proof,ot_notes}','Standard laparoscopic appendectomy requires OT notes & histopathology.'),
 ('knee','M17.11','Osteoarthritis of Knee (TKR)',6,195000,'{discharge_summary,final_bill,id_proof,implant_invoice,xray_report}','NPPA ceiling applies on knee implants; barcode/invoice mandatory.'),
 ('cataract','H25.9','Senile Cataract',1,35000,'{discharge_summary,final_bill,id_proof}','Day-care procedure; 24-month specific waiting period may apply on some plans.'),
 ('dengue','A90','Dengue Fever',4,32000,'{discharge_summary,final_bill,id_proof,lab_report}','Requires NS1/IgM positive lab report and platelet trend chart.'),
 ('angioplasty','I25.10','Coronary Artery Disease (PTCA)',3,165000,'{discharge_summary,final_bill,id_proof,cath_report}','Requires coronary angiogram / cath lab report and NPPA stent sticker.'),
 ('cholecyst','K80.20','Cholelithiasis (Gallstones)',2,68000,'{discharge_summary,final_bill,id_proof,ot_notes,usg_report}','Requires USG abdomen confirming gallstones + OT notes.')
ON CONFLICT (keyword) DO NOTHING;
