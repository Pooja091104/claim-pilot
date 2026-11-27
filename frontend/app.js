const $ = s => document.querySelector(s);
const inr = n => "₹" + Math.round(Number(n || 0)).toLocaleString("en-IN");
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

const api = async (path, body) => {
  const res = await fetch("/api" + path, body && {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    let msg = "Request failed";
    try { msg = (await res.json()).detail || msg; } catch {}
    throw new Error(msg);
  }
  return res.json();
};

const ACTIONS = {
  fast_track: "Fast-Track Cashless Approval (STP)",
  partial_approve: "Approve with Explainable Deductions",
  raise_query: "Raise Query to Hospital Desk",
  escalate_siu: "Escalate to Special Investigation Unit (SIU)",
  reject: "Reject with Cited Policy Clause",
};

const DOCS = [
  "discharge_summary", "final_bill", "id_proof", "ot_notes",
  "lab_report", "xray_report", "implant_invoice", "cath_report", "usg_report"
];

let state = {
  view: "reviewer",
  claims: [],
  cur: null,
  search: "",
  insurer: "All",
  risk: "All",
  simDocs: null,
  simRent: null,
  simResult: null,
  copilotReply: null,
};

$("#f-docs").innerHTML = DOCS.map(d =>
  `<label><input type="checkbox" value="${d}" ${["discharge_summary", "final_bill", "id_proof", "ot_notes"].includes(d) ? "checked" : ""}>${d.replace(/_/g, " ")}</label>`
).join("");

$("#tabs").onclick = e => {
  const b = e.target.closest("button");
  if (!b) return;
  state.view = b.dataset.v;
  state.copilotReply = null;
  state.simResult = null;
  document.querySelectorAll("#tabs button").forEach(x => x.setAttribute("aria-selected", x === b));
  render();
};

function filteredClaims() {
  const q = state.search.trim().toLowerCase();
  return state.claims.filter(c => {
    if (state.insurer !== "All" && c.insurer !== state.insurer) return false;
    if (state.risk !== "All" && c.risk_band !== state.risk.toLowerCase()) return false;
    if (q && !(`${c.claim_no} ${c.patient_name} ${c.hospital} ${c.diagnosis} ${c.insurer}`.toLowerCase().includes(q))) return false;
    return true;
  });
}

function statusChipClass(status) {
  const s = (status || "").toLowerCase();
  if (s.includes("approved")) return "pass";
  if (s.includes("query")) return "warn";
  if (s.includes("reject") || s.includes("siu")) return "fail";
  return "";
}

function renderQueue() {
  const rows = filteredClaims();
  const insurers = ["All", ...new Set(state.claims.map(c => c.insurer))];
  return `
  <section class="panel">
    <div class="qhead">
      <h2>${state.view === "hospital" ? "Hospital Submissions" : "Adjudication Queue"} (${rows.length})</h2>
      ${state.view === "hospital" ? '<button class="btn p sm" id="new">+ New Claim</button>' : ""}
    </div>
    <div class="qfilters">
      <input id="q-search" value="${esc(state.search)}" placeholder="Search claim #, patient, hospital, diagnosis...">
      <select id="q-insurer">
        ${insurers.map(i => `<option ${state.insurer === i ? "selected" : ""}>${esc(i)}</option>`).join("")}
      </select>
      <select id="q-risk">
        ${["All", "High", "Medium", "Low"].map(r => `<option ${state.risk === r ? "selected" : ""}>${r === "All" ? "All Risk" : r + " Risk"}</option>`).join("")}
      </select>
    </div>
    <div class="qlist">
      ${rows.map(c => `
        <button class="row" data-no="${c.claim_no}" aria-current="${c.claim_no === state.cur}">
          <div class="row-top">
            <b>${esc(c.patient_name)}</b>
            <span class="mono" style="font-size:12px;color:var(--mute)">${esc(c.claim_no)}</span>
          </div>
          <div class="row-meta">${esc(c.diagnosis)} · ${esc(c.hospital)}</div>
          <div class="row-meta">${esc(c.insurer)} · <span class="mono">${esc(c.claim_type)}</span> · SLA ${c.sla_mins}m</div>
          <div class="row-bot">
            <span class="chip ${statusChipClass(c.status)}">${esc(c.status)}</span>
            <span class="risk ${c.risk_band}"><i></i>Risk ${c.risk}</span>
            <b class="mono">${inr(c.claimed_amount)}</b>
          </div>
        </button>
      `).join("") || '<div class="empty">No matching claims in queue.</div>'}
    </div>
  </section>`;
}

async function renderDetail() {
  if (!state.cur) return '<section class="panel empty">Select a claim to inspect AI adjudication, policy clauses, and fraud telemetry.</section>';
  const c = await api("/claims/" + state.cur);
  const a = c.analysis;
  const p = a.payable;
  const f = a.fraud;
  const rv = state.view === "reviewer";
  const pct = x => Math.max(0, Math.min(100, (x / Math.max(p.claimed, 1)) * 100)).toFixed(1) + "%";

  if (!state.simDocs || state.simFor !== c.claim_no) {
    state.simFor = c.claim_no;
    state.simDocs = [...c.documents];
    state.simRent = c.room_rent_per_day;
    state.simResult = null;
  }

  const tierClass = a.hospital_profile?.tier === "Watchlist" ? "fail" : a.hospital_profile?.tier === "Preferred" ? "pass" : "info";

  return `
  <section class="panel detail">
    <div class="d-head">
      <div>
        <h1>${esc(c.patient_name)} · <span class="mono">${esc(c.claim_no)}</span></h1>
        <div class="d-sub">
          <span>${esc(c.diagnosis)} (<span class="mono">${esc(a.icd10)}</span>)</span>
          ${c.procedure ? `<span>· ${esc(c.procedure)}</span>` : ""}
          <span>· ${esc(c.hospital)}</span>
          ${a.hospital_profile ? `<span class="chip ${tierClass}">${esc(a.hospital_profile.tier)} Network</span>` : ""}
          <span class="chip ${statusChipClass(c.status)}">${esc(c.status)}</span>
        </div>
      </div>
      <div style="text-align:right">
        <div style="font-size:12px;color:var(--mute)">Insurer &amp; TPA</div>
        <b>${esc(c.insurer)} · ${esc(c.plan)}</b>
        <div style="font-size:12px;color:var(--mute)">${esc(c.tpa_name)}</div>
      </div>
    </div>

    <div class="meta-strip">
      <div><span>Policy &amp; Age</span><b><span class="mono">${esc(c.policy_no)}</span> · ${a.policy_age_days}d active</b></div>
      <div><span>Stay (LOS vs Norm)</span><b>${a.los_days}d ${a.median_los ? `(median ${a.median_los}d)` : ""}</b></div>
      <div><span>Room / Cap</span><b>${inr(c.room_rent_per_day)} / ${inr(c.room_rent_cap)}</b></div>
      <div><span>Remaining Sum Insured</span><b>${inr(a.remaining_si)} (${c.copay_pct}% co-pay)</b></div>
    </div>

    <div class="rec ${a.recommendation.action}">
      <div class="rec-top">
        <b>${ACTIONS[a.recommendation.action]}</b>
        <span class="chip">AI Confidence ${a.recommendation.confidence}% · Saves ~${a.recommendation.tat_saved_mins}m TAT</span>
      </div>
      <div style="margin-top:4px">${esc(a.recommendation.reason)}</div>
      ${a.what_if ? `<div class="whatif-box"><b>Counterfactual What-If:</b> ${esc(a.what_if)}</div>` : ""}
    </div>

    ${!rv && a.missing_docs.length ? `
      <div class="hreply">
        <b>Action Required by Hospital Desk</b>
        <div style="font-size:13px;margin-top:3px">Missing required documents: <b>${esc(a.missing_docs.map(d => d.replace(/_/g, " ")).join(", "))}</b>. Upload below to trigger instant AI re-adjudication.</div>
        <div class="docs-chk" id="h-docs" style="margin-top:8px">
          ${a.missing_docs.map(d => `<label><input type="checkbox" value="${d}" checked>Attach ${d.replace(/_/g, " ")}</label>`).join("")}
        </div>
        <textarea id="h-msg" rows="2" placeholder="Hospital clarification note...">Uploaded requested verification documents for immediate cashless clearance.</textarea>
        <div style="margin-top:8px"><button class="btn p sm" id="h-reply-btn">Submit Documents &amp; Re-Analyze</button></div>
      </div>
    ` : ""}

    <div class="money">
      <div style="display:flex;justify-content:space-between;align-items:center">
        <b style="font-size:13.5px">Cashless Payable Breakdown</b>
        <span style="font-size:12px;color:var(--mute)">IRDAI &amp; Policy Rules Applied</span>
      </div>
      <div class="bar"><i class="ok" style="width:${pct(p.eligible)}"></i><i class="cut" style="width:${pct(p.deducted)}"></i></div>
      <div class="legend">
        <div><span>Total Billed</span><b class="mono">${inr(p.claimed)}</b></div>
        <div><span>Total Disallowed</span><b class="mono" style="color:var(--warn)">${inr(p.deducted)}</b></div>
        <div><span>Admissible Cashless</span><b class="mono" style="color:var(--pass)">${inr(p.eligible)}</b></div>
      </div>
    </div>

    <div class="split-2">
      <div>
        <h3 class="sec" style="margin-top:0">Explainable Decision Trace</h3>
        <ul class="trace">
          ${a.checks.map(k => `
            <li class="${k.verdict}">
              <div class="trace-head">
                <b>${esc(k.title)}</b>
                ${k.clause ? `<span class="trace-clause">${esc(k.clause)}</span>` : ""}
              </div>
              <span class="det">${esc(k.detail)}</span>
            </li>
          `).join("")}
        </ul>

        ${a.deductions.length ? `
          <h3 class="sec">Itemized Deduction Ledger</h3>
          <table class="ded">
            ${a.deductions.map(d => `
              <tr>
                <td>${esc(d.reason)}${d.formula ? `<small class="mono">${esc(d.formula)}</small>` : ""}</td>
                <td class="mono">−${inr(d.amount)}</td>
              </tr>
            `).join("")}
          </table>
        ` : ""}

        <h3 class="sec">Immutable Audit &amp; Communication Trail</h3>
        <ul class="tl">
          ${c.events.filter(e => rv || e.actor !== "ai").map(e => `
            <li>
              <b>${esc(e.event)}</b>
              ${e.note ? `<div>${esc(e.note)}</div>` : ""}
              <small>${esc(e.actor.toUpperCase())} · ${new Date(e.ts).toLocaleString("en-IN")}</small>
            </li>
          `).join("")}
        </ul>
      </div>

      <div>
        ${rv ? `
          <div class="fraud-box">
            <div style="display:flex;justify-content:space-between;align-items:center">
              <b>Fraud &amp; Abuse Risk Score</b>
              <span class="chip ${f.band === "high" ? "fail" : f.band === "medium" ? "warn" : "pass"}">${f.score}/100 · ${f.band.toUpperCase()}</span>
            </div>
            <div class="meter ${f.band}"><i style="width:${f.score}%"></i></div>
            ${f.signals.map(s => `
              <div class="sig">
                <div class="sig-top"><span>${esc(s.code)}</span><span style="color:var(--warn)">+${s.weight}</span></div>
                <div>${esc(s.why)}</div>
                ${s.evidence ? `<div class="sig-ev">${esc(s.evidence)}</div>` : ""}
              </div>
            `).join("") || '<div class="sig">No anomaly or fraud signals triggered.</div>'}
          </div>

          <div class="sim-box">
            <b style="font-size:13.5px">What-If Adjudication Simulator</b>
            <div style="font-size:12px;color:var(--mute)">Preview payable amount if missing docs arrive or room category changes:</div>
            <div class="sim-docs">
              ${DOCS.filter(d => c.documents.includes(d) || a.missing_docs.includes(d)).map(d =>
                `<label><input type="checkbox" class="sim-doc" value="${d}" ${state.simDocs.includes(d) ? "checked" : ""}>${d.replace(/_/g, " ")}</label>`
              ).join("")}
            </div>
            <div style="display:flex;gap:8px;align-items:center;font-size:12.5px">
              <span>Room ₹/day:</span>
              <input id="sim-rent" type="number" value="${state.simRent}" style="width:100px;padding:4px 8px;border:1px solid var(--line);border-radius:6px;background:var(--card)">
              <button class="btn sm" id="run-sim">Simulate</button>
            </div>
            ${state.simResult ? `
              <div class="sim-res">
                Simulated Payable: <b class="mono">${inr(state.simResult.payable.eligible)}</b> ·
                Action: <b>${ACTIONS[state.simResult.recommendation.action]}</b>
              </div>
            ` : ""}
          </div>
        ` : ""}

        <div class="copilot">
          <div class="copilot-h"><span>ClaimPilot AI Copilot</span><span style="font-size:11.5px;color:var(--mute)">Grounded in Policy &amp; Ledger</span></div>
          <div class="copilot-b">
            <div class="chips-row">
              <button class="qchip" data-q="Explain deductions and math">Explain deductions</button>
              <button class="qchip" data-q="Draft hospital query letter">Draft query</button>
              ${rv ? '<button class="qchip" data-q="Generate SIU fraud brief">SIU brief</button>' : ""}
              <button class="qchip" data-q="Draft patient WhatsApp update">Patient update</button>
            </div>
            <form class="copilot-form" id="cop-form">
              <input id="cop-in" placeholder="Ask about clauses, billing, or draft messages...">
              <button class="btn p sm">Ask</button>
            </form>
            ${state.copilotReply ? `<div class="copilot-out">${esc(state.copilotReply)}</div>` : ""}
          </div>
        </div>
      </div>
    </div>

    ${rv ? `
      <div class="actions">
        <input id="note" placeholder="Reviewer remark (shared with hospital/patient except on SIU escalation)...">
        <button class="btn p" data-d="approve">Approve ${inr(p.eligible)}</button>
        <button class="btn" data-d="query">Raise Query</button>
        <button class="btn" data-d="escalate">Escalate SIU</button>
        <button class="btn d" data-d="reject">Reject Claim</button>
      </div>
    ` : ""}
  </section>`;
}

function renderPatient() {
  return `
  <section class="panel pt">
    <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
      <div>
        <h2 style="margin:0">Live Cashless Claim Tracker</h2>
        <p style="margin:3px 0 14px;color:var(--mute);font-size:13.5px">Privacy-safe real-time status for patients &amp; families. Try <span class="mono">CP-1001</span>, <span class="mono">CP-1002</span>, or <span class="mono">CP-1003</span>.</p>
      </div>
    </div>
    <form id="trk">
      <input id="tno" value="${esc(state.cur || "CP-1002")}" placeholder="Enter Claim ID (e.g. CP-1002)">
      <button class="btn p">Track Status</button>
    </form>
    <div id="tres"></div>
  </section>`;
}

async function trackPatient(e) {
  if (e) e.preventDefault();
  const no = ($("#tno")?.value || "CP-1002").trim();
  try {
    const t = await api("/track/" + encodeURIComponent(no));
    const st = t.status.toLowerCase();
    const s1 = true;
    const s2 = !(t.missing_docs && t.missing_docs.length);
    const s3 = st.includes("approved") || st.includes("reject") || st.includes("query");
    const s4 = st.includes("approved") || st.includes("reject");

    $("#tres").innerHTML = `
      <div style="padding:14px;border:1px solid var(--line);border-radius:10px;background:var(--soft)">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
          <div>
            <b>${esc(t.patient_name)} · <span class="mono">${esc(t.claim_no)}</span></b>
            <div style="font-size:13px;color:var(--mute)">${esc(t.hospital)} · ${esc(t.insurer)} (${esc(t.plan)})</div>
          </div>
          <span class="chip ${statusChipClass(t.status)}">${esc(t.status)}</span>
        </div>
        <div class="stepper">
          <div class="step-node ${s1 ? "done" : ""}">1. Hospital Submitted</div>
          <div class="step-node ${s2 ? "done" : "active"}">2. Docs Verified</div>
          <div class="step-node ${s3 ? "done" : "active"}">3. Insurer Review</div>
          <div class="step-node ${s4 ? "done" : ""}">4. Final Decision</div>
        </div>
        <div style="display:flex;gap:24px;font-size:13.5px">
          <span>Billed: <b class="mono">${inr(t.claimed_amount)}</b></span>
          ${st.includes("approved") ? `<span>Cashless Approved: <b class="mono" style="color:var(--pass)">${inr(t.approved_amount)}</b></span>` : ""}
        </div>
        ${t.missing_docs && t.missing_docs.length ? `
          <div style="margin-top:10px;padding:10px;border-radius:8px;background:var(--warn-bg);font-size:13px">
            <b>Hospital Action Pending:</b> Waiting for ${esc(t.missing_docs.map(d => d.replace(/_/g, " ")).join(", "))}. You do not need to submit anything manually.
          </div>
        ` : ""}
      </div>
      <h3 class="sec">Your Claim Updates</h3>
      <ul class="tl">
        ${t.events.map(v => `<li><b>${esc(v.event)}</b><div>${esc(v.note)}</div><small>${new Date(v.ts).toLocaleString("en-IN")}</small></li>`).join("")}
      </ul>`;
  } catch (err) {
    $("#tres").innerHTML = `<div class="empty">${esc(err.message)}</div>`;
  }
}

async function renderAnalytics() {
  const [an, hosps] = await Promise.all([api("/analytics"), api("/hospitals")]);
  return `
  <div>
    <div class="kpi-grid">
      <div class="panel kpi"><span>Active Cashless Volume</span><b class="mono">${inr(an.total_claimed)}</b><small>${an.active_claims} active claims across 5 insurers</small></div>
      <div class="panel kpi"><span>Leakage &amp; Overbilling Saved</span><b class="mono" style="color:var(--pass)">${inr(an.leakage_prevented)}</b><small>IRDAI non-payables + rate variance</small></div>
      <div class="panel kpi"><span>SIU Fraud Flagged</span><b class="mono" style="color:var(--fail)">${inr(an.fraud_flagged_amount)}</b><small>Explainable reason-coded alerts</small></div>
      <div class="panel kpi"><span>AI Triage Speed</span><b class="mono">${an.avg_ai_tat_mins} min</b><small>${an.auto_triage_pct}% STP/Partial · vs ${an.industry_tat_mins}m manual</small></div>
    </div>

    <div class="split-2">
      <div class="panel" style="padding:18px">
        <h3 class="sec" style="margin-top:0">Insurer &amp; TPA Performance</h3>
        <table class="tbl">
          <thead><tr><th>Insurer</th><th>Claims</th><th>Claimed</th><th>Leakage Saved</th></tr></thead>
          <tbody>
            ${an.by_insurer.map(r => `
              <tr>
                <td><b>${esc(r.insurer)}</b></td>
                <td>${r.claims}</td>
                <td class="mono">${inr(r.claimed)}</td>
                <td class="mono" style="color:var(--pass)">${inr(r.leakage_saved)}</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
      <div class="panel" style="padding:18px">
        <h3 class="sec" style="margin-top:0">Hospital Network Risk Registry (ROHINI)</h3>
        <table class="tbl">
          <thead><tr><th>Hospital</th><th>Tier</th><th>Avg TAT</th><th>Flag Rate</th></tr></thead>
          <tbody>
            ${hosps.map(h => `
              <tr>
                <td><b>${esc(h.name)}</b><div style="font-size:11.5px;color:var(--mute)">${esc(h.city)} · ${esc(h.rohini_id)}</div></td>
                <td><span class="chip ${h.network_tier === "Watchlist" ? "fail" : h.network_tier === "Preferred" ? "pass" : "info"}">${esc(h.network_tier)}</span></td>
                <td>${h.avg_tat_hours}h</td>
                <td class="mono">${h.historical_flag_rate}%</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    </div>
  </div>`;
}

async function render() {
  const app = $("#app");
  if (state.view === "patient") {
    app.className = "shell full";
    app.innerHTML = renderPatient();
    $("#trk").onsubmit = trackPatient;
    trackPatient();
    return;
  }
  if (state.view === "analytics") {
    app.className = "shell full";
    app.innerHTML = await renderAnalytics();
    return;
  }
  app.className = "shell";
  app.innerHTML = renderQueue() + await renderDetail();

  const nw = $("#new");
  if (nw) nw.onclick = () => $("#dlg").showModal();
  if ($("#q-search")) $("#q-search").oninput = e => { state.search = e.target.value; render(); };
  if ($("#q-insurer")) $("#q-insurer").onchange = e => { state.insurer = e.target.value; render(); };
  if ($("#q-risk")) $("#q-risk").onchange = e => { state.risk = e.target.value.replace(" Risk", ""); render(); };
  if ($("#cop-form")) $("#cop-form").onsubmit = async e => {
    e.preventDefault();
    const q = $("#cop-in").value.trim();
    if (!q) return;
    const res = await api(`/claims/${state.cur}/copilot`, { question: q, role: state.view });
    state.copilotReply = res.reply;
    render();
  };
  if ($("#run-sim")) $("#run-sim").onclick = async () => {
    state.simDocs = [...document.querySelectorAll(".sim-doc:checked")].map(x => x.value);
    state.simRent = +$("#sim-rent").value;
    state.simResult = await api(`/claims/${state.cur}/simulate`, { documents: state.simDocs, room_rent_per_day: state.simRent });
    render();
  };
  if ($("#h-reply-btn")) $("#h-reply-btn").onclick = async () => {
    const added = [...document.querySelectorAll("#h-docs input:checked")].map(x => x.value);
    const msg = $("#h-msg").value.trim() || "Documents uploaded";
    await api(`/claims/${state.cur}/hospital-reply`, { message: msg, added_documents: added });
    await load();
  };
}

$("#app").onclick = async e => {
  const row = e.target.closest(".row");
  if (row) {
    state.cur = row.dataset.no;
    state.copilotReply = null;
    state.simResult = null;
    return render();
  }
  const qchip = e.target.closest(".qchip");
  if (qchip) {
    const res = await api(`/claims/${state.cur}/copilot`, { question: qchip.dataset.q, role: state.view });
    state.copilotReply = res.reply;
    return render();
  }
  const act = e.target.closest("[data-d]");
  if (act) {
    await api(`/claims/${state.cur}/decision`, { action: act.dataset.d, note: $("#note")?.value || "" });
    await load();
  }
};

// Modal handlers & clinical presets
const PRESETS = {
  clean: {
    policy: "P1001", type: "Final Discharge", hospital: "Apollo Hospitals, Greams Road",
    dx: "Acute appendicitis", proc: "Laparoscopic appendectomy", admit: "2026-11-24", dis: "2026-11-27", rent: 4500,
    docs: ["discharge_summary", "final_bill", "id_proof", "ot_notes"],
    items: "Room charges, room, 3, 13500\nOT charges, procedure, 1, 24000\nBlood tests, diagnostics, 1, 2200\nPharmacy, pharmacy, 1, 9800",
  },
  knee: {
    policy: "P1002", type: "Final Discharge", hospital: "Fortis Malar Hospital",
    dx: "Osteoarthritis knee", proc: "Total knee replacement", admit: "2026-11-20", dis: "2026-11-26", rent: 7000,
    docs: ["discharge_summary", "final_bill", "id_proof", "xray_report"],
    items: "Room charges, room, 6, 42000\nOT charges, procedure, 1, 35000\nKnee implant, procedure, 1, 145000\nConsumables, consumables, 1, 5500",
  },
  fraud: {
    policy: "P1004", type: "Final Discharge", hospital: "Sunrise Multispeciality Hospital",
    dx: "Dengue fever", proc: "", admit: "2026-11-16", dis: "2026-11-26", rent: 5000,
    docs: ["discharge_summary", "final_bill", "id_proof"],
    items: "Room charges, room, 10, 50000\nDengue panel, diagnostics, 1, 11000\nPharmacy, pharmacy, 1, 39000",
  },
};

$("#dlg").onclick = e => {
  const p = e.target.closest("[data-preset]");
  if (!p) return;
  const d = PRESETS[p.dataset.preset];
  $("#f-policy").value = d.policy;
  $("#f-type").value = d.type;
  $("#f-hospital").value = d.hospital;
  $("#f-diagnosis").value = d.dx;
  $("#f-procedure").value = d.proc;
  $("#f-admit").value = d.admit;
  $("#f-discharge").value = d.dis;
  $("#f-rent").value = d.rent;
  $("#f-items").value = d.items;
  document.querySelectorAll("#f-docs input").forEach(cb => { cb.checked = d.docs.includes(cb.value); });
};

$("#cancel").onclick = () => $("#dlg").close();
$("#extract").onclick = async () => {
  const x = await api("/extract", { text: $("#f-text").value });
  const map = { policy_no: "policy", hospital: "hospital", diagnosis: "diagnosis", procedure: "procedure", admit_date: "admit", discharge_date: "discharge", room_rent_per_day: "rent" };
  let count = 0;
  for (const k in map) {
    if (x[k] !== undefined) { $("#f-" + map[k]).value = x[k]; count++; }
  }
  if (x.documents) {
    document.querySelectorAll("#f-docs input").forEach(cb => { cb.checked = x.documents.includes(cb.value); });
  }
  if (x.line_items) {
    $("#f-items").value = x.line_items.map(i => `${i.name}, ${i.category}, ${i.qty}, ${i.amount}`).join("\n");
  }
  $("#extract-msg").textContent = count ? `Extracted ${count} fields from summary` : "No structured fields detected";
};

$("#send").onclick = async () => {
  try {
    const items = $("#f-items").value.trim().split("\n").filter(Boolean).map(l => {
      const [name, category, qty, amount] = l.split(",").map(s => s.trim());
      return { name, category: category || "other", qty: +(qty || 1), amount: +amount };
    });
    const res = await api("/claims", {
      policy_no: $("#f-policy").value,
      claim_type: $("#f-type").value,
      hospital: $("#f-hospital").value,
      diagnosis: $("#f-diagnosis").value,
      procedure: $("#f-procedure").value,
      admit_date: $("#f-admit").value,
      discharge_date: $("#f-discharge").value,
      room_rent_per_day: +$("#f-rent").value,
      documents: [...document.querySelectorAll("#f-docs input:checked")].map(i => i.value),
      line_items: items,
      discharge_text: $("#f-text").value,
    });
    state.cur = res.claim_no;
    $("#dlg").close();
    await load();
  } catch (err) {
    alert("Could not submit claim: " + err.message);
  }
};

async function load() {
  const [claims, health] = await Promise.all([api("/claims"), api("/health")]);
  state.claims = claims;
  if ($("#db-pill")) {
    const dbName = health.database === "postgresql" ? "PostgreSQL Live" : "SQLite Live";
    $("#db-pill").innerHTML = `<i></i>${dbName}`;
  }
  if (!state.cur && state.claims[0]) state.cur = state.claims[0].claim_no;
  render();
}

load();
