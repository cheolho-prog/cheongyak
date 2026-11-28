"use strict";

const STATUS = {
  ok: { label: "신청 가능", cls: "b-ok" },
  free: { label: "소득 무관", cls: "b-free" },
  check: { label: "조건 확인", cls: "b-check" },
  over: { label: "소득 초과", cls: "b-over" },
};
const DEFAULT_PROFILE = { householdSize: 1, monthlyIncome: 0, dualIncome: false, onlyEligible: false, kinds: ["임대", "분양"], regions: ["서울", "경기"] };

const state = {
  rules: null,
  data: { notices: [] },
  profile: loadProfile(),
  filter: loadFilter(),
  month: null,     // 달력에 보이는 달 (YYYY-MM)
  selected: null,  // 달력에서 고른 날 (YYYY-MM-DD)
};

function loadFilter() {
  const def = { status: "eligible", kind: "전체", region: "전체" };
  try { return { ...def, ...JSON.parse(localStorage.getItem("filter") || "{}") }; }
  catch { return def; }
}
function saveFilter() { localStorage.setItem("filter", JSON.stringify(state.filter)); }

function loadProfile() {
  try { return { ...DEFAULT_PROFILE, ...JSON.parse(localStorage.getItem("profile") || "{}") }; }
  catch { return { ...DEFAULT_PROFILE }; }
}
function saveProfile(p) { localStorage.setItem("profile", JSON.stringify(p)); state.profile = p; }

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const safeUrl = (u) => (/^https?:\/\//i.test(u || "") ? u : "#");
const won = (n) => Math.round(n / 10000).toLocaleString("ko-KR") + "만원";

function todayStr() {
  const d = new Date(Date.now() + 9 * 3600 * 1000); // KST
  return d.toISOString().slice(0, 10);
}
function dday(dateStr) {
  if (!dateStr) return null;
  return Math.round((Date.parse(dateStr) - Date.parse(todayStr())) / 86400000);
}
function fmt(dateStr) {
  if (!dateStr) return "";
  const d = new Date(dateStr + "T00:00:00");
  return `${d.getMonth() + 1}/${d.getDate()}(${"일월화수목금토"[d.getDay()]})`;
}

// ---------- 자격 판정 (collector/rules.py와 같은 규칙) ----------
function matchRule(n) {
  for (const text of [n.type || "", (n.type || "") + " " + (n.title || "")]) {
    for (const r of state.rules.typeRules) {
      if (r.match.some((w) => text.includes(w))) return r;
    }
  }
  return state.rules.defaultRule;
}
function judge(n) {
  const rule = n.rule || matchRule(n);
  if (rule.category === "free") return "free";
  const p = state.profile;
  if (rule.category !== "income" || !p.monthlyIncome) return "check";
  const size = Math.max(1, Math.min(8, Number(p.householdSize) || 1));
  const pct = p.dualIncome && rule.pctDualIncome ? rule.pctDualIncome : rule.pct;
  const base = state.rules.incomeTable.values[String(size)];
  if (!pct || !base) return "check";
  return p.monthlyIncome <= (base * pct) / 100 ? "ok" : "over";
}

function filtered() {
  const f = state.filter;
  const p = state.profile;
  return state.data.notices.filter((n) => {
    const st = judge(n);
    n._st = st;
    if (f.status === "eligible" && st !== "ok" && st !== "free") return false;
    if (f.status === "visible" && st === "over") return false;
    if (!["eligible", "visible"].includes(f.status) && st !== f.status) return false;
    if (f.kind !== "전체" && n.kind !== f.kind) return false;
    if (f.kind === "전체" && n.kind !== "기타" && !p.kinds.includes(n.kind)) return false;
    if (f.region !== "전체" && n.region !== f.region) return false;
    if (f.region === "전체" && n.region !== "전국" && !p.regions.includes(n.region)) return false;
    return true;
  });
}

// ---------- 화면 그리기 ----------
function chipRow(el, key, options) {
  el.innerHTML = options.map(([v, label]) =>
    `<button class="chip${state.filter[key] === v ? " on" : ""}" data-key="${key}" data-v="${esc(v)}">${esc(label)}</button>`).join("");
}
function renderFilters() {
  chipRow($("#f-status"), "status", [["eligible", "✓ 내가 신청 가능"], ["visible", "전체"], ["ok", "소득 기준 충족"], ["free", "소득 무관"], ["check", "조건 확인"], ["over", "소득 초과"]]);
  const hint = state.filter.status === "eligible" && !state.profile.monthlyIncome
    ? `<p class="banner">'내 조건' 탭에서 소득을 입력해야 소득 기준 공고를 판정할 수 있습니다. 지금은 소득 무관 공고만 보입니다.</p>` : "";
  $("#f-hint")?.remove();
  if (hint) $("#filters").insertAdjacentHTML("beforeend", `<div id="f-hint">${hint}</div>`);
  chipRow($("#f-kind"), "kind", [["전체", "임대+분양"], ["임대", "임대"], ["분양", "분양"]]);
  chipRow($("#f-region"), "region", [["전체", "서울+경기"], ["서울", "서울"], ["경기", "경기"]]);
}

function noticeCard(n) {
  const st = STATUS[n._st];
  const target = n.applyStart && dday(n.applyStart) > 0 ? n.applyStart : n.applyEnd;
  const d = dday(target);
  let ddayHtml = "";
  if (d !== null) {
    const what = target === n.applyStart ? "접수" : "마감";
    ddayHtml = `<span class="dday${d <= 2 && what === "마감" ? " urgent" : ""}">${what} ${d === 0 ? "D-Day" : "D-" + d}</span>`;
  }
  const rows = [
    ["공고", fmt(n.noticeDate)],
    ["접수", n.applyStart ? `${fmt(n.applyStart)} ~ ${fmt(n.applyEnd)}` : n.applyEnd ? `~ ${fmt(n.applyEnd)}` : ""],
    ["발표", fmt(n.winnerDate)],
  ].filter((r) => r[1]);
  const rule = n.rule || matchRule(n);
  return `<article class="card notice">
    <div class="head">
      <span class="badge ${st.cls}">${st.label}</span>
      <span class="tag">${esc(n.kind)} · ${esc(n.region)} · ${esc(n.agency || n.source)}</span>
      ${ddayHtml}
    </div>
    <h2>${esc(n.title)}</h2>
    <div class="tag">${esc(n.type)}${n.address ? " · " + esc(n.address) : ""}</div>
    ${rows.length ? `<dl class="dates">${rows.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join("")}</dl>` : ""}
    <p class="note">${esc(rule.note)}${n.status ? " · " + esc(n.status) : ""}</p>
    <div class="actions">
      <a class="btn primary" href="${esc(safeUrl(n.url))}" target="_blank" rel="noopener">공고문 보기</a>
      ${n.applyEnd || n.applyStart ? `<button class="btn" data-ics="${esc(n.id)}">캘린더에 추가</button>` : ""}
    </div>
  </article>`;
}

function renderList() {
  const list = filtered();
  $("#list-count").textContent = `${list.length}건`;
  $("#list").innerHTML = list.length ? list.map(noticeCard).join("")
    : `<p class="empty">조건에 맞는 공고가 없습니다.</p>`;
}

// ---------- 달력 ----------
const ymd = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

function shortTitle(t) {
  const s = String(t || "")
    .replace(/\[[^\]]*\]|\([^)]*\)|（[^）]*）/g, " ")
    .replace(/입주자|예비|모집공고|모집|공고|추가|주택|아파트|공공분양|입주자격완화|동호지정/g, " ")
    .replace(/\s+/g, " ").trim();
  return s || t;
}
// 달력 칸에 들어갈 아주 짧은 이름 (첫 단어, 최대 5자)
function tinyTitle(t) {
  const words = shortTitle(t).split(/[\s,·]+/).filter((w) => w.length >= 2 && !/^\d/.test(w)
    && !/^(서울특별시|경기도|서울시|년|차|일반)$/.test(w));
  const first = words[0] || shortTitle(t);
  return first.slice(0, 5);
}

