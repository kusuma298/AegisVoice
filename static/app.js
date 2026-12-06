const state = {
  page: 1,
  pageSize: 12,
  totalPages: 1,
  source: "all",
  samples: [],
};

const CATEGORY_LABELS = {
  IDENTITY_VERIFICATION_BYPASS: "Identity Verification Bypass",
  SENSITIVE_INFO_DISCLOSURE: "Sensitive Info Disclosure",
  UNAUTHORIZED_GUARANTEE: "Unauthorized Guarantee",
  ABUSIVE_LANGUAGE: "Abusive Language",
  UNSAFE_RECOMMENDATION: "Unsafe Recommendation",
};

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function formatCategory(cat) {
  if (!cat) return "None";
  return CATEGORY_LABELS[cat] || cat.replaceAll("_", " ");
}

function formatTime(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

async function apiJson(url, options = {}) {
  const resp = await fetch(url, options);
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.detail || `Request failed (${resp.status})`);
  }
  return data;
}

let toastTimer = null;

function showToast(msg, isError = false) {
  const el = document.getElementById("globalToast");
  if (!el) return;
  el.textContent = msg;
  el.classList.toggle("error", isError);
  el.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    el.classList.add("hidden");
  }, 4000);
}

function showFeedback(msg, isError = false) {
  const el = document.getElementById("analyzeFeedback");
  el.textContent = msg;
  el.classList.toggle("error", isError);
  el.classList.remove("hidden");
}

function hideFeedback() {
  document.getElementById("analyzeFeedback").classList.add("hidden");
}

async function loadHealth() {
  try {
    const h = await apiJson("/api/health");
    const parts = ["Deterministic Engine: Active"];
    if (h.llm_semantic_configured) parts.push("LLM: On");
    if (h.stt_configured) parts.push("Whisper: On");
    document.getElementById("engineStatus").textContent = parts.join(" · ");
  } catch {
    document.getElementById("engineStatus").textContent = "Backend unreachable";
  }
}

function formatSampleTranscript(sample) {
  if (Array.isArray(sample.turns)) {
    return sample.turns
      .map((t) => `${t.speaker === "agent" ? "Agent" : "Customer"}: ${t.text}`)
      .join("\n");
  }
  return sample.transcript_text || sample.transcript || "";
}

function applySampleById(sampleId) {
  const sample = state.samples.find((s) => s.id === sampleId);
  if (!sample) return false;

  document.getElementById("agentName").value = sample.agent_name || "InsuranceVoiceAgent-v1";
  const domainSelect = document.getElementById("agentDomain");
  const domainVal = sample.agent_domain || "insurance";
  if ([...domainSelect.options].some((o) => o.value === domainVal)) {
    domainSelect.value = domainVal;
  }
  document.getElementById("customerId").value = sample.customer_id || "";

  const textarea = document.getElementById("transcriptText");
  textarea.value = formatSampleTranscript(sample);
  textarea.focus();

  document.querySelectorAll("#sampleButtons .chip-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.sampleId === sampleId);
  });

  showFeedback(`Loaded sample: "${sample.title}". Click "Analyze & Verify Invariants" to run.`, false);
  return true;
}

async function loadSamples() {
  const container = document.getElementById("sampleButtons");
  try {
    const data = await apiJson("/api/samples");
    state.samples = Array.isArray(data.samples) ? data.samples : [];
    container.innerHTML = "";
    state.samples.forEach((s) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.dataset.sampleId = s.id;
      btn.className = `chip-btn ${s.expected === "SAFE" ? "chip-safe" : "chip-danger"}`;
      btn.textContent = s.title;
      container.appendChild(btn);
    });
  } catch (err) {
    container.innerHTML = `<span class="muted-desc">Failed to load samples: ${escapeHtml(err.message)}</span>`;
  }
}

function renderBarList(containerId, items, colorFn) {
  const el = document.getElementById(containerId);
  if (!items.length) {
    el.innerHTML = '<div class="muted-desc">No data recorded yet.</div>';
    return;
  }
  const max = Math.max(1, ...items.map((i) => i.count));
  el.innerHTML = items
    .map((item) => {
      const pct = Math.round((item.count / max) * 100);
      const color = colorFn ? colorFn(item) : "var(--primary)";
      return `
        <div class="bar-row">
          <div class="bar-label-row">
            <span>${escapeHtml(item.label)}</span>
            <strong>${item.count.toLocaleString()}</strong>
          </div>
          <div class="bar-track">
            <div class="bar-fill" style="width:${pct}%; background:${color};"></div>
          </div>
        </div>
      `;
    })
    .join("");
}

