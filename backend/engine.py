"""Explainable AI Adjudication, Forensic Billing, Fraud Detection & Copilot Engine."""
import re
from datetime import date


def inr(n: float | int) -> str:
    """Format an integer/float amount in Indian Rupee notation."""
    val = round(n)
    s = str(abs(val))
    if len(s) > 3:
        last3 = s[-3:]
        rest = s[:-3]
        groups = []
        while len(rest) > 2:
            groups.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.append(rest)
        formatted = ",".join(reversed(groups)) + "," + last3
    else:
        formatted = s
    return f"{'-' if val < 0 else ''}₹{formatted}"


DEFAULT_DOCS = ["discharge_summary", "final_bill", "id_proof"]


def extract_from_text(text: str) -> dict:
    """Extract structured claim fields & line items from raw discharge summary text."""
    def find(pattern: str) -> str | None:
        m = re.search(pattern, text, re.I | re.M)
        return m.group(1).strip() if m else None

    out = {}
    mapping = {
        "hospital": r"(?:hospital|facility|centre|center)\s*[:\-]\s*(.+)",
        "policy_no": r"(?:policy\s*(?:no|number|#)?)\s*[:\-]\s*([A-Z0-9\-]+)",
        "diagnosis": r"(?:final\s+)?diagnosis\s*[:\-]\s*(.+)",
        "procedure": r"(?:procedure|surgery|intervention)\s*[:\-]\s*(.+)",
        "admit_date": r"admi\w*[^:\n]*[:\-]\s*(\d{4}-\d{2}-\d{2})",
        "discharge_date": r"discharge[^:\n]*[:\-]\s*(\d{4}-\d{2}-\d{2})",
        "room_rent_per_day": r"room\s*rent[^:\n]*[:\-]\s*(?:rs\.?|inr|₹)?\s*([\d,]+)",
    }
    for key, pat in mapping.items():
        val = find(pat)
        if val:
            if key == "room_rent_per_day":
                out[key] = int(val.replace(",", ""))
            else:
                out[key] = val

    # Parse line items like "Room charges, room, 3, 13500" or "- Knee implant: Rs. 148000"
    items = []
    for line in text.splitlines():
        m_csv = re.match(r"^\s*([^,\n]+),\s*(room|nursing|procedure|diagnostics|pharmacy|consumables|other)\s*,\s*(\d+)\s*,\s*(\d+)\s*$", line, re.I)
        if m_csv:
            items.append({
                "name": m_csv.group(1).strip(),
                "category": m_csv.group(2).strip().lower(),
                "qty": int(m_csv.group(3)),
                "amount": int(m_csv.group(4)),
            })
    if items:
        out["line_items"] = items

    # Auto-detect mentioned documents
    doc_hints = {
        "discharge_summary": r"discharge\s*summary",
        "final_bill": r"final\s*bill|itemized\s*bill",
        "id_proof": r"id\s*proof|aadhaar|pan\s*card|kyc",
        "ot_notes": r"ot\s*notes|operative\s*notes|surgery\s*notes",
        "lab_report": r"lab\s*report|ns1|igm|cbc|pathology",
        "xray_report": r"x[\-\s]?ray|radiograph",
        "implant_invoice": r"implant\s*invoice|implant\s*sticker|stent\s*sticker",
        "cath_report": r"cath\s*report|angiogram|coronary",
        "usg_report": r"usg|ultrasound",
    }
    detected_docs = [doc for doc, pat in doc_hints.items() if re.search(pat, text, re.I)]
    if detected_docs:
        out["documents"] = detected_docs

    return out


