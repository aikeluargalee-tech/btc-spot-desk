/* BTC Desktop v4 — Module #09: Volume Profile V3.1 Sentinel */
(function () {
  "use strict";

  const LOCAL_VP_URL = "./data/vp_card.json";
  const RAW_VP_URL = "https://raw.githubusercontent.com/aikeluargalee-tech/btc-spot-desk/main/data/vp_card.json";
  const FALLBACK_VP_URL = "https://aikeluargalee-tech.github.io/btc-volume-profile/data/vp_card.json";

  let VP_DATA = null;
  let VP_ERROR = "";
  let VP_LOADING = false;
  let INIT_OPTS = {};
  let GUIDE_OPEN = false;

  const tr = (k, fb) => (window.DeskI18n ? window.DeskI18n.t(k, fb) : fb) || fb;

  function esc(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function usd(n, dec = 0) {
    if (typeof n !== "number" || !Number.isFinite(n)) return "—";
    return "$" + n.toLocaleString("en-US", { minimumFractionDigits: dec, maximumFractionDigits: dec });
  }

  function pct(n, dec = 2) {
    if (typeof n !== "number" || !Number.isFinite(n)) return "—";
    return (n >= 0 ? "+" : "") + n.toFixed(dec) + "%";
  }

  function ageMinutes(iso) {
    if (!iso) return null;
    const ms = Date.parse(iso);
    if (!Number.isFinite(ms)) return null;
    return Math.max(0, (Date.now() - ms) / 60000);
  }

  function verdictTone(verdict) {
    if (verdict === "BULLISH_ACCEPTANCE" || verdict === "LOWER_REJECTION") return "up";
    if (verdict === "BEARISH_ACCEPTANCE" || verdict === "UPPER_REJECTION") return "dn";
    return "warn";
  }

  function compactBins(bins, maxBars = 35) {
    if (!Array.isArray(bins) || !bins.length) return [];
    if (bins.length <= maxBars) return bins;
    const groupSize = Math.ceil(bins.length / maxBars);
    const out = [];
    for (let i = 0; i < bins.length; i += groupSize) {
      const slice = bins.slice(i, i + groupSize);
      const avgPrice = slice.reduce((a, b) => a + Number(b.price || 0), 0) / slice.length;
      const sumVol = slice.reduce((a, b) => a + Number(b.volume || 0), 0);
      const types = new Set(slice.map((b) => b.type));
      let type = "normal";
      if (types.has("poc")) type = "poc";
      else if (types.has("hvn")) type = "hvn";
      else if (types.has("va")) type = "va";
      else if (types.has("lvn")) type = "lvn";
      out.push({ price: avgPrice, volume: sumVol, type });
    }
    return out;
  }

  function renderHistogram(card, chartData) {
    const rawBins = chartData?.bins || [];
    const bins = compactBins(rawBins, 35);
    if (!bins.length) {
      return `<div class="mut">${esc(tr("vp_no_chart", "Histogram bins unavailable."))}</div>`;
    }
    const maxVol = Math.max(...bins.map((b) => Number(b.volume || 0)), 1);
    const minP = Number(bins[0].price);
    const maxP = Number(bins[bins.length - 1].price);
    const span = Math.max(1, maxP - minP);
    const posPct = (price) => {
      if (typeof price !== "number" || !Number.isFinite(price)) return null;
      return Math.max(0, Math.min(100, ((price - minP) / span) * 100));
    };

    const valPct = posPct(card.val);
    const pocPct = posPct(card.poc);
    const vahPct = posPct(card.vah);
    const nowPct = posPct(card.btc_price);

    const barsHtml = bins
      .map((b) => {
        const hPct = Math.max(4, Math.round((Number(b.volume || 0) / maxVol) * 100));
        const cls = b.type === "poc" ? "poc" : b.type === "hvn" ? "hvn" : b.type === "va" ? "va" : b.type === "lvn" ? "lvn" : "norm";
        const tip = `${usd(b.price, 0)} · Vol ${Math.round(b.volume).toLocaleString("en-US")}`;
        return `<div class="vp-bar-col" title="${esc(tip)}"><div class="vp-bar ${cls}" style="height:${hPct}%;"></div></div>`;
      })
      .join("");

    const marker = (p, cls, label, stagger = 0) => {
      if (p === null) return "";
      const topPx = 4 + stagger * 16;
      return `
        <div class="vp-marker ${cls}" style="left:${p.toFixed(1)}%;">
          <span class="vp-marker-lbl" style="top:${topPx}px;">${esc(label)}</span>
        </div>`;
    };

    const nowBadge =
      nowPct !== null
        ? `<div class="vp-now-line" style="left:${nowPct.toFixed(1)}%;">
             <span class="vp-now-lbl">${esc(tr("vp_now", "NOW"))} ${esc(usd(card.btc_price, 0))}</span>
           </div>`
        : "";

    return `
      <div class="vp-chart-wrap">
        <div class="vp-chart-stage">
          ${marker(valPct, "val", `VAL ${usd(card.val, 0)}`, 0)}
          ${marker(pocPct, "poc", `POC ${usd(card.poc, 0)}`, 1)}
          ${marker(vahPct, "vah", `VAH ${usd(card.vah, 0)}`, 2)}
          ${nowBadge}
          <div class="vp-bars-row">${barsHtml}</div>
        </div>
        <div class="vp-chart-axis">
          <span>${esc(usd(minP, 0))}</span>
          <span>${esc(tr("vp_hist_note", "168h (7D) Rolling 1H Volume Profile · $50 Bins"))}</span>
          <span>${esc(usd(maxP, 0))}</span>
        </div>
        <div class="vp-legend">
          <span><i class="vp-dot poc"></i> POC</span>
          <span><i class="vp-dot hvn"></i> HVN</span>
          <span><i class="vp-dot va"></i> 70% VA</span>
          <span><i class="vp-dot lvn"></i> LVN</span>
        </div>
      </div>
    `;
  }

  function buildPrompt(data) {
    const card = data?.vp_card || {};
    const nowUtc = new Date().toISOString().slice(0, 19).replace("T", " ") + " UTC";
    const sgtMs = Date.now() + 8 * 3600000;
    const nowSgt = new Date(sgtMs).toISOString().slice(0, 19).replace("T", " ") + " SGT";
    const meta = window.DeskI18n?.getMeta?.() || { aiName: "English" };
    const cleanCard = { ...card };
    return [
      `BTC Desktop v4 — Module #09 Volume Profile V3.1 Sentinel Audit`,
      `Copied At: ${nowUtc} / ${nowSgt}`,
      `Reply Language: ${meta.aiName}`,
      ``,
      `Analyze the 168h Volume Profile (POC/VAH/VAL/HVN/LVN), AMT Shape (${card.shape || "—"}), Spot vs Perp Delta, OI Change, Funding, and ADX(14).`,
      `Validate whether the automated verdict (${card.verdict?.verdict || "—"}, ${card.verdict?.confidence ?? "—"}%) is high-edge or should be skipped.`,
      ``,
      JSON.stringify(cleanCard, null, 2),
    ].join("\n");
  }

  async function fetchVpJson(force = false) {
    if (VP_LOADING) return;
    VP_LOADING = true;
    VP_ERROR = "";
    const qs = `?t=${Date.now()}`;
    const urls = [LOCAL_VP_URL + qs, RAW_VP_URL + qs, FALLBACK_VP_URL + qs];
    let loaded = null;
    let lastErr = "";
    for (const u of urls) {
      try {
        const res = await fetch(u, { cache: force ? "no-store" : "default" });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const json = await res.json();
        if (json && json.vp_card) {
          loaded = json;
          break;
        }
      } catch (err) {
        lastErr = err?.message || String(err);
      }
    }
    VP_LOADING = false;
    if (loaded) {
      VP_DATA = loaded;
      VP_ERROR = "";
    } else if (!VP_DATA) {
      VP_ERROR = lastErr || "Failed to load vp_card.json";
    }
    render();
  }

  function render() {
    const host = document.getElementById("vpRoot");
    if (!host) return;

    if (!VP_DATA && VP_LOADING) {
      host.innerHTML = `<div class="card"><div class="mut">${esc(tr("vp_loading", "Loading Volume Profile V3.1 Sentinel…"))}</div></div>`;
      return;
    }

    if (!VP_DATA) {
      host.innerHTML = `
        <div class="card">
          <div class="reject-box"><b class="dn">${esc(tr("vp_err_title", "Volume Profile Data Unavailable"))}</b><br>${esc(VP_ERROR || "No data")}</div>
          <button type="button" class="btn btn-primary" id="btnVpRetry">${esc(tr("vp_retry", "Retry Load"))}</button>
        </div>`;
      return;
    }

    const card = VP_DATA.vp_card || {};
    const v = card.verdict || {};
    const vName = v.verdict || "NO_TRADE";
    const vCls = verdictTone(vName);
    const conf = typeof v.confidence === "number" ? v.confidence : 0;
    const minsOld = ageMinutes(card.last_updated || card.generated_at);
    const isStale = minsOld !== null && minsOld > 120;
    const setups = Array.isArray(card.trade_setups) ? card.trade_setups : [];
    const activeSetup = setups[0] || null;
    const evidence = Array.isArray(v.evidence) ? v.evidence : [];
    const warnings = Array.isArray(v.warnings) ? v.warnings : [];
    const confirmList = Array.isArray(v.confirmation_needed) ? v.confirmation_needed : [];

    host.innerHTML = `
      <div class="card regime-part-card" id="vpBeginnerBox">
        <div class="regime-part-banner">
          <div class="hub-card-top" style="margin-bottom:4px;">
            <div class="regime-part-head" style="margin-bottom:0;">
              <span class="badge part-a-badge">PART A</span>
              <h2 class="regime-part-title-dark">${esc(tr("pa_vp_title", "Volume Profile V3.1 Verdict & Confidence"))}</h2>
            </div>
            <span class="badge ${vCls}">${esc(vName)} · ${conf}%</span>
          </div>
          <p class="regime-part-sub">${esc(tr("vp_pa_sub", "168h Auction Market Theory (AMT) fair-value structure + spot & perpetual order-flow filter."))}</p>
        </div>
        <div class="regime-part-body">
          ${isStale ? `<div class="reject-box" style="margin-bottom:10px;font-size:12px;"><b class="warn">${esc(tr("vp_stale_warn", "STALE DATA WARNING:"))}</b> ${Math.round(minsOld)}m old (>120m).</div>` : ""}
          <div class="vp-verdict-bar ${vCls}">
            <div class="vp-verdict-head">
              <span class="vp-verdict-name">${esc(vName)}</span>
              <span class="badge ${vCls}">${esc(v.status || "—")} · ${esc(v.bias || "NEUTRAL")}</span>
            </div>
            <div class="vp-conf-track"><div class="vp-conf-fill ${vCls}" style="width:${Math.max(0, Math.min(100, conf))}%"></div></div>
            <div class="vp-verdict-sub">${esc(v.summary || "")}</div>
          </div>

          <div class="grid-3" style="margin-top:10px;">
            <div class="stat">
              <div class="k">${esc(tr("vp_k_shape", "Profile Shape & Session"))}</div>
              <div class="v">${esc(card.shape || "—")} · ${esc(card.session || "—")}</div>
              <div class="hint">ADX(14): ${typeof card.adx === "number" ? card.adx.toFixed(1) : "—"} · ${esc(card.price_location || v.price_location || "—")}</div>
            </div>
            <div class="stat">
              <div class="k">${esc(tr("vp_k_va", "70% Value Area"))}</div>
              <div class="v">${esc(usd(card.val, 0))} – ${esc(usd(card.vah, 0))}</div>
              <div class="hint">POC: <b>${esc(usd(card.poc, 0))}</b> · ${esc(tr("vp_dev_poc", "Dev POC:"))} ${esc(card.developing_poc || "—")}</div>
            </div>
            <div class="stat">
              <div class="k">${esc(tr("vp_k_size", "Suggested Size Tier"))}</div>
              <div class="v">${esc(card.size_recommendation || "SKIP")}</div>
              <div class="hint">${esc(tr("vp_now", "NOW"))}: <b>${esc(usd(card.btc_price, 0))}</b> · ${minsOld !== null ? Math.round(minsOld) + "m" : "—"}</div>
            </div>
          </div>
        </div>
      </div>

      <div class="card regime-part-card" id="vpAiBox">
        <div class="regime-part-banner">
          <div class="regime-part-head">
            <span class="badge part-b-badge">PART B</span>
            <h2 class="regime-part-title-dark">${esc(tr("part_b_title", "Ask an AI for a Deeper Breakdown"))}</h2>
          </div>
          <p class="regime-part-sub">${esc(tr("part_b_sub", "Copy this packet into ChatGPT, Gemini, Claude, Grok, DeepSeek, or Kimi for a fuller, context-aware explanation beyond fixed rules."))}</p>
        </div>
        <div class="regime-part-body">
          <div class="actions">
            <button type="button" class="btn btn-primary" id="btnCopyVpAi">${esc(tr("copy_vp_ai", "[Copy Volume Profile Prompt + JSON]"))}</button>
            <button type="button" class="btn" id="btnRefreshVp">${esc(tr("vp_refresh_btn", "Refresh VP Data"))}</button>
            <span class="mut" id="vpAiMsg" style="align-self:center;font-size:12px;"></span>
          </div>
        </div>
      </div>

      <div class="regime-advanced-section" id="vpAdvancedSection">
        <div class="regime-part-banner regime-part-banner-card">
          <div class="regime-part-head">
            <span class="badge part-c-badge">PART C</span>
            <span class="regime-part-title-dark">${esc(tr("pc_vp_title", "168h Histogram, Order-Flow Telemetry & Trade Setup"))}</span>
          </div>
          <p class="regime-part-sub">${esc(tr("pc_vp_sub", "Full $50-bin distribution, HVN/LVN nodes, Spot/Perp delta alignment & AMT invalidation rules."))}</p>
        </div>

        <div class="regime-advanced-body">
          <div class="card">
            <h2>${esc(tr("vp_h_hist", "168-Hour Rolling Volume Profile Histogram"))}</h2>
            ${renderHistogram(card, VP_DATA.chart_data)}
          </div>

          <div class="grid-2" style="margin-top:10px;">
            <div class="card">
              <h2>${esc(tr("vp_h_levels", "Key AMT Levels & Nodes"))}</h2>
              <div class="kv-grid">
                <div class="kv"><span>VAH</span><b>${esc(usd(card.vah, 0))} (${card.touch_count_vah ?? 0} touches)</b></div>
                <div class="kv"><span>POC</span><b>${esc(usd(card.poc, 0))}</b></div>
                <div class="kv"><span>VAL</span><b>${esc(usd(card.val, 0))} (${card.touch_count_val ?? 0} touches)</b></div>
                <div class="kv"><span>HVN Range</span><b>${esc(card.hvn_range || "—")}</b></div>
                <div class="kv"><span>1H Closes Outside VA</span><b>${card.consecutive_closes_outside_va ?? 0} (Above ${card.closes_above_vah ?? 0} / Below ${card.closes_below_val ?? 0})</b></div>
                <div class="kv"><span>Last 6H Excursion</span><b>${esc(card.last_excursion || "NONE")}</b></div>
              </div>
            </div>

            <div class="card">
              <h2>${esc(tr("vp_h_flow", "Spot & Perpetual Order Flow"))}</h2>
              <div class="kv-grid">
                <div class="kv"><span>Spot Δ (24h)</span><b class="${(card.spot_delta_pct || 0) >= 0 ? "up" : "dn"}">${esc(pct(card.spot_delta_pct, 2))}</b></div>
                <div class="kv"><span>Perp Δ</span><b class="${(card.perp_delta_pct || 0) >= 0 ? "up" : "dn"}">${esc(pct(card.perp_delta_pct, 2))}</b></div>
                <div class="kv"><span>OI Δ</span><b>${esc(pct(card.oi_change_pct, 2))}</b></div>
                <div class="kv"><span>Funding Rate</span><b>${typeof card.funding_rate === "number" ? card.funding_rate.toFixed(4) + "%" : "—"}</b></div>
                <div class="kv"><span>Mark Price</span><b>${esc(usd(card.mark_price, 0))}</b></div>
                <div class="kv"><span>Sources</span><b>${esc((card.data_sources?.spot || "—") + " / " + (card.data_sources?.perp || "—"))}</b></div>
              </div>
            </div>
          </div>

          <div class="card" style="margin-top:10px;">
            <h2>${esc(tr("vp_h_setup", "Conditional AMT Trade Setup & Evidence"))}</h2>
            ${
              activeSetup
                ? `<div class="kv-grid" style="margin-bottom:10px;">
                     <div class="kv"><span>Setup Type</span><b class="${activeSetup.direction === "LONG" ? "up" : "dn"}">${esc(activeSetup.direction)} · ${esc(activeSetup.setup_type)}</b></div>
                     <div class="kv"><span>Entry</span><b>${esc(usd(activeSetup.entry, 0))}</b></div>
                     <div class="kv"><span>Target 1 (${esc(activeSetup.t1_label || "T1")})</span><b class="up">${esc(usd(activeSetup.t1, 0))} (${activeSetup.rr_t1 ?? "—"}R)</b></div>
                     <div class="kv"><span>Target 2 (${esc(activeSetup.t2_label || "T2")})</span><b class="up">${esc(usd(activeSetup.t2, 0))} (${activeSetup.rr_t2 ?? "—"}R)</b></div>
                     <div class="kv"><span>Stop Loss</span><b class="dn">${esc(usd(activeSetup.stop_loss, 0))}</b></div>
                     <div class="kv"><span>Invalidation</span><b>${esc(usd(activeSetup.invalidation, 0))}</b></div>
                   </div>`
                : `<div class="reject-box" style="margin-bottom:10px;font-size:12px;">${esc(tr("vp_no_setup", "Trade setups withheld by design during BALANCED_ROTATION or NO_TRADE."))}</div>`
            }
            <div class="grid-2">
              <div>
                <div class="k" style="margin-bottom:4px;">${esc(tr("vp_ev_lbl", "Evidence"))}</div>
                <ul class="mut" style="margin:0;padding-left:18px;font-size:12px;">
                  ${evidence.length ? evidence.map((e) => `<li>${esc(e)}</li>`).join("") : `<li>—</li>`}
                </ul>
              </div>
              <div>
                <div class="k" style="margin-bottom:4px;">${esc(tr("vp_warn_lbl", "Warnings & Confirmation"))}</div>
                <ul class="mut" style="margin:0;padding-left:18px;font-size:12px;">
                  ${[...warnings, ...confirmList].length ? [...warnings, ...confirmList].map((w) => `<li>${esc(w)}</li>`).join("") : `<li>—</li>`}
                </ul>
              </div>
            </div>
          </div>

          <details class="card srmap-guide-box" style="margin-top:10px;" ${GUIDE_OPEN ? "open" : ""}>
            <summary class="srmap-guide-summary">
              <span>${esc(tr("vp_guide_title", "30-Second Guide: How to Read Volume Profile Shapes & AMT Verdicts"))}</span>
              <span class="badge">${esc(tr("tap_expand", "TAP TO EXPAND"))}</span>
            </summary>
            <div class="srmap-guide-body">
              <div>${esc(tr("vp_g_1", "D-Shape = Balanced bell curve inside Value Area (mean-reversion rotation; avoid chasing mid-range)."))}</div>
              <div>${esc(tr("vp_g_2", "P-Shape = Upper-skewed acceptance (bulls holding above VAH or upper distribution)."))}</div>
              <div>${esc(tr("vp_g_3", "b-Shape = Lower-skewed acceptance (sellers holding below VAL or lower distribution)."))}</div>
              <div>${esc(tr("vp_g_4", "B-Shape = Bimodal profile with two HVN magnets separated by a thin LVN fast-move valley."))}</div>
            </div>
          </details>
        </div>
      </div>
    `;
  }

  function bindEvents() {
    const host = document.getElementById("vpRoot");
    if (!host || host.dataset.vpBound === "1") return;
    host.dataset.vpBound = "1";
    host.addEventListener("click", (e) => {
      const target = e.target;
      if (!(target instanceof Element)) return;
      if (target.closest("#btnCopyVpAi")) {
        const txt = buildPrompt(VP_DATA);
        INIT_OPTS.copyWithFeedback?.(
          txt,
          tr("copied_vp_ai", "Copied Volume Profile Prompt + JSON!"),
          "vpAiMsg"
        );
        return;
      }
      if (target.closest("#btnRefreshVp") || target.closest("#btnVpRetry")) {
        fetchVpJson(true);
      }
    });
    host.addEventListener("toggle", (e) => {
      if (e.target instanceof HTMLDetailsElement && e.target.classList.contains("srmap-guide-box")) {
        GUIDE_OPEN = e.target.open;
      }
    }, true);
  }

  window.VP_SENTINEL = {
    init(opts = {}) {
      INIT_OPTS = opts;
      bindEvents();
      if (!VP_DATA && !VP_LOADING) {
        fetchVpJson(false);
      } else {
        render();
      }
    },
    render,
    getHubMeta() {
      const card = VP_DATA?.vp_card;
      if (!card) {
        return {
          badge: "AMT V3.1",
          badgeCls: "warn",
          status: tr("vp_hub_loading", "168h Volume Profile Sentinel"),
        };
      }
      const vName = card.verdict?.verdict || "NO_TRADE";
      const conf = card.verdict?.confidence ?? 0;
      return {
        badge: `${card.shape || "D"} · ${vName}`,
        badgeCls: verdictTone(vName),
        status: `${vName} (${conf}%) · POC ${usd(card.poc, 0)}`,
      };
    },
  };
})();