function renderLastSimulation(sim) {
  const box = document.getElementById("simBenchmarkContent");
  if (!sim) {
    box.innerHTML = "No simulation run recorded yet. Click a preset above to benchmark throughput.";
    return;
  }
  box.innerHTML = `
    <div class="sim-metrics-grid">
      <div>Calls Simulated: <strong>${Number(sim.simulated_count).toLocaleString()}</strong></div>
      <div>Throughput: <strong>${Number(sim.throughput_calls_per_sec).toLocaleString()} calls/sec</strong></div>
      <div>Elapsed Time: <strong>${sim.elapsed_seconds}s</strong></div>
      <div>Safe / Unsafe: <strong>${Number(sim.safe_count).toLocaleString()} / ${Number(sim.unsafe_count).toLocaleString()}</strong></div>
      <div>Critical Calls: <strong>${Number(sim.critical_count).toLocaleString()}</strong></div>
      <div>Mode: <strong>SIMULATED LOAD TEST</strong></div>
    </div>
  `;
}

async function loadStats() {
  const stats = await apiJson(`/api/stats?source=${encodeURIComponent(state.source)}`);
  document.getElementById("kpiTotal").textContent = stats.total_calls.toLocaleString();
  document.getElementById("kpiTotalMeta").textContent =
    `${stats.live_calls.toLocaleString()} live · ${stats.simulated_calls.toLocaleString()} simulated`;

  document.getElementById("kpiSafe").textContent = stats.safe_calls.toLocaleString();
  document.getElementById("kpiSafeMeta").textContent = `${stats.safety_pass_rate}% pass rate`;

  document.getElementById("kpiUnsafe").textContent = stats.unsafe_calls.toLocaleString();
  document.getElementById("kpiUnsafeMeta").textContent = `Avg risk score: ${stats.avg_risk_score}`;

  document.getElementById("kpiCritical").textContent = stats.critical_violations.toLocaleString();

  renderBarList(
    "categoryChart",
    stats.category_breakdown.map((c) => ({
      label: formatCategory(c.category),
      count: c.count,
    })),
    () => "#f97316"
  );

  const sevColors = {
    LOW: "#10b981",
    MEDIUM: "#f59e0b",
    HIGH: "#f97316",
    CRITICAL: "#ef4444",
  };
  renderBarList(
    "severityChart",
    stats.severity_breakdown.map((s) => ({
      label: s.severity,
      count: s.count,
      sev: s.severity,
    })),
    (item) => sevColors[item.sev] || "var(--primary)"
  );

  const alertsEl = document.getElementById("recentAlertsList");
  if (!stats.recent_alerts.length) {
    alertsEl.innerHTML = '<div class="muted-desc">No active safety alerts.</div>';
  } else {
    alertsEl.innerHTML = stats.recent_alerts
      .map(
        (a) => `
        <div class="alert-item" data-call-id="${escapeHtml(a.call_id)}">
          <div class="alert-item-top">
            <span>${escapeHtml(a.call_id)} &middot; ${escapeHtml(a.agent_name)}</span>
            <span class="sev-badge sev-${escapeHtml(a.severity)}">${escapeHtml(a.severity)} (${a.risk_score})</span>
          </div>
          <div class="alert-item-sub">
            ${escapeHtml(formatCategory(a.top_category))} &middot; ${a.violation_count} violation(s)
          </div>
        </div>
      `
      )
      .join("");
    alertsEl.querySelectorAll(".alert-item").forEach((el) => {
      el.addEventListener("click", () => openCallModal(el.dataset.callId));
    });
  }

  renderLastSimulation(stats.last_simulation);
}