def analyze_claim(c: dict, pol: dict, rates: dict, dx: dict | None, prior: int, hosp: dict | None = None) -> dict:
    """
    Run multi-layer explainable adjudication:
      1. Document & clinical completeness
      2. Policy rules, waiting periods, PED, exclusions, sum insured & IRDAI proportionate math
      3. Forensic billing intelligence (IRDAI non-payables, rate benchmarks, duplicates)
      4. Reason-coded fraud & abuse scoring (0-100)
      5. Human-in-the-loop recommendation + counterfactual hints
    """
    items = c["line_items"]
    total = sum(int(i["amount"]) for i in items)
    los = max((c["discharge_date"] - c["admit_date"]).days, 1)
    since = (c["admit_date"] - pol["start_date"]).days
    remaining_si = max(0, int(pol["sum_insured"]) - int(pol.get("utilized_amount", 0)))

    checks, deductions, signals = [], [], []

    def add_check(cid: str, title: str, verdict: str, detail: str, clause: str = ""):
        checks.append({
            "id": cid,
            "title": title,
            "verdict": verdict,
            "detail": detail,
            "clause": clause,
        })

    def add_deduction(reason: str, amount: int, category: str, formula: str = ""):
        if amount > 0:
            deductions.append({
                "reason": reason,
                "amount": int(amount),
                "category": category,
                "formula": formula,
            })

    # 1. Document & clinical completeness
    req_docs = list(dx["required_docs"]) if dx else list(DEFAULT_DOCS)
    missing = [d for d in req_docs if d not in c["documents"]]
    add_check(
        "docs",
        "Document & Clinical Completeness",
        "warn" if missing else "pass",
        f"Missing mandatory proof: {', '.join(m.replace('_', ' ') for m in missing)}"
        if missing
        else f"All {len(req_docs)} protocol-mandated documents verified ({', '.join(d.replace('_', ' ') for d in req_docs)})",
        clause="IRDAI Claim Documentation Protocol",
    )

    # 2. Policy Rules: Initial waiting period, PED waiting period, Exclusions, Sum Insured, Room Rent
    blocked = False
    block_reason = ""
    text_blob = f"{c['diagnosis']} {c.get('procedure', '')}".lower()

    if since < pol["waiting_days"]:
        blocked = True
        block_reason = f"Clause 4.1 (30-Day Initial Waiting Period): admitted {since} days after policy inception."
        add_check(
            "wait",
            "Initial Waiting Period",
            "fail",
            f"Admitted {since} days after policy start ({pol['start_date']}); {pol['waiting_days']}-day initial waiting period applies.",
            clause="Clause 4.1 · Initial Waiting Period",
        )
    else:
        add_check(
            "wait",
            "Initial Waiting Period",
            "pass",
            f"Policy active for {since} days prior to admission (threshold: {pol['waiting_days']} days).",
            clause="Clause 4.1",
        )

    # Pre-existing disease (PED) check
    ped_hits = [p for p in pol.get("ped_conditions", []) if p.lower() in text_blob]
    ped_days = int(pol.get("ped_waiting_days", 730))
    if ped_hits and since < ped_days:
        blocked = True
        block_reason = f"Clause 4.2 (PED Waiting Period): declared condition '{ped_hits[0]}' requires {ped_days} days; policy age is {since} days."
        add_check(
            "ped",
            "Pre-Existing Disease (PED) Check",
            "fail",
            f"Diagnosis relates to declared PED ({', '.join(ped_hits)}); {since} days elapsed vs {ped_days}-day PED waiting period.",
            clause="Clause 4.2 · PED Waiting Period",
        )
    else:
        add_check(
            "ped",
            "Pre-Existing Disease (PED) Check",
            "pass",
            "No restricted PED waiting period conflict detected.",
            clause="Clause 4.2",
        )

    # Exclusions
    excl_hits = [x for x in pol.get("exclusions", []) if x.lower() in text_blob]
    if excl_hits:
        blocked = True
        block_reason = f"Clause 4.8 (Permanent Exclusions): matches excluded category {', '.join(excl_hits)}."
    add_check(
        "excl",
        "Policy Exclusions",
        "fail" if excl_hits else "pass",
        f"Matches permanent policy exclusion: {', '.join(excl_hits)}" if excl_hits else "No permanent policy exclusions matched.",
        clause="Clause 4.8 · Standard Exclusions",
    )

    # Room Rent & IRDAI Proportionate Deduction
    rent = int(c.get("room_rent_per_day", 0))
    cap = int(pol["room_rent_cap"])
    if rent > cap and rent > 0:
        prop_ratio = 1.0 - (cap / rent)
        room_and_assoc = sum(int(i["amount"]) for i in items if i["category"] in ("room", "nursing"))
        cut = round(room_and_assoc * prop_ratio)
        formula = f"{inr(room_and_assoc)} × (1 - {inr(cap)} / {inr(rent)}) = {inr(cut)}"
        add_deduction(
            f"Room rent proportionate deduction (opted {inr(rent)}/day vs {inr(cap)}/day cap)",
            cut,
            "proportionate",
            formula=formula,
        )
        add_check(
            "room",
            "Room Rent & Proportionate Clause",
            "warn",
            f"Room {inr(rent)}/day exceeds policy cap {inr(cap)}/day; {round(prop_ratio * 100)}% proportionate deduction ({inr(cut)}) applied on room/nursing charges.",
            clause="Clause 3.2 · Room Eligibility",
        )
    else:
        add_check(
            "room",
            "Room Rent & Proportionate Clause",
            "pass",
            f"Room {inr(rent)}/day is within policy limit of {inr(cap)}/day.",
            clause="Clause 3.2",
        )

    # 3. Forensic Billing Intelligence
    consumables_amt = sum(
        int(i["amount"]) for i in items
        if i["category"] == "consumables" or (rates.get(i["name"].lower(), {}).get("irdai_non_payable"))
    )
    if consumables_amt > 0:
        add_deduction(
            "Non-payable consumables & administrative items (IRDAI Annexure-I)",
            consumables_amt,
            "non_payable",
            formula="100% disallowed per IRDAI Master Circular",
        )

    over_items = []
    seen_items = set()
    dup_amt = 0
    for item in items:
        key = item["name"].strip().lower()
        amt = int(item["amount"])
        qty = max(1, int(item.get("qty", 1)))
        rate_info = rates.get(key)
        if rate_info and rate_info["benchmark"] > 0 and not rate_info["irdai_non_payable"]:
            bench_total = rate_info["benchmark"] * qty
            ceiling = round(1.25 * bench_total)
            if amt > ceiling:
                excess = amt - ceiling
                pct = round((amt / bench_total) * 100)
                over_items.append((item["name"], excess, pct, bench_total, ceiling))
                add_deduction(
                    f"{item['name']} billed at {pct}% of benchmark ({inr(amt)} vs {inr(ceiling)} max allowable)",
                    excess,
                    "benchmark",
                    formula=f"{inr(amt)} - 125% × {inr(bench_total)} = {inr(excess)}",
                )
        if key in seen_items:
            dup_amt += amt
        seen_items.add(key)

    if dup_amt > 0:
        add_deduction("Duplicate line items detected on itemized bill", dup_amt, "duplicate")

    bill_issues = bool(over_items or dup_amt or consumables_amt)
    bill_parts = []
    if over_items:
        bill_parts.append(f"{len(over_items)} over-benchmark item(s)")
    if consumables_amt:
        bill_parts.append(f"{inr(consumables_amt)} IRDAI non-payables")
    if dup_amt:
        bill_parts.append(f"{inr(dup_amt)} duplicate lines")

    add_check(
        "bill",
        "Forensic Billing & Rate Card Audit",
        "warn" if bill_issues else "pass",
        ", ".join(bill_parts) if bill_issues else "All line items conform to insurer rate card and IRDAI payable norms.",
        clause="IRDAI Billing & NPPA Benchmark",
    )

    # Co-pay & Sum Insured Cap
    item_deductions_sum = sum(d["amount"] for d in deductions)
    admissible_before_copay = max(0, total - item_deductions_sum)
    copay_pct = int(pol.get("copay_pct", 0))
    if not blocked and copay_pct > 0 and admissible_before_copay > 0:
        copay_amt = round(admissible_before_copay * (copay_pct / 100.0))
        add_deduction(
            f"Mandatory policy co-pay ({copay_pct}% per {pol['plan']} terms)",
            copay_amt,
            "copay",
            formula=f"{copay_pct}% × {inr(admissible_before_copay)} = {inr(copay_amt)}",
        )
        add_check(
            "copay",
            "Co-Pay & Sum Insured Balance",
            "warn",
            f"{copay_pct}% co-pay ({inr(copay_amt)}) applied; remaining sum insured is {inr(remaining_si)}.",
            clause="Policy Schedule · Co-Pay",
        )
    else:
        add_check(
            "copay",
            "Co-Pay & Sum Insured Balance",
            "pass" if total <= remaining_si else "warn",
            f"0% co-pay; remaining sum insured {inr(remaining_si)} of {inr(pol['sum_insured'])}.",
            clause="Policy Schedule",
        )

    # 4. Explainable Fraud & Abuse Signals
    def add_signal(code: str, weight: int, severity: str, why: str, evidence: str):
        signals.append({
            "code": code,
            "weight": weight,
            "severity": severity,
            "why": why,
            "evidence": evidence,
        })

    if since < 90 and not blocked:
        add_signal("EARLY_CLAIM", 20, "medium", f"Hospitalization within {since} days of policy inception", f"Policy start: {pol['start_date']}")
    if prior >= 2:
        add_signal("REPEAT_CLAIMANT", 20, "medium", f"{prior} prior claims on this policy in trailing 12 months", "Elevated claim frequency pattern")
    if dx and los > 2 * dx["median_los"]:
        add_signal("LOS_ANOMALY", 15, "medium", f"Length of stay ({los} days) is >2× clinical median ({dx['median_los']} days for {dx['icd10_code']})", dx.get("clinical_notes", ""))
    over_total = sum(o[1] for o in over_items)
    if total > 0 and (over_total / total) > 0.10:
        add_signal("BILL_INFLATION", 20, "high", f"{round(over_total / total * 100)}% of total billed value exceeds insurer benchmark ceiling", f"Excess billed: {inr(over_total)}")
    if total >= 50000 and total % 10000 == 0:
        add_signal("ROUND_TOTAL", 10, "low", f"Total bill ({inr(total)}) is an exact round multiple of ₹10,000", "Common indicator of unitemized/estimated billing")
    if remaining_si > 0 and total > 0.80 * remaining_si:
        add_signal("NEAR_LIMIT", 15, "medium", f"Claim consumes {round(total / remaining_si * 100)}% of remaining sum insured", f"Remaining SI: {inr(remaining_si)}")
    if hosp and hosp.get("network_tier") == "Watchlist":
        add_signal("WATCHLIST_HOSPITAL", 20, "high", f"{hosp['name']} is on Insurer Risk Watchlist ({hosp['historical_flag_rate']}% flag rate)", hosp.get("flag_reason", ""))
    if missing:
        add_signal("DOC_GAPS", 10, "low", f"Missing critical verification document(s): {', '.join(missing)}", "Increases unverified payout risk")

    fraud_score = min(100, sum(s["weight"] for s in signals))
    fraud_band = "low" if fraud_score < 30 else "medium" if fraud_score < 60 else "high"

    # 5. Payable Calculation & Human-in-the-Loop Recommendation
    total_deducted = sum(d["amount"] for d in deductions)
    if blocked:
        eligible = 0
        total_deducted = total
    else:
        eligible = min(max(0, total - total_deducted), remaining_si)
        total_deducted = total - eligible

    if blocked:
        rec_action = "reject"
        rec_reason = f"Policy rule failure — {block_reason} Reviewer must verify before issuing rejection letter."
        confidence = 97
    elif fraud_score >= 60:
        rec_action = "escalate_siu"
        rec_reason = f"High fraud risk ({fraud_score}/100 across {len(signals)} signals). Hold cashless disbursement and route to SIU."
        confidence = 91
    elif missing:
        rec_action = "raise_query"
        rec_reason = f"Query hospital for missing {', '.join(m.replace('_', ' ') for m in missing)} before final approval."
        confidence = 94
    elif total_deducted > 0 or fraud_score >= 30:
        rec_action = "partial_approve"
        rec_reason = f"Approve {inr(eligible)} after {len(deductions)} explainable deduction(s) totaling {inr(total_deducted)}."
        confidence = 95
    else:
        rec_action = "fast_track"
        rec_reason = f"Straight-through processing (STP) eligible: clean policy, docs & benchmark match. One-click approval for {inr(eligible)}."
        confidence = 98

    # Counterfactual What-If Insight
    what_if = None
    if not blocked and (missing or rent > cap):
        if missing and rent > cap:
            what_if = f"If hospital submits {', '.join(m.replace('_', ' ') for m in missing)} and room category is within {inr(cap)}/day, claim moves toward Partial/Fast-Track approval."
        elif missing:
            what_if = f"Once hospital uploads {', '.join(m.replace('_', ' ') for m in missing)}, this claim can immediately settle at {inr(eligible)}."
        elif rent > cap:
            what_if = f"If room rent had stayed within {inr(cap)}/day, proportionate deduction would drop to ₹0."

    return {
        "icd10": dx["icd10_code"] if dx else c.get("icd10_code") or "Unmapped",
        "clinical_norm": dx["clinical_name"] if dx else c["diagnosis"],
        "los_days": los,
        "median_los": dx["median_los"] if dx else None,
        "policy_age_days": since,
        "remaining_si": remaining_si,
        "checks": checks,
        "deductions": deductions,
        "fraud": {
            "score": fraud_score,
            "band": fraud_band,
            "signals": signals,
        },
        "payable": {
            "claimed": total,
            "deducted": total_deducted,
            "eligible": eligible,
        },
        "recommendation": {
            "action": rec_action,
            "reason": rec_reason,
            "confidence": confidence,
            "tat_saved_mins": 165 if rec_action == "fast_track" else 110,
        },
        "missing_docs": missing,
        "what_if": what_if,
        "hospital_profile": {
            "tier": hosp["network_tier"],
            "rohini_id": hosp["rohini_id"],
            "avg_tat_hours": float(hosp["avg_tat_hours"]),
            "flag_rate": float(hosp["historical_flag_rate"]),
        } if hosp else None,
    }


