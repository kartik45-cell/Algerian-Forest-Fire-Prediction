/* FireCast front-end */
const KEYS = ["Temperature","RH","Ws","Rain","FFMC","DMC","ISI"];
const state = { Classes: 0, Region: 0 };
let charts = {}, lastResult = null, batchFileObj = null;
let history = [];
try { history = JSON.parse(localStorage.getItem("fc_history") || "[]"); } catch (e) { history = []; }
let chat = [{ role: "assistant", content: "Namaste! 👋 Main **FireBot** hoon. Type *hi* to see what I can do." }];

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

function toast(msg) {
  const t = $("#toast"); t.textContent = msg; t.classList.add("show");
  setTimeout(() => t.classList.remove("show"), 1800);
}
function inputs() {
  const o = {};
  KEYS.forEach(k => o[k] = parseFloat($("#in_" + k).value));
  o.Classes = state.Classes; o.Region = state.Region;
  return o;
}
function setInputs(v) {
  KEYS.forEach(k => { if (v[k] !== undefined) { $("#in_" + k).value = v[k]; $("#out_" + k).textContent = +v[k]; } });
  ["Classes", "Region"].forEach(k => { if (v[k] !== undefined) setSeg(k, +v[k]); });
  refresh();
}
function setSeg(k, v) {
  state[k] = v;
  $$("#seg_" + k + " button").forEach(b => b.classList.toggle("active", +b.dataset.v === v));
}
async function post(url, body) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || "Request failed");
  return j;
}
async function download(url, body, fallbackName) {
  try {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || "Download failed");
    const blob = await r.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = fallbackName; a.click();
    URL.revokeObjectURL(a.href);
  } catch (e) { toast("⚠️ " + e.message); }
}
function esc(s) { return String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
function md(s) {   // tiny, safe markdown
  let h = esc(s)
    .replace(/^### (.*)$/gm, "<h3>$1</h3>")
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
    .replace(/\*(.+?)\*/g, "<i>$1</i>")
    .replace(/(^|\n)- (.*)/g, "$1<li>$2</li>");
  h = h.replace(/(<li>.*<\/li>)+/gs, m => "<ul>" + m + "</ul>");
  return h.replace(/\n/g, "<br>").replace(/<\/(h3|ul)><br>/g, "</$1>").replace(/<br><(h3|ul)>/g, "<$1>");
}

/* ---------------- predict ---------------- */
let timer;
function refresh() { clearTimeout(timer); timer = setTimeout(doPredict, 120); }
async function doPredict() {
  try {
    const r = await post("/api/predict", inputs());
    lastResult = r;
    const arc = $("#gaugeArc");
    const frac = Math.min(r.fwi / 35, 1);
    arc.style.strokeDashoffset = 283 * (1 - frac);
    arc.style.stroke = r.colour;
    $("#gaugeVal").textContent = r.fwi.toFixed(1);
    const b = $("#badge"); b.textContent = r.level + " RISK"; b.style.background = r.colour;
    $("#advice").innerHTML = r.advice.map(a => `<li>${esc(a)}</li>`).join("");
    drawContrib(r.contributions);
    if ($("#tab-whatif").classList.contains("active")) loadWhatIf();
  } catch (e) { toast("⚠️ " + e.message); }
}
function drawContrib(c) {
  c = [...c].sort((a, b) => a.impact - b.impact);
  const cfg = {
    type: "bar",
    data: { labels: c.map(x => x.feature), datasets: [{ data: c.map(x => x.impact), backgroundColor: c.map(x => x.impact >= 0 ? "#d6322b" : "#2e9e5b") }] },
    options: { indexAxis: "y", plugins: { legend: { display: false } }, animation: { duration: 300 } }
  };
  if (charts.contrib) { charts.contrib.data = cfg.data; charts.contrib.update(); }
  else charts.contrib = new Chart($("#contribChart"), cfg);
}

/* ---------------- what-if ---------------- */
async function loadWhatIf() {
  try {
    const feat = $("#whatifFeat").value;
    const r = await post("/api/whatif", { feature: feat, inputs: inputs() });
    const data = {
      labels: r.xs,
      datasets: [
        { label: "Predicted FWI", data: r.ys, borderColor: "#ea580c", pointRadius: 0, tension: .25, borderWidth: 3 },
        { label: "Your value", data: r.xs.map(x => Math.abs(x - r.current_x) < (r.xs[1] - r.xs[0]) / 2 ? r.current_y : null), pointRadius: 8, pointBackgroundColor: "#000", showLine: false }
      ]
    };
    if (charts.whatif) { charts.whatif.data = data; charts.whatif.options.scales.x.title.text = feat + " " + r.unit; charts.whatif.update(); }
    else charts.whatif = new Chart($("#whatifChart"), { type: "line", data, options: { scales: { x: { title: { display: true, text: feat + " " + r.unit } }, y: { title: { display: true, text: "FWI" } } } } });
    const c = await post("/api/compare", { a: $("#cmpA").value, b: $("#cmpB").value });
    const diff = (c.b.fwi - c.a.fwi).toFixed(2);
    $("#cmpOut").innerHTML = [c.a, c.b].map((x, i) => `<div class="stat"><span>${esc(x.name)}</span><b style="color:${x.colour}">${x.fwi}</b><span>${x.level}${i ? " • " + (diff >= 0 ? "+" : "") + diff + " vs A" : ""}</span></div>`).join("");
  } catch (e) { toast("⚠️ " + e.message); }
}

/* ---------------- batch ---------------- */
async function runBatch(download = false) {
  const f = $("#batchFile").files[0];
  if (!f) { toast("Choose a CSV first"); return; }
  const fd = new FormData(); fd.append("file", f); if (download) fd.append("download", "1");
  const r = await fetch("/api/batch", { method: "POST", body: fd });
  if (download) {
    if (!r.ok) return toast("⚠️ Download failed");
    const a = document.createElement("a"); a.href = URL.createObjectURL(await r.blob()); a.download = "batch_predictions.csv"; a.click(); return;
  }
  const j = await r.json();
  if (!r.ok) { $("#batchMsg").textContent = "⚠️ " + j.error; $("#batchResult").hidden = true; return; }
  $("#batchMsg").textContent = "";
  $("#batchResult").hidden = false;
  $("#batchStats").innerHTML = `<div class="stat"><b>${j.total}</b><span>Rows</span></div><div class="stat"><b>${j.avg}</b><span>Avg FWI</span></div>` +
    Object.entries(j.counts).map(([k, v]) => `<div class="stat"><b>${v}</b><span>${k}</span></div>`).join("");
  $("#batchTable").innerHTML = "<tr>" + j.columns.map(c => `<th>${esc(c)}</th>`).join("") + "</tr>" +
    j.rows.map(r => "<tr>" + j.columns.map(c => `<td>${esc(r[c])}</td>`).join("") + "</tr>").join("");
}

/* ---------------- chat ---------------- */
function renderChat() {
  const log = $("#chatLog");
  log.innerHTML = chat.map((m, i) => `<div class="msg ${m.role === "user" ? "user" : "bot"}">${md(m.content)}${m.apply ? `<br><button data-apply="${i}">Apply to sliders</button>` : ""}</div>`).join("");
  log.scrollTop = log.scrollHeight;
}
async function sendChat(text) {
  text = (text || $("#chatInput").value).trim();
  if (!text) return;
  $("#chatInput").value = "";
  chat.push({ role: "user", content: text }); renderChat();
  try {
    const r = await post("/api/chat", { message: text, inputs: inputs() });
    chat.push({ role: "assistant", content: r.reply, apply: r.apply });
  } catch (e) { chat.push({ role: "assistant", content: "⚠️ " + e.message }); }
  renderChat();
}

/* ---------------- data ---------------- */
async function loadData() {
  try {
    const feat = $("#dataFeat").value;
    const d = await (await fetch("/api/data?feature=" + feat)).json();
    if (d.error) { $("#dataStats").innerHTML = `<div class="stat">${d.error}</div>`; return; }
    $("#dataStats").innerHTML = [["rows", "Days"], ["avg", "Avg FWI"], ["max", "Max FWI"], ["fire_days", "Fire days"]].map(([k, l]) => `<div class="stat"><b>${d.stats[k]}</b><span>${l}</span></div>`).join("");
    const sc = { datasets: [
      { label: "Fire", data: d.scatter.filter(p => p.fire).map(p => ({ x: p.x, y: p.y })), backgroundColor: "rgba(214,50,43,.6)" },
      { label: "No fire", data: d.scatter.filter(p => !p.fire).map(p => ({ x: p.x, y: p.y })), backgroundColor: "rgba(46,158,91,.6)" }] };
    if (charts.scatter) { charts.scatter.data = sc; charts.scatter.update(); }
    else charts.scatter = new Chart($("#scatterChart"), { type: "scatter", data: sc, options: { scales: { y: { title: { display: true, text: "FWI" } } } } });
    const mo = { labels: d.monthly.labels, datasets: [{ data: d.monthly.values, backgroundColor: "#ea580c" }] };
    if (charts.month) { charts.month.data = mo; charts.month.update(); }
    else charts.month = new Chart($("#monthChart"), { type: "bar", data: mo, options: { plugins: { legend: { display: false } } } });
    const cols = d.corr.cols;
    const col = v => { const a = Math.abs(v); return v >= 0 ? `rgba(234,88,12,${a})` : `rgba(37,99,235,${a})`; };
    $("#heatmap").innerHTML = `<table class="heat"><tr><th></th>${cols.map(c => `<th>${c}</th>`).join("")}</tr>` +
      d.corr.values.map((row, i) => `<tr><th>${cols[i]}</th>${row.map(v => `<td style="background:${col(v)}">${v}</td>`).join("")}</tr>`).join("") + "</table>";
  } catch (e) { toast("⚠️ Could not load data"); }
}

/* ---------------- history ---------------- */
function saveHistory() { try { localStorage.setItem("fc_history", JSON.stringify(history)); } catch (e) {} }
function renderHistory() {
  const has = history.length > 0;
  $("#histEmpty").hidden = has; $("#histActions").hidden = !has;
  if (!has) { $("#histTable").innerHTML = ""; return; }
  const cols = Object.keys(history[0]);
  $("#histTable").innerHTML = "<tr>" + cols.map(c => `<th>${c}</th>`).join("") + "</tr>" +
    history.map(r => "<tr>" + cols.map(c => `<td>${esc(r[c])}</td>`).join("") + "</tr>").join("");
}

/* ---------------- wire-up ---------------- */
document.addEventListener("DOMContentLoaded", () => {
  KEYS.forEach(k => $("#in_" + k).addEventListener("input", e => { $("#out_" + k).textContent = e.target.value; $("#preset").value = ""; refresh(); }));
  ["Classes", "Region"].forEach(k => $$("#seg_" + k + " button").forEach(b => b.addEventListener("click", () => { setSeg(k, +b.dataset.v); refresh(); })));

  $("#preset").addEventListener("change", e => {
    if (!e.target.value) return;
    setInputs(window.PRESETS[e.target.value]);
  });
  $("#randomBtn").addEventListener("click", async () => {
    const r = await fetch("/api/random"); const j = await r.json();
    if (!r.ok) return toast("⚠️ " + j.error);
    setInputs(j); toast("🎲 Loaded a random day from the dataset");
  });
  $("#themeBtn").addEventListener("click", () => {
    const d = document.documentElement.dataset.theme === "dark";
    document.documentElement.dataset.theme = d ? "" : "dark"; $("#themeBtn").textContent = d ? "🌙" : "☀️";
  });

  $$(".tab").forEach(t => t.addEventListener("click", () => {
    $$(".tab").forEach(x => x.classList.toggle("active", x === t));
    $$(".panel").forEach(p => p.classList.toggle("active", p.id === "tab-" + t.dataset.tab));
    if (t.dataset.tab === "whatif") loadWhatIf();
    if (t.dataset.tab === "data") loadData();
    if (t.dataset.tab === "history") renderHistory();
  }));

  $("#saveBtn").addEventListener("click", () => {
    if (!lastResult) return;
    history.push({ Time: new Date().toLocaleTimeString(), ...inputs(), FWI: lastResult.fwi, Risk: lastResult.level });
    saveHistory(); toast("✅ Saved to history");
  });
  $("#dlReport").addEventListener("click", () => download("/api/download/report", inputs(), "fwi_report.txt"));
  $("#dlResult").addEventListener("click", () => download("/api/download/result", inputs(), "fwi_prediction.csv"));
  $$("#histActions [data-fmt]").forEach(b => b.addEventListener("click", () => download("/api/download/history/" + b.dataset.fmt, history, "fwi_history." + b.dataset.fmt)));
  $("#histClear").addEventListener("click", () => { history = []; saveHistory(); renderHistory(); });

  $("#whatifFeat").addEventListener("change", loadWhatIf);
  $("#cmpA").addEventListener("change", loadWhatIf); $("#cmpB").addEventListener("change", loadWhatIf);
  $("#dataFeat").addEventListener("change", loadData);

  $("#batchRun").addEventListener("click", () => runBatch(false));
  $("#batchDl").addEventListener("click", () => runBatch(true));

  $("#chatSend").addEventListener("click", () => sendChat());
  $("#chatInput").addEventListener("keydown", e => { if (e.key === "Enter") sendChat(); });
  $$(".chip").forEach(c => c.addEventListener("click", () => sendChat(c.textContent)));
  $("#chatLog").addEventListener("click", e => {
    const i = e.target.dataset.apply;
    if (i !== undefined) { setInputs(chat[i].apply); toast("Applied to sliders"); }
  });
  $("#chatDl").addEventListener("click", () => download("/api/download/chat", chat.map(({ role, content }) => ({ role, content })), "firebot_chat.txt"));

  renderChat(); doPredict();
});