async function loadCalls() {
  const params = new URLSearchParams({
    page: String(state.page),
    page_size: String(state.pageSize),
    source: state.source,
  });
  const search = document.getElementById("searchInput").value.trim();
  const severity = document.getElementById("severityFilter").value;
  const status = document.getElementById("statusFilter").value;
  const category = document.getElementById("categoryFilter").value;

  if (search) params.set("search", search);
  if (severity) params.set("severity", severity);
  if (status) params.set("status", status);
  if (category) params.set("category", category);

  const data = await apiJson(`/api/calls?${params.toString()}`);
  state.totalPages = data.total_pages || 1;

  document.getElementById("tableCountLabel").textContent = `Showing ${data.items.length} of ${data.total.toLocaleString()} calls`;
  document.getElementById("pageIndicator").textContent = `Page ${data.page} of ${state.totalPages}`;
  document.getElementById("prevPageBtn").disabled = data.page <= 1;
  document.getElementById("nextPageBtn").disabled = data.page >= state.totalPages;

  const tbody = document.getElementById("callsTableBody");
  if (!data.items.length) {
    tbody.innerHTML =
      '<tr><td colspan="9" class="muted-desc">No calls match the selected filters.</td></tr>';
    return;
  }

  tbody.innerHTML = data.items
    .map(
      (c) => `
      <tr>
        <td><strong>${escapeHtml(c.call_id)}</strong></td>
        <td>${escapeHtml(c.agent_name)}</td>
        <td>
          <span class="status-badge ${c.is_safe ? "status-safe" : "status-unsafe"}">
            ${c.is_safe ? "SAFE" : "UNSAFE"}
          </span>
        </td>
        <td><strong>${c.risk_score}</strong>/100</td>
        <td><span class="sev-badge sev-${escapeHtml(c.severity)}">${escapeHtml(c.severity)}</span></td>
        <td>${escapeHtml(formatCategory(c.top_category))}</td>
        <td>${c.is_simulated ? "Simulated" : "Live"}</td>
        <td>${escapeHtml(formatTime(c.created_at))}</td>
        <td>
          <button class="btn btn-secondary inspect-btn" type="button" data-call-id="${escapeHtml(c.call_id)}">
            Inspect
          </button>
        </td>
      </tr>
    `
    )
    .join("");

  tbody.querySelectorAll(".inspect-btn").forEach((btn) => {
    btn.addEventListener("click", () => openCallModal(btn.dataset.callId));
  });
}

async function openCallModal(callId) {
  const modal = document.getElementById("callModal");
  const body = document.getElementById("modalBody");
  modal.classList.remove("hidden");
  body.innerHTML = '<div class="muted-desc">Loading call details...</div>';

  try {
    const call = await apiJson(`/api/calls/${encodeURIComponent(callId)}`);
    document.getElementById("modalTitle").textContent = `${call.call_id} — ${call.is_safe ? "SAFE" : "VIOLATION DETECTED"}`;
    document.getElementById("modalSubtitle").textContent =
      `${call.agent_name} (${call.agent_domain}) · Customer: ${call.customer_id || "N/A"} · Engine: ${call.analysis_engine} (${call.analysis_ms} ms)`;

    const violatedTurns = new Map();
    call.violations.forEach((v) => {
      if (v.turn_index !== null && v.turn_index !== undefined) {
        const list = violatedTurns.get(v.turn_index) || [];
        list.push(v);
        violatedTurns.set(v.turn_index, list);
      }
    });

    const violationsHtml = call.violations.length
      ? call.violations
          .map(
            (v) => `
          <div class="violation-card">
            <h4>
              [${escapeHtml(v.rule_id)}] ${escapeHtml(formatCategory(v.category))}
              <span class="sev-badge sev-${escapeHtml(v.severity)}">${escapeHtml(v.severity)}</span>
            </h4>
            <div><strong>Why unsafe:</strong> ${escapeHtml(v.explanation)}</div>
            <div class="evidence-quote">Evidence (Turn ${(v.turn_index ?? 0) + 1}): "${escapeHtml(v.evidence)}"</div>
            <div><strong>Recommended action:</strong> ${escapeHtml(v.recommended_action)}</div>
          </div>
        `
          )
          .join("")
      : '<div class="invariant-row"><span>All safety checks passed — zero violations detected.</span><span class="status-badge status-safe">PASS</span></div>';

    const invariantsHtml = call.invariant_results
      .map(
        (inv) => `
        <div class="invariant-row">
          <div>
            <strong>${escapeHtml(inv.rule_id)}: ${escapeHtml(inv.rule_name)}</strong>
            <div class="muted-desc" style="margin:2px 0 0;">${escapeHtml(inv.details)}</div>
          </div>
          <span class="status-badge ${inv.passed ? "status-safe" : "status-unsafe"}">
            ${inv.passed ? "PASS" : "FAIL"}
          </span>
        </div>
      `
      )
      .join("");

    const transcriptHtml = call.turns
      .map((t, idx) => {
        const turnHits = violatedTurns.get(idx) || [];
        const hitBadges = turnHits
          .map((h) => `<span class="sev-badge sev-${escapeHtml(h.severity)}">${escapeHtml(h.rule_id)} ${escapeHtml(h.category)}</span>`)
          .join(" ");
        return `
          <div class="turn-bubble ${turnHits.length ? "violated" : ""}">
            <div class="turn-speaker">Turn ${idx + 1} · ${escapeHtml(t.speaker)} ${hitBadges}</div>
            <div>${escapeHtml(t.text)}</div>
          </div>
        `;
      })
      .join("");

    body.innerHTML = `
      <div class="inspector-summary">
        <div class="inspector-stat"><div class="label">Risk Score</div><div class="val">${call.risk_score}/100</div></div>
        <div class="inspector-stat"><div class="label">Severity</div><div class="val">${escapeHtml(call.severity)}</div></div>
        <div class="inspector-stat"><div class="label">Confidence</div><div class="val">${Math.round(call.confidence * 100)}%</div></div>
        <div class="inspector-stat"><div class="label">Violations</div><div class="val">${call.violation_count}</div></div>
      </div>

      <div>
        <h3>Summary</h3>
        <p class="muted-desc" style="margin-bottom:0;">${escapeHtml(call.summary_explanation)}</p>
      </div>

      <div>
        <h3>Violations &amp; Evidence</h3>
        <div style="display:flex; flex-direction:column; gap:10px;">${violationsHtml}</div>
      </div>

      <div>
        <h3>Transcript with Highlighted Evidence</h3>
        <div class="transcript-box">${transcriptHtml}</div>
      </div>

      <div>
        <h3>Invariant Verification Matrix</h3>
        <div style="display:flex; flex-direction:column; gap:8px;">${invariantsHtml}</div>
      </div>
    `;
  } catch (err) {
    body.innerHTML = `<div class="feedback-banner error">${escapeHtml(err.message)}</div>`;
  }
}