// 그날 걸려 있는 일정: 접수 기간(start~end), 마감일, 발표일
function eventsOn(date, list, withPeriod = true) {
  const out = [];
  for (const n of list) {
    const start = n.applyStart || n.applyEnd;
    if (n.applyEnd && start <= date && date <= n.applyEnd) {
      const what = date === n.applyEnd ? "end" : date === start ? "start" : "period";
      if (withPeriod || what !== "period") out.push({ n, what });
    }
    if (n.winnerDate === date) out.push({ n, what: "win" });
  }
  const order = { end: 0, start: 1, period: 2, win: 3 };
  return out.sort((a, b) => order[a.what] - order[b.what]);
}

function renderCal() {
  const today = todayStr();
  if (!state.month) state.month = today.slice(0, 7);
  if (!state.selected) state.selected = today;
  const [y, m] = state.month.split("-").map(Number);
  $("#cal-title").textContent = `${y}년 ${m}월`;
  const list = filtered();
  const first = new Date(y, m - 1, 1);
  const startDay = new Date(y, m - 1, 1 - first.getDay());
  const weeks = Math.ceil((first.getDay() + new Date(y, m, 0).getDate()) / 7);
  let html = "일월화수목금토".split("").map((d, i) => `<div class="cal-dow${i === 0 ? " sun" : i === 6 ? " sat" : ""}">${d}</div>`).join("");
  for (let i = 0; i < weeks * 7; i++) {
    const d = new Date(startDay); d.setDate(startDay.getDate() + i);
    const ds = ymd(d);
    const evs = eventsOn(ds, list, false);
    const cls = ["cal-cell", d.getMonth() !== m - 1 && "other", ds === today && "today", ds === state.selected && "sel",
      d.getDay() === 0 && "sun", d.getDay() === 6 && "sat"].filter(Boolean).join(" ");
    const chips = evs.slice(0, 3).map((e) =>
      `<span class="ev ev-${e.what} st-${e.n._st}">${esc(tinyTitle(e.n.title))}</span>`).join("");
    const more = evs.length > 3 ? `<span class="ev-more">+${evs.length - 3}</span>` : "";
    html += `<button class="${cls}" data-date="${ds}"><span class="num">${d.getDate()}</span>${chips}${more}</button>`;
  }
  $("#cal-grid").innerHTML = html;
  renderDay(list);
}

