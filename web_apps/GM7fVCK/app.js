// Cargo Schedule Risk Desk - front end. Display only: numbers come from the backend (governed datasets).
var AGENT_CHAT_URL = "https://dss-0695c1a1-a3e468a0-int2.gis-dataiker-2.getitstarted.dataiku.com/projects/ADNOCGAS_CARGODESK/webapps/hkFNkft/view"; // TODO: native Agent Chat URL of the Cargo Desk agent (set when the agent is built)

(function () {
  var DATA = null, VIEW = "before", CURRENT = null;
  var $ = function (id) { return document.getElementById(id); };
  var LABELS = {eta_vs_laycan_hours: "ETA vs laycan", wind_forecast_kn: "Wind forecast", vessel_age_years: "Vessel age", berth_open: "Berth open", product_berths_open: "Product berths open", laycan_month: "Laycan month"};
  var VNAME = {before: "Before closure", after: "After closure", optimised: "Optimised plan"};

  function bu(p) {
    var f = window.getWebAppBackendUrl || (window.parent && window.parent.getWebAppBackendUrl);
    return f ? f(p) : p;
  }
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) { return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]; }); }
  function pct(x) { return (Number(x) * 100).toFixed(0) + "%"; }
  function dt(s) { if (!s) return ""; var p = s.split("-"); var d = new Date(+p[0], +p[1] - 1, +p[2]); return d.getDate() + " " + d.toLocaleString("en-GB", {month: "short"}); }
  function dow(s) { var p = s.split("-"); return new Date(+p[0], +p[1] - 1, +p[2]).toLocaleString("en-GB", {weekday: "short"}); }
  function usd(n) { return "USD " + Math.round(n).toLocaleString("en-US"); }
  function toast(msg) { var t = $("toast"); t.textContent = msg; t.hidden = false; clearTimeout(toast._t); toast._t = setTimeout(function () { t.hidden = true; }, 4200); }
  function berthName(id) { var b = (DATA.berths || []).filter(function (x) { return x.berth_id === id; })[0]; return b ? b.site + " · " + id.replace(/^[A-Z]+-/, "") : id; }
  function shortBerth(id) { return id.split("-").slice(1).join("-"); }

  function load() {
    fetch(bu("/api/data")).then(function (r) { return r.json(); }).then(function (d) {
      if (d.error) throw new Error(d.error);
      DATA = d; $("boot").hidden = true; render();
    }).catch(function (e) {
      $("boot").hidden = true; var el = $("err"); el.hidden = false;
      el.textContent = "Could not load schedule data (" + e.message + "). Check that datasets optimised_plan, tank_projection, berth_calendar, berths, cargo_risk and notice_drafts are built, then reload.";
    });
  }

  function render() { kpis(); banner(); timeline(); chart(); table(); }
  function V() { return DATA.views[VIEW]; }

  function kpis() {
    var k = V().kpis, el = $("kpis");
    var alarm = k.lpg_alarm_date ? "Alarm " + dt(k.lpg_alarm_date) : "No alarm day";
    var riskCls = k.at_risk > 0 ? " risk" : "";
    var arSub = VIEW === "optimised" ? k.changes + " of " + k.flagged + " flagged cargoes re-planned" : "delay risk above threshold";
    el.innerHTML =
      '<div class="cd-kpi' + riskCls + '"><div class="cd-kl">Cargoes at risk</div><div class="cd-kv' + (k.at_risk ? " risk" : "") + '">' + k.at_risk + '</div><div class="cd-ks">' + esc(arSub) + '</div></div>' +
      '<div class="cd-kpi' + (k.lpg_alarm_date ? " risk" : "") + '"><div class="cd-kl">LPG tank peak fill</div><div class="cd-kv' + (k.lpg_alarm_date ? " risk" : "") + '">' + Number(k.lpg_peak).toFixed(1) + '<small>%</small></div><div class="cd-ks">' + esc(alarm) + ' · limit ' + k.lpg_alarm_pct + '%</div></div>' +
      '<div class="cd-kpi"><div class="cd-kl">Berths open · ' + dt(k.first_day) + '</div><div class="cd-kv">' + k.berths_open + '<small>/ ' + k.berths_total + '</small></div><div class="cd-ks">' + k.berth_days_open + ' of ' + k.berth_days_total + ' berth-days open</div></div>' +
      '<div class="cd-kpi' + (k.demurrage > 0 ? " risk" : "") + '"><div class="cd-kl">Demurrage exposure</div><div class="cd-kv' + (k.demurrage > 0 ? " risk" : "") + '">' + usd(k.demurrage).replace("USD ", "<small>USD</small> ") + '</div><div class="cd-ks">vessel waiting costs</div></div>' +
      '<div class="cd-kpi"><div class="cd-kl">Changes in plan</div><div class="cd-kv">' + k.changes + '</div><div class="cd-ks">' + (VIEW === "optimised" ? "cargoes moved" : "no re-planning") + '</div></div>';
  }

  function banner() {
    var k = V().kpis, b = $("banner"), t = "", risk = false;
    if (VIEW === "before") t = "Before the closure: all five berths open, no cargo above the delay-risk threshold, LPG tank peaks at " + Number(k.lpg_peak).toFixed(1) + "%.";
    else if (VIEW === "after") { risk = true; t = "Ruwais LPG Berth 2 is closed for four days. " + k.at_risk + " cargoes are at risk, the LPG tank reaches " + Number(k.lpg_peak).toFixed(1) + "% on " + dt(k.lpg_alarm_date) + " and demurrage exposure is " + usd(k.demurrage) + " if nothing changes."; }
    else t = "Optimised plan: " + k.changes + " cargoes re-planned, LPG tank peaks at " + Number(k.lpg_peak).toFixed(1) + "% (below the " + k.lpg_alarm_pct + "% alarm), demurrage " + usd(k.demurrage) + ".";
    b.className = "cd-banner" + (risk ? " risk" : ""); b.textContent = t;
  }

  function days() {
    var s = DATA.horizon_start.split("-"), out = [];
    for (var i = 0; i < 14; i++) { var d = new Date(+s[0], +s[1] - 1, +s[2] + i); out.push(d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0")); }
    return out;
  }

  function timeline() {
    var ds = days(), v = V(), h = '<div class="tl"><div></div>';
    ds.forEach(function (d) { h += '<div class="hd">' + dow(d) + '<b>' + d.slice(8) + '</b></div>'; });
    var closed = {}; v.closed.forEach(function (c) { closed[c.berth_id + "|" + c.date] = c.reason || "Closed"; });
    DATA.berths.forEach(function (b) {
      h += '<div class="bl"><b>' + esc(shortBerth(b.berth_id)) + '</b><span>' + esc(b.site) + ' · ' + esc(b.product) + '</span></div>';
      ds.forEach(function (d) {
        var key = b.berth_id + "|" + d, cls = closed[key] ? " closed" : "", inner = "";
        v.cargoes.forEach(function (c) {
          if (c.new_berth === b.berth_id && c.new_date === d) {
            var kind = c.changed ? "moved" : (c.at_risk ? "risk" : "");
            var badge = c.changed ? '<span class="mv" title="Moved from ' + esc(c.planned_berth) + ' ' + esc(c.planned_date) + '">' + (c.planned_berth !== c.new_berth ? "⇄" : "→") + '</span>' : "";
            inner += '<div class="bar ' + kind + '" tabindex="0" role="button" data-id="' + c.cargo_id + '" title="' + esc(c.cargo_id + " · " + c.buyer + " · risk " + pct(c.delay_risk)) + '">' + c.cargo_id + badge + '</div>';
          }
        });
        h += '<div class="cell' + cls + '" title="' + (closed[key] ? esc(b.berth_id + " closed: " + closed[key]) : "") + '">' + inner + '</div>';
      });
    });
    h += '</div>';
    $("timeline").innerHTML = h;
    $("tlsub").textContent = VIEW === "optimised" ? "Moved cargoes are outlined in blue; the badge shows a berth or date change." : (VIEW === "after" ? "Hatched cells are closed berth-days; amber cargoes are at risk." : "All berths open; no cargo above the risk threshold.");
    Array.prototype.forEach.call($("timeline").querySelectorAll(".bar"), function (el) {
      el.onclick = function () { openDrawer(el.getAttribute("data-id")); };
      el.onkeydown = function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); el.click(); } };
    });
  }

  function chart() {
    var tanks = V().tanks, W = 1100, H = 330, L = 46, R = 90, T = 16, B = 34, pw = W - L - R, ph = H - T - B;
    var order = ["LNG", "Sulphur", "LPG"], col = {LNG: "#9db8dc", Sulphur: "#b7c0c8", LPG: "#1d51a3"};
    var n = (tanks.LPG || []).length || 14;
    var x = function (i) { return L + pw * i / (n - 1); }, y = function (p) { return T + ph * (1 - p / 100); };
    var s = '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Tank fill projection">';
    [0, 25, 50, 75, 100].forEach(function (g) { s += '<line x1="' + L + '" x2="' + (L + pw) + '" y1="' + y(g) + '" y2="' + y(g) + '" stroke="#eceff1"/><text x="' + (L - 8) + '" y="' + (y(g) + 4) + '" text-anchor="end" font-size="11" fill="#7b8590">' + g + '%</text>'; });
    var alarm = ((tanks.LPG || [{}])[0].alarm_pct) || 95;
    s += '<line x1="' + L + '" x2="' + (L + pw) + '" y1="' + y(alarm) + '" y2="' + y(alarm) + '" stroke="#ffb800" stroke-width="1.5" stroke-dasharray="6 4"/><text x="' + (L + pw + 6) + '" y="' + (y(alarm) + 4) + '" font-size="11" font-weight="600" fill="#8a5d00">Alarm ' + alarm + '%</text>';
    var dsx = (tanks.LPG || []);
    dsx.forEach(function (r, i) { if (i % 2 === 0) s += '<text x="' + x(i) + '" y="' + (H - 10) + '" text-anchor="middle" font-size="11" fill="#7b8590">' + dt(r.date) + '</text>'; });
    order.forEach(function (p) {
      var rows = tanks[p]; if (!rows) return;
      var pts = rows.map(function (r, i) { return x(i) + "," + y(r.fill_pct); }).join(" ");
      s += '<polyline fill="none" stroke="' + col[p] + '" stroke-width="' + (p === "LPG" ? 3.5 : 2) + '" stroke-linejoin="round" stroke-linecap="round" points="' + pts + '"/>';
      var last = rows[rows.length - 1];
      s += '<text x="' + (x(rows.length - 1) + 8) + '" y="' + (y(last.fill_pct) + 4) + '" font-size="12" font-weight="' + (p === "LPG" ? 700 : 500) + '" fill="' + (p === "LPG" ? "#1d51a3" : "#6b7580") + '">' + p + '</text>';
      rows.forEach(function (r, i) {
        var hot = r.above_alarm === true || r.above_alarm === "true";
        s += '<circle cx="' + x(i) + '" cy="' + y(r.fill_pct) + '" r="' + (hot ? 6 : (p === "LPG" ? 3.2 : 0)) + '" fill="' + (hot ? "#ffb800" : col[p]) + '" stroke="' + (hot ? "#8a5d00" : "none") + '"><title>' + p + " " + dt(r.date) + ": " + Number(r.fill_pct).toFixed(1) + "%" + '</title></circle>';
      });
    });
    $("chart").innerHTML = s + '</svg>';
    $("tanklegend").innerHTML = '<span><i class="lg" style="background:#1d51a3"></i>LPG</span><span><i class="lg" style="background:#9db8dc"></i>LNG</span><span><i class="lg" style="background:#b7c0c8"></i>Sulphur</span><span><i class="lg lg-risk"></i>Above alarm</span>';
  }

  function table() {
    var rows = V().cargoes, h = '<thead><tr><th>Cargo</th><th>Product</th><th>Buyer</th><th>Vessel</th><th>Laycan</th><th>Planned → new berth / date</th><th>Delay risk</th><th>Status</th></tr></thead><tbody>';
    rows.forEach(function (c) {
      var mv = (c.planned_berth !== c.new_berth || c.planned_date !== c.new_date);
      var plan = esc(shortBerth(c.planned_berth)) + " " + dt(c.planned_date) + '<span class="arrow">→</span><span class="' + (mv ? "chg" : "") + '">' + esc(shortBerth(c.new_berth)) + " " + dt(c.new_date) + '</span>';
      var tone = c.status === "Moved" ? "moved" : (c.at_risk ? "risk" : "");
      h += '<tr tabindex="0" data-id="' + c.cargo_id + '"><td class="id">' + c.cargo_id + '</td><td>' + esc(c.product) + '</td><td>' + esc(c.buyer) + '</td><td>' + esc(c.vessel) + '</td><td>' + dt(c.laycan_start) + '–' + dt(c.laycan_end) + '</td><td>' + plan + '</td>' +
        '<td><div class="rb' + (c.at_risk ? " risk" : "") + '"><div class="t"><i style="width:' + Math.min(100, c.delay_risk * 100) + '%"></i></div><b>' + pct(c.delay_risk) + '</b></div></td><td><span class="chip ' + tone + '">' + esc(c.status) + '</span></td></tr>';
    });
    $("table").innerHTML = h + '</tbody>';
    Array.prototype.forEach.call($("table").querySelectorAll("tbody tr"), function (tr) {
      tr.onclick = function () { openDrawer(tr.getAttribute("data-id")); };
      tr.onkeydown = function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); tr.click(); } };
    });
  }

  function openDrawer(id) {
    var c = V().cargoes.filter(function (x) { return x.cargo_id === id; })[0]; if (!c) return; CURRENT = c;
    var ex = c.explanations || {}, keys = Object.keys(ex).sort(function (a, b) { return Math.abs(ex[b]) - Math.abs(ex[a]); });
    var mx = Math.max.apply(null, keys.map(function (k) { return Math.abs(ex[k]); }).concat([0.0001]));
    var drivers = keys.length ? keys.map(function (k) {
      var w = Math.abs(ex[k]) / mx * 50, up = ex[k] > 0;
      return '<div class="drv"><span>' + esc(LABELS[k] || k) + '</span><div class="t"><i class="' + (up ? "up" : "dn") + '" style="width:' + w + '%"></i></div><span class="v">' + (up ? "+" : "−") + Math.abs(ex[k]).toFixed(2) + '</span></div>';
    }).join("") + '<div class="cd-muted" style="font-size:12px">Amber raises delay risk, blue lowers it.</div>' : "";
    var f = c.features || {};
    var fv = '<div class="kv" style="margin-top:12px"><div><small>ETA vs laycan</small><b>' + esc(f.eta_vs_laycan_hours) + ' h</b></div><div><small>Wind forecast</small><b>' + esc(f.wind_forecast_kn) + ' kn</b></div><div><small>Berth open</small><b>' + (Number(f.berth_open) ? "Yes" : "No") + '</b></div><div><small>Vessel age</small><b>' + esc(f.vessel_age_years) + ' yrs</b></div></div>';
    var mv = (c.planned_berth !== c.new_berth || c.planned_date !== c.new_date);
    var change = VIEW === "optimised" && c.change_reason ? '<div class="quote">' + esc(c.change_reason) + '</div><p style="margin:10px 0 0">' + esc(c.planned_berth) + " " + dt(c.planned_date) + ' → <b class="chg">' + esc(c.new_berth) + " " + dt(c.new_date) + '</b></p>'
      : '<p style="margin:0">' + (VIEW === "optimised" ? "No change to this cargo in the optimised plan." : (VIEW === "after" && mv ? "Without re-planning the cargo slips from " + esc(c.planned_berth) + " " + dt(c.planned_date) + " to " + esc(c.new_berth) + " " + dt(c.new_date) + "." : "Cargo stays as planned in this view.")) + '</p>';
    var notice = c.notice ? '<input class="drawer-in" id="nsub" value="' + esc(c.notice.subject) + '" aria-label="Notice subject"><textarea class="drawer-in" id="nbody" aria-label="Notice body">' + esc(c.notice.body) + '</textarea>' +
      '<div style="margin-top:12px"><button class="cd-btn" id="approve">Approve plan change</button></div>' : '<p style="margin:0;color:#7b8590">' + (VIEW === "optimised" ? "No notice drafted: this cargo is not moved." : "Notices are drafted for the optimised plan. Switch to Optimised plan.") + '</p>';
    var wi = '<div class="wi"><label>ETA vs laycan (hours)<input class="drawer-in" type="number" id="wi_eta" value="' + esc(f.eta_vs_laycan_hours) + '"></label>' +
      '<label>Wind forecast (kn)<input class="drawer-in" type="number" id="wi_wind" value="' + esc(f.wind_forecast_kn) + '"></label>' +
      '<label>Vessel age (years)<input class="drawer-in" type="number" id="wi_age" value="' + esc(f.vessel_age_years) + '"></label>' +
      '<label class="tog"><input type="checkbox" id="wi_open"' + (Number(f.berth_open) ? " checked" : "") + '> Berth open</label></div>' +
      '<button class="cd-btn cd-btn-ghost" id="rescore">Re-score</button><div class="res" id="res">Model delay probability for the original values: <b>' + pct(c.delay_risk) + '</b></div>';
    $("drawer").innerHTML = '<div class="dh"><div><div class="e">' + esc(c.product) + ' · ' + esc(c.site) + '</div><h3>' + c.cargo_id + ' · ' + esc(c.buyer) + '</h3></div><button class="dx" id="dx" aria-label="Close">×</button></div><div class="db">' +
      '<div class="blk"><h4>Delay risk</h4><div class="big' + (c.at_risk ? " risk" : "") + '">' + pct(c.delay_risk) + '</div><div class="cd-muted">' + esc(c.vessel) + ' · ' + esc(c.vessel_type) + ' · ' + Number(c.quantity_t).toLocaleString("en-US") + ' t · ' + esc(c.status) + '</div><div style="margin-top:14px">' + drivers + '</div>' + fv + '</div>' +
      '<div class="blk"><h4>What changed and why</h4>' + change + '</div>' +
      '<div class="blk"><h4>Buyer contract terms</h4><div class="kv"><div><small>Contract</small><b>' + esc(c.contract_type) + ' · ' + esc(c.country) + '</b></div><div><small>Notice period</small><b>' + esc(c.notice_hours) + ' h</b></div><div><small>Laycan flexibility</small><b>' + esc(c.laycan_flex_days) + ' days</b></div><div><small>Demurrage</small><b>' + usd(c.demurrage_usd_per_day) + ' / day</b></div><div><small>Laycan</small><b>' + dt(c.laycan_start) + ' – ' + dt(c.laycan_end) + '</b></div><div><small>Demurrage exposure (' + esc(VNAME[VIEW]) + ')</small><b>' + usd(c.demurrage_usd) + '</b></div></div></div>' +
      '<div class="blk"><h4>Draft notice to buyer</h4>' + notice + '</div>' +
      '<div class="blk"><h4>What-if</h4>' + wi + '</div></div>';
    $("scrim").hidden = false; $("drawer").classList.add("open"); $("drawer").setAttribute("aria-hidden", "false");
    $("dx").onclick = closeDrawer;
    if ($("approve")) $("approve").onclick = function () { toast("Plan change for " + c.cargo_id + " approved (simulated). Nothing was sent or saved."); };
    $("rescore").onclick = rescore;
  }
  function closeDrawer() { $("scrim").hidden = true; $("drawer").classList.remove("open"); $("drawer").setAttribute("aria-hidden", "true"); }

  function rescore() {
    var c = CURRENT, f = c.features, res = $("res");
    res.textContent = "Scoring…";
    var body = {eta_vs_laycan_hours: +$("wi_eta").value, wind_forecast_kn: +$("wi_wind").value, vessel_age_years: +$("wi_age").value, berth_open: $("wi_open").checked ? 1 : 0,
      product_berths_open: f.product_berths_open, product: c.product, laycan_month: f.laycan_month};
    fetch(bu("/api/score"), {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)}).then(function (r) { return r.json(); }).then(function (d) {
      if (d.error) { res.textContent = d.error; return; }
      var p = d.probability;
      res.innerHTML = 'Delay probability <div class="big' + (p >= 0.55 ? " risk" : "") + '" style="margin-top:4px">' + pct(p) + '</div><div class="rb' + (p >= 0.55 ? " risk" : "") + '" style="margin-top:10px"><div class="t"><i style="width:' + Math.min(100, p * 100) + '%"></i></div></div><div class="path">' + esc(d.path) + '</div>';
    }).catch(function (e) { res.textContent = "Scoring unavailable: " + e.message; });
  }

  document.addEventListener("keydown", function (e) { if (e.key === "Escape") closeDrawer(); });
  $("scrim").onclick = closeDrawer;
  Array.prototype.forEach.call($("switch").querySelectorAll("button"), function (b) {
    b.onclick = function () {
      VIEW = b.getAttribute("data-v");
      Array.prototype.forEach.call($("switch").querySelectorAll("button"), function (x) { x.classList.toggle("on", x === b); });
      closeDrawer(); if (DATA) render();
    };
  });
  var ab = $("agentbtn");
  ab.onclick = function (e) { if (!AGENT_CHAT_URL) { e.preventDefault(); toast("The Cargo Desk agent link is being connected."); } };
  if (AGENT_CHAT_URL) ab.href = AGENT_CHAT_URL;
  load();
})();