def copilot_answer(claim: dict, pol: dict, question: str, role: str = "reviewer") -> dict:
    """
    Generate an explainable, grounded AI Copilot response from live adjudication telemetry.
    Enforces strict privacy isolation when role == 'patient'.
    """
    q = question.lower().strip()
    a = claim["analysis"]
    p = a["payable"]
    f = a["fraud"]

    if role == "patient":
        if any(w in q for w in ("fraud", "siu", "investigat", "risk", "score", "watchlist")):
            return {
                "reply": f"Your claim {claim['claim_no']} is currently '{claim['status']}'. Internal underwriting diagnostics are restricted for privacy, and our team will notify you immediately if any document is needed.",
                "suggested_action": None,
            }
        if a["missing_docs"]:
            docs = ", ".join(d.replace("_", " ") for d in a["missing_docs"])
            return {
                "reply": f"Your cashless claim ({claim['claim_no']}) at {claim['hospital']} is waiting for the hospital to upload: {docs}. You do not need to pay out of pocket for covered items while the hospital responds.",
                "suggested_action": None,
            }
        return {
            "reply": f"Claim {claim['claim_no']} ({claim['diagnosis']}) is currently '{claim['status']}'. Claimed amount: {inr(p['claimed'])}; current admissible cashless amount: {inr(p['eligible'])}.",
            "suggested_action": None,
        }

    # Reviewer or Hospital Copilot
    if "query" in q or "draft" in q and ("hospital" in q or "letter" in q or "missing" in q):
        missing_txt = ", ".join(d.replace("_", " ").title() for d in a["missing_docs"]) or "clarification on clinical stay"
        draft = (
            f"Dear Billing & TPA Desk at {claim['hospital']},\n\n"
            f"Regarding Cashless Claim {claim['claim_no']} for {claim['patient_name']} ({pol['insurer']} · {pol['policy_no']}):\n"
            f"To complete final discharge adjudication for {claim['diagnosis']}, please upload: {missing_txt}.\n"
            f"Current preliminary payable assessment is {inr(p['eligible'])} (claimed {inr(p['claimed'])}). "
            f"Please respond within 4 hours to avoid discharge delay."
        )
        return {"reply": draft, "suggested_action": "query"}

    if "siu" in q or "fraud" in q or "investigat" in q or "signal" in q:
        if not f["signals"]:
            return {"reply": f"No fraud or abuse signals fired for {claim['claim_no']} (Risk Score: {f['score']}/100 — Low).", "suggested_action": None}
        lines = [f"SIU Intelligence Brief for {claim['claim_no']} (Risk {f['score']}/100 · {f['band'].upper()}):"]
        for s in f["signals"]:
            lines.append(f"• [{s['code']} +{s['weight']}] {s['why']} ({s['evidence']})")
        return {"reply": "\n".join(lines), "suggested_action": "escalate" if f["score"] >= 60 else None}

    if "patient" in q or "whatsapp" in q or "sms" in q or "update" in q:
        msg = (
            f"Hi {claim['patient_name']}, update on your {pol['insurer']} cashless claim {claim['claim_no']} at {claim['hospital']}: "
            f"Status is '{claim['status']}'. "
        )
        if a["missing_docs"]:
            msg += f"We have requested {', '.join(d.replace('_', ' ') for d in a['missing_docs'])} from the hospital."
        elif p["eligible"] > 0:
            msg += f"Admissible cashless payout assessed at {inr(p['eligible'])}."
        else:
            msg += "Please check your portal for policy clause details."
        return {"reply": msg, "suggested_action": None}

    if "deduct" in q or "why" in q or "math" in q or "room" in q or "copay" in q or "payable" in q:
        if not a["deductions"]:
            return {"reply": f"Zero deductions applied on {claim['claim_no']}. Full claimed amount of {inr(p['claimed'])} is admissible.", "suggested_action": "approve"}
        lines = [f"Payable Breakdown for {claim['claim_no']} (Claimed {inr(p['claimed'])} → Eligible {inr(p['eligible'])}):"]
        for d in a["deductions"]:
            lines.append(f"• −{inr(d['amount'])}: {d['reason']}" + (f" [{d['formula']}]" if d.get("formula") else ""))
        if a.get("what_if"):
            lines.append(f"\nCounterfactual Insight: {a['what_if']}")
        return {"reply": "\n".join(lines), "suggested_action": None}

    # Default executive summary
    return {
        "reply": (
            f"Copilot Summary for {claim['claim_no']} ({pol['insurer']} · {pol['plan']}):\n"
            f"• Recommendation: {a['recommendation']['action'].upper()} ({a['recommendation']['confidence']}% confidence)\n"
            f"• Reason: {a['recommendation']['reason']}\n"
            f"• Financials: Claimed {inr(p['claimed'])} | Deducted {inr(p['deducted'])} | Payable {inr(p['eligible'])}\n"
            f"• Risk Score: {f['score']}/100 ({f['band']})"
        ),
        "suggested_action": None,
    }