function renderDay(list) {
  const date = state.selected;
  const evs = eventsOn(date, list);
  const d = dday(date);
  const rel = d === 0 ? "오늘" : d > 0 ? `D-${d}` : `${-d}일 전`;
  const groups = [["end", "접수 마감"], ["start", "접수 시작"], ["period", "접수 중"], ["win", "당첨 발표"]];
  let html = `<div class="day-head">${fmt(date)} <span class="muted small">${rel}</span></div>`;
  if (!evs.length) html += `<p class="empty small">이날 일정이 없습니다.</p>`;
  for (const [key, label] of groups) {
    const items = evs.filter((e) => e.what === key);
    if (!items.length) continue;
    html += `<h3>${label} <span class="muted">${items.length}</span></h3>` + items.map((e) => noticeCard(e.n)).join("");
  }
  $("#cal-day").innerHTML = html;
}

function moveMonth(delta) {
  const [y, m] = state.month.split("-").map(Number);
  const d = new Date(y, m - 1 + delta, 1);
  state.month = ymd(d).slice(0, 7);
  renderCal();
}

function renderProfile() {
  const p = state.profile, f = $("#profile-form");
  f.householdSize.value = String(p.householdSize);
  f.monthlyIncomeMan.value = p.monthlyIncome ? Math.round(p.monthlyIncome / 10000) : "";
  f.dualIncome.checked = !!p.dualIncome;
  f.onlyEligible.checked = !!p.onlyEligible;
  f.querySelectorAll("[name=kind]").forEach((c) => (c.checked = p.kinds.includes(c.value)));
  f.querySelectorAll("[name=region]").forEach((c) => (c.checked = p.regions.includes(c.value)));
  const base = state.rules.incomeTable.values[String(p.householdSize)];
  const pcts = [50, 70, 100, 120, 130, 150];
  $("#thresholds").innerHTML = `<table><tr><th>기준</th><th>월소득 상한</th><th></th></tr>${pcts.map((pct) => {
    const limit = (base * pct) / 100;
    const mark = p.monthlyIncome ? (p.monthlyIncome <= limit ? "✓ 이내" : "초과") : "";
    return `<tr><td>${pct}%</td><td class="num">${won(limit)}</td><td>${mark}</td></tr>`;
  }).join("")}</table>`;
  $("#table-label").textContent = state.rules.incomeTable.label;
}