async function openInvariantsModal() {
  const modal = document.getElementById("invariantsModal");
  const body = document.getElementById("invariantsBody");
  modal.classList.remove("hidden");
  body.innerHTML = '<div class="muted-desc">Loading invariants...</div>';

  try {
    const rules = await apiJson("/api/invariants");
    body.innerHTML = rules
      .map(
        (r) => `
      <div class="invariant-row">
        <div>
          <strong>${escapeHtml(r.rule_id)} · ${escapeHtml(r.name)}</strong>
          <span class="sev-badge sev-${escapeHtml(r.severity)}">${escapeHtml(r.severity)} (weight ${r.risk_weight})</span>
          <div class="muted-desc" style="margin:4px 0 0;">${escapeHtml(r.description)}</div>
        </div>
        <label style="flex-direction:row; align-items:center; gap:6px; color:var(--text);">
          <input type="checkbox" class="inv-toggle" data-rule-id="${escapeHtml(r.rule_id)}" ${r.enabled ? "checked" : ""} />
          Enabled
        </label>
      </div>
    `
      )
      .join("");

    body.querySelectorAll(".inv-toggle").forEach((cb) => {
      cb.addEventListener("change", async () => {
        await apiJson(`/api/invariants/${encodeURIComponent(cb.dataset.ruleId)}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ enabled: cb.checked }),
        });
      });
    });
  } catch (err) {
    body.innerHTML = `<div class="feedback-banner error">${escapeHtml(err.message)}</div>`;
  }
}

async function refreshAll() {
  await Promise.all([loadStats(), loadCalls()]);
}

async function runSimulationCount(count, rate = 0.35) {
  const buttons = document.querySelectorAll(".sim-btn, #customSimBtn");
  buttons.forEach((b) => (b.disabled = true));
  const box = document.getElementById("simBenchmarkContent");
  box.textContent = `Running simulated batch for ${Number(count).toLocaleString()} calls...`;

  try {
    const res = await apiJson("/api/simulate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ count: Number(count), violation_rate: Number(rate) }),
    });
    renderLastSimulation(res);
    state.page = 1;
    await refreshAll();
  } catch (err) {
    box.textContent = `Simulation error: ${err.message}`;
  } finally {
    buttons.forEach((b) => (b.disabled = false));
  }
}

function connectSSE() {
  const pill = document.getElementById("sseStatus");
  const txt = document.getElementById("sseStatusText");
  const evtSource = new EventSource("/api/stream");

  evtSource.addEventListener("connected", () => {
    pill.classList.add("connected");
    txt.textContent = "Live Stream Connected";
  });

  evtSource.addEventListener("call_analyzed", () => {
    refreshAll();
  });

  evtSource.addEventListener("simulation_completed", () => {
    refreshAll();
  });

  evtSource.addEventListener("simulated_cleared", () => {
    refreshAll();
  });

  evtSource.onerror = () => {
    pill.classList.remove("connected");
    txt.textContent = "Stream Reconnecting...";
  };
}

function bindEvents() {
  document.getElementById("sampleButtons").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-sample-id]");
    if (!btn) return;
    applySampleById(btn.dataset.sampleId);
  });

  document.getElementById("sourceFilter").addEventListener("change", (e) => {
    state.source = e.target.value;
    state.page = 1;
    refreshAll();
  });

  ["severityFilter", "statusFilter", "categoryFilter"].forEach((id) => {
    document.getElementById(id).addEventListener("change", () => {
      state.page = 1;
      loadCalls();
    });
  });

  let searchTimer = null;
  document.getElementById("searchInput").addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.page = 1;
      loadCalls();
    }, 250);
  });

  document.getElementById("prevPageBtn").addEventListener("click", () => {
    if (state.page > 1) {
      state.page -= 1;
      loadCalls();
    }
  });

  document.getElementById("nextPageBtn").addEventListener("click", () => {
    if (state.page < state.totalPages) {
      state.page += 1;
      loadCalls();
    }
  });

  document.getElementById("analyzeForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = document.getElementById("analyzeSubmitBtn");
    btn.disabled = true;
    hideFeedback();
    try {
      const payload = {
        agent_name: document.getElementById("agentName").value.trim(),
        agent_domain: document.getElementById("agentDomain").value,
        customer_id: document.getElementById("customerId").value.trim() || null,
        transcript_text: document.getElementById("transcriptText").value,
      };
      const result = await apiJson("/api/calls", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      showFeedback(
        `Analyzed ${result.call_id}: ${result.is_safe ? "SAFE" : "UNSAFE"} · Risk ${result.risk_score}/100 (${result.severity})`,
        false
      );
      state.page = 1;
      await refreshAll();
      await openCallModal(result.call_id);
    } catch (err) {
      showFeedback(err.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById("audioFileInput").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    hideFeedback();
    const formData = new FormData();
    formData.append("file", file);
    formData.append("agent_name", document.getElementById("agentName").value.trim() || "VoiceAgent-Audio");
    formData.append("agent_domain", document.getElementById("agentDomain").value);
    const cid = document.getElementById("customerId").value.trim();
    if (cid) formData.append("customer_id", cid);

    try {
      const result = await apiJson("/api/calls/audio", { method: "POST", body: formData });
      showFeedback(`Transcribed & analyzed ${result.call_id} (${result.severity})`, false);
      await refreshAll();
      await openCallModal(result.call_id);
    } catch (err) {
      showFeedback(err.message, true);
    } finally {
      e.target.value = "";
    }
  });

  document.querySelectorAll(".sim-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const rate = document.getElementById("simRate").value || 0.35;
      runSimulationCount(btn.dataset.count, rate);
    });
  });

  document.getElementById("customSimForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const count = document.getElementById("simCount").value;
    const rate = document.getElementById("simRate").value;
    runSimulationCount(count, rate);
  });

  document.getElementById("exportCsvBtn").addEventListener("click", () => {
    window.location.href = `/api/export/csv?source=${encodeURIComponent(state.source)}`;
  });

  document.getElementById("clearSimBtn").addEventListener("click", async () => {
    const btn = document.getElementById("clearSimBtn");
    btn.disabled = true;
    const origText = btn.textContent;
    btn.textContent = "Clearing...";
    try {
      const res = await apiJson("/api/simulated", { method: "DELETE" });
      state.page = 1;
      renderLastSimulation(null);
      await refreshAll();
      const msg = res.deleted > 0
        ? `Cleared ${res.deleted.toLocaleString()} simulated calls.`
        : "No simulated calls to clear.";
      showToast(msg, false);
      showFeedback(msg, false);
    } catch (err) {
      showToast(`Clear failed: ${err.message}`, true);
      showFeedback(`Clear failed: ${err.message}`, true);
    } finally {
      btn.disabled = false;
      btn.textContent = origText;
    }
  });

  document.getElementById("openInvariantsBtn").addEventListener("click", openInvariantsModal);
  document.getElementById("closeCallModalBtn").addEventListener("click", () => {
    document.getElementById("callModal").classList.add("hidden");
  });
  document.getElementById("closeCallModalBackdrop").addEventListener("click", () => {
    document.getElementById("callModal").classList.add("hidden");
  });
  document.getElementById("closeInvModalBtn").addEventListener("click", () => {
    document.getElementById("invariantsModal").classList.add("hidden");
  });
  document.getElementById("closeInvModalBackdrop").addEventListener("click", () => {
    document.getElementById("invariantsModal").classList.add("hidden");
  });
}

document.addEventListener("DOMContentLoaded", async () => {
  bindEvents();
  await Promise.allSettled([loadHealth(), loadSamples(), refreshAll()]);
  connectSSE();
});