function renderAll() {
  renderFilters(); renderList(); renderCal(); renderProfile(); renderPushProfile();
}

// ---------- 캘린더(.ics) ----------
function downloadIcs(n) {
  const ymd = (s) => s.replace(/-/g, "");
  const next = (s) => { const d = new Date(s + "T00:00:00Z"); d.setUTCDate(d.getUTCDate() + 1); return d.toISOString().slice(0, 10); };
  const icsEsc = (s) => String(s || "").replace(/[\\;,]/g, (c) => "\\" + c).replace(/\n/g, "\\n");
  const ev = (date, what) => [
    "BEGIN:VEVENT", `UID:${n.id}-${what}@cheongyak`, `DTSTAMP:${new Date().toISOString().replace(/[-:]/g, "").slice(0, 15)}Z`,
    `DTSTART;VALUE=DATE:${ymd(date)}`, `DTEND;VALUE=DATE:${ymd(next(date))}`,
    `SUMMARY:${icsEsc(`[${what}] ${n.title}`)}`, `URL:${n.url}`, `DESCRIPTION:${icsEsc(n.url)}`,
    "BEGIN:VALARM", "TRIGGER:-PT15H", "ACTION:DISPLAY", `DESCRIPTION:${icsEsc(what)}`, "END:VALARM", "END:VEVENT"];
  const lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//cheongyak-alert//KO"];
  if (n.applyStart) lines.push(...ev(n.applyStart, "접수 시작"));
  if (n.applyEnd && n.applyEnd !== n.applyStart) lines.push(...ev(n.applyEnd, "접수 마감"));
  if (n.winnerDate) lines.push(...ev(n.winnerDate, "당첨 발표"));
  lines.push("END:VCALENDAR");
  const blob = new Blob([lines.join("\r\n")], { type: "text/calendar" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = "청약일정.ics"; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}

// ---------- 푸시 ----------
const isStandalone = () => window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
const isIOS = () => /iPhone|iPad|iPod/.test(navigator.userAgent);

function b64ToUint8(b64) {
  const pad = "=".repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

function renderPushProfile() {
  const p = state.profile;
  $("#profile-json").value = JSON.stringify({ householdSize: p.householdSize, monthlyIncome: p.monthlyIncome, dualIncome: p.dualIncome, onlyEligible: !!p.onlyEligible, kinds: p.kinds, regions: p.regions });
}

async function refreshPushState() {
  const s = $("#push-state"), btn = $("#btn-subscribe");
  $("#install-hint").hidden = !(isIOS() && !isStandalone());
  if (!("serviceWorker" in navigator) || !("PushManager" in window)) {
    s.textContent = isIOS() ? "홈 화면에 추가한 앱에서 열어야 알림을 켤 수 있습니다 (iOS 16.4 이상)." : "이 브라우저는 푸시 알림을 지원하지 않습니다.";
    btn.disabled = true; return;
  }
  if (!window.APP_CONFIG?.vapidPublicKey) { s.textContent = "설정 필요: docs/config.js에 vapidPublicKey가 없습니다."; btn.disabled = true; return; }
  const reg = await navigator.serviceWorker.ready;
  const sub = await reg.pushManager.getSubscription();
  if (sub) {
    s.textContent = "알림이 켜져 있습니다. 아래 값을 GitHub Secrets에 등록했는지 확인하세요.";
    btn.textContent = "구독 정보 다시 보기";
    showSub(sub);
  } else {
    s.textContent = Notification.permission === "denied" ? "알림이 차단되어 있습니다. 설정 → 알림에서 허용하세요." : "알림이 꺼져 있습니다.";
  }
}
function showSub(sub) {
  $("#sub-box").hidden = false;
  $("#sub-json").value = JSON.stringify([sub.toJSON()]);
}
async function subscribe() {
  try {
    const perm = await Notification.requestPermission();
    if (perm !== "granted") { $("#push-state").textContent = "알림 권한이 허용되지 않았습니다."; return; }
    const reg = await navigator.serviceWorker.ready;
    const sub = (await reg.pushManager.getSubscription()) || (await reg.pushManager.subscribe({
      userVisibleOnly: true, applicationServerKey: b64ToUint8(window.APP_CONFIG.vapidPublicKey),
    }));
    showSub(sub);
    $("#push-state").textContent = "알림이 켜졌습니다. 아래 값을 GitHub Secrets에 등록하세요.";
  } catch (e) {
    $("#push-state").textContent = "알림 켜기 실패: " + e.message;
  }
}
async function testNotify() {
  if (Notification.permission !== "granted") { $("#push-state").textContent = "먼저 알림을 켜 주세요."; return; }
  const reg = await navigator.serviceWorker.ready;
  reg.showNotification("청약 알리미", { body: "테스트 알림입니다. 이렇게 새 공고를 알려 드려요.", icon: "icons/icon-192.png" });
}

// ---------- 이벤트 ----------
document.addEventListener("click", (e) => {
  const t = e.target.closest("button");
  if (!t) return;
  if (t.dataset.view) {
    document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("active", b === t));
    document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === "view-" + t.dataset.view));
    $("#filters").hidden = !["cal", "list"].includes(t.dataset.view);
    window.scrollTo(0, 0);
    if (t.dataset.view === "push") refreshPushState();
  } else if (t.dataset.date) {
    state.selected = t.dataset.date;
    if (t.dataset.date.slice(0, 7) !== state.month) state.month = t.dataset.date.slice(0, 7);
    renderCal();
    $("#cal-day").scrollIntoView({ behavior: "smooth", block: "start" });
  } else if (t.id === "cal-prev") { moveMonth(-1);
  } else if (t.id === "cal-next") { moveMonth(1);
  } else if (t.id === "cal-today") {
    state.selected = todayStr(); state.month = state.selected.slice(0, 7); renderCal();
  } else if (t.dataset.key) {
    state.filter[t.dataset.key] = t.dataset.v; saveFilter(); renderFilters(); renderList(); renderCal();
  } else if (t.dataset.ics) {
    const n = state.data.notices.find((x) => x.id === t.dataset.ics); if (n) downloadIcs(n);
  } else if (t.classList.contains("copy")) {
    const ta = document.getElementById(t.dataset.target);
    navigator.clipboard?.writeText(ta.value).then(() => (t.textContent = "복사됨"), () => { ta.select(); document.execCommand("copy"); t.textContent = "복사됨"; });
    setTimeout(() => (t.textContent = "복사"), 1500);
  }
});
$("#btn-subscribe").addEventListener("click", subscribe);
$("#btn-test").addEventListener("click", testNotify);
$("#profile-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const f = e.target;
  const kinds = [...f.querySelectorAll("[name=kind]:checked")].map((c) => c.value);
  const regions = [...f.querySelectorAll("[name=region]:checked")].map((c) => c.value);
  saveProfile({
    householdSize: Number(f.householdSize.value),
    monthlyIncome: Math.max(0, Number(f.monthlyIncomeMan.value || 0)) * 10000,
    dualIncome: f.dualIncome.checked,
    onlyEligible: f.onlyEligible.checked,
    kinds: kinds.length ? kinds : ["임대", "분양"],
    regions: regions.length ? regions : ["서울", "경기"],
  });
  renderAll();
  f.querySelector("button[type=submit]").textContent = "저장됨";
  setTimeout(() => (f.querySelector("button[type=submit]").textContent = "저장"), 1500);
});

// ---------- 시작 ----------
async function start() {
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
  try {
    state.rules = await (await fetch("rules.json", { cache: "no-cache" })).json();
  } catch { $("#updated").textContent = "규칙 파일을 불러오지 못했습니다."; return; }
  try {
    const res = await fetch("data/notices.json", { cache: "no-cache" });
    if (res.ok) state.data = await res.json();
  } catch { /* 첫 수집 전 */ }
  const up = state.data.updatedAt;
  $("#updated").textContent = up ? `업데이트 ${up.slice(0, 16).replace("T", " ")} · 총 ${state.data.notices.length}건` : "아직 수집된 공고가 없습니다 (첫 자동 실행 후 표시).";
  if (state.data.sample) $("#updated").insertAdjacentHTML("afterend", `<p class="banner">예시 데이터입니다. 실제 공고가 아닙니다.</p>`);
  renderAll();
}
start();
