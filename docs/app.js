"use strict";

const STATUS = {
  ok: { label: "신청 가능", cls: "b-free" },
  check: { label: "확인 필요", cls: "b-check" },
  no: { label: "대상 아님", cls: "b-over" },
};
const DEFAULT_PROFILE = {
  age: null, residence: "", marital: "미혼", children: 0, newborn: false, homeless: true, recipient: false,
  householdSize: 1, monthlyIncome: 0, assets: null, carValue: null, parentIncome: null,
  dualIncome: false, onlyEligible: false,
  // 미혼이면서 예비신혼부부 자격으로도 볼 때 (금액은 만원)
  alsoCouple: false, partnerIncome: null, partnerAssets: null, partnerCar: null, partnerHomeless: true,
};
// 이 키들만 GitHub Secret(PROFILE_JSON)에 넣는다
const PROFILE_KEYS = Object.keys(DEFAULT_PROFILE);

const state = {
  rules: null,
  data: { notices: [] },
  profile: loadProfile(),
  filter: loadFilter(),
  applied: loadApplied(),
  month: null,     // 달력에 보이는 달 (YYYY-MM)
  selected: null,  // 달력에서 고른 날 (YYYY-MM-DD)
};

function loadFilter() {
  const def = { status: "eligible", region: "전체" };
  try {
    const { status, region } = JSON.parse(localStorage.getItem("filter") || "{}");
    const f = { ...def, ...(status && { status }), ...(region && { region }) };
    if (!["eligible", "ok", "check", "no", "all"].includes(f.status)) f.status = "eligible"; // 이전 버전 값 정리
    return f;
  } catch { return def; }
}
function saveFilter() { localStorage.setItem("filter", JSON.stringify(state.filter)); }

function loadProfile() {
  try {
    const saved = JSON.parse(localStorage.getItem("profile") || "{}");
    // 이전 버전에 있던 항목(관심 유형·지역 등)은 버린다
    return { ...DEFAULT_PROFILE, ...Object.fromEntries(Object.entries(saved).filter(([k]) => k in DEFAULT_PROFILE)) };
  } catch { return { ...DEFAULT_PROFILE }; }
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

// ---------- 자격 판정 (collector/rules.py의 judge_detail과 같은 순서·규칙) ----------
function matchRule(n) {
  const text = `${n.type || ""} ${n.title || ""}`;
  return state.rules.typeRules.find((r) => r.match.some((w) => text.includes(w))) || state.rules.defaultRule;
}
const num = (v) => (v === null || v === undefined || v === "" || Number.isNaN(Number(v)) ? null : Number(v));

// 결과: { status: "ok" | "check" | "no", reasons: [[kind, text], ...] }
// 미혼인 사람이 예비신혼부부로 신청할 때의 조건: 결혼 후 세대(2인+자녀), 두 사람 소득·자산 합산
function coupleProfile(p) {
  const add = (a, b) => (a === null || b === null ? null : a + b);
  const mine = num(p.monthlyIncome) || 0, partner = num(p.partnerIncome);
  const known = mine > 0 && partner !== null;
  return { ...p, marital: "예비신혼", householdSize: 2 + (num(p.children) || 0),
    monthlyIncome: known ? mine + partner * 10000 : 0, dualIncome: known && partner > 0,
    assets: add(num(p.assets), num(p.partnerAssets)), carValue: add(num(p.carValue), num(p.partnerCar)),
    homeless: p.homeless !== false && p.partnerHomeless !== false, parentIncome: 0, recipient: false };
}

// 미혼 자격으로 판정하고, '예비신혼부부로도 보기'를 켰으면 둘 중 유리한 쪽을 쓴다
// as: "" | "couple"(예비신혼부부 자격으로 판정) | "both"(두 자격 모두 가능)
function judge(n) {
  const p = state.profile, single = judgeOne(n, p);
  if (!p.alsoCouple || p.marital !== "미혼") return { ...single, as: "" };
  const text = `${n.type || ""} ${n.title || ""}`;
  const newlywed = state.rules.targets.some((t) => t.need === "newlywed" && t.match.some((w) => text.includes(w)));
  if (!newlywed && !matchRule(n).couple) return { ...single, as: "" };
  const couple = judgeOne(n, coupleProfile(p));
  const rank = { no: 0, check: 1, ok: 2 };
  if (rank[couple.status] > rank[single.status] || (newlywed && single.status === "no")) return { ...couple, as: "couple" };
  return { ...single, as: couple.status === "no" ? "" : "both" };
}

function judgeOne(n, p) {
  const rules = state.rules, rule = matchRule(n);
  const text = `${n.type || ""} ${n.title || ""}`;
  const reasons = [];
  let status = "ok";
  const fail = (t) => { reasons.push(["no", t]); status = "no"; };
  const warn = (t) => { reasons.push(["check", t]); if (status !== "no") status = "check"; };
  const ok = (t) => reasons.push(["ok", t]);
  const age = num(p.age), income = num(p.monthlyIncome) || 0;
  const size = Math.max(1, Math.min(8, num(p.householdSize) || 1));
  const table = rules.incomeTable.values;

  // 1) 대상 계층
  const targets = rules.targets.filter((t) => t.match.some((w) => text.includes(w)));
  let isYouth = false;
  const filled = age !== null || income > 0; // 내 조건을 아직 입력하지 않았으면 대상 계층은 판정하지 않는다
  if (targets.length) {
    const fits = (need) => {
      if (!filled) return null;
      if (need === "elderly") return age === null ? null : age >= 65;
      if (need === "youth") return age === null ? null : age >= 19 && age <= 39;
      if (need === "newlywed") return ["신혼", "예비신혼"].includes(p.marital) || !!p.newborn;
      if (need === "multichild") return (num(p.children) || 0) >= 2;
      if (need === "recipient") return !!p.recipient;
      return null;
    };
    const results = targets.map((t) => fits(t.need));
    const labels = targets.map((t) => t.label).join("·");
    if (results.some((r) => r === true)) ok(`${labels} 대상: 해당`);
    else if (results.some((r) => r === null)) warn(`${labels} 대상: 내 조건을 입력하면 판정`);
    else fail(`${labels} 대상 공고`);
    isYouth = targets.some((t) => t.need === "youth");
  }

  // 2) 무주택
  if (rule.homeless) { if (p.homeless === false) fail("무주택 세대 요건"); else ok("무주택 요건"); }

  // 3) 소득
  const cat = rule.category;
  if (cat === "free") ok("소득 기준 없음");
  else if (cat === "income") {
    const pct = p.dualIncome && rule.pctDualIncome ? rule.pctDualIncome : rule.pct;
    const pctMax = (p.dualIncome ? rule.pctMaxDual : rule.pctMax) || pct;
    if (income <= 0) warn(`소득 ${pct}% 기준: 소득을 입력하면 판정`);
    else if (income <= (table[String(size)] * pct) / 100) ok(`소득 ${pct}% 이내`);
    else if (income <= (table[String(size)] * pctMax) / 100) warn(`소득 ${pct}% 초과: 넓은 면적(${pctMax}% 이하)만 가능`);
    else fail(`소득 ${pctMax}% 초과`);
    const parent = num(p.parentIncome);
    if (isYouth && income > 0) {
      if (parent === null) warn("청년 공고: 부모 소득 합산 여부 확인");
      else if (income + parent * 10000 > table[String(Math.min(8, size + 2))]) warn("부모 소득 합산 시 100% 초과: 후순위 가능");
    }
  } else warn("자격 조건 공고문 확인");

  // 4) 자산·자동차 (추정 기준이라 초과해도 '확인 필요')
  for (const [key, label, field] of [["asset", "총자산", "assets"], ["car", "자동차가액", "carValue"]]) {
    const limit = rule[key];
    if (!limit) continue;
    const mine = num(p[field]);
    const limitText = key === "asset" ? `약 ${(limit / 10000).toFixed(2)}억` : `약 ${limit.toLocaleString("ko-KR")}만원`;
    if (mine === null) warn(`${label} 기준(${limitText}) 확인`);
    else if (mine > limit) warn(`${label} 기준(${limitText}) 초과 가능`);
    else ok(`${label} 기준 이내`);
  }

  // 5) 거주지
  if (rule.residence && rule.residence === n.region) { // 하남시 등 경기 공고에는 적용하지 않는다
    if (!p.residence) warn(`${rule.residence} 거주 요건 확인`);
    else if (p.residence !== rule.residence) fail(`${rule.residence} 거주자 대상`);
    else ok(`${rule.residence} 거주 요건`);
  }

  // 6) 내 조건에 없는 요건
  if (rule.ask) warn(rule.ask);

  if (!p.monthlyIncome && !p.age) warn("'내 조건'을 입력하면 자동 판정");
  return { status, reasons };
}

// 판정은 내 조건·규칙이 바뀔 때만 다시 한다 (화면을 그릴 때마다 하지 않음)
function judgeAll() {
  for (const n of state.data.notices) {
    const j = judge(n);
    n._st = j.status; n._reasons = j.reasons; n._as = j.as; n._rule = matchRule(n);
  }
}

function filtered() {
  const f = state.filter;
  return state.data.notices.filter((n) => {
    const st = n._st;
    if (f.status === "eligible" && st === "no") return false;
    if (["ok", "check", "no"].includes(f.status) && st !== f.status) return false;
    if (f.region !== "전체" && n.region !== f.region) return false;
    return true;
  });
}

// ---------- 화면 그리기 ----------
function chipRow(el, key, options) {
  el.innerHTML = options.map(([v, label]) =>
    `<button class="chip${state.filter[key] === v ? " on" : ""}" data-key="${key}" data-v="${esc(v)}">${esc(label)}</button>`).join("");
}
function renderFilters() {
  chipRow($("#f-status"), "status", [["eligible", "🔵🟡 신청 가능+확인 필요"], ["ok", "🔵 신청 가능"], ["check", "🟡 확인 필요"], ["no", "대상 아님"], ["all", "전체"]]);
  const p = state.profile;
  const hint = !p.monthlyIncome || p.age === null || p.age === ""
    ? `<p class="banner">'내 조건' 탭에서 나이·소득·자산 등을 입력하면 신청 가능 여부를 자동으로 판정합니다.</p>` : "";
  $("#f-hint")?.remove();
  if (hint) $("#filters").insertAdjacentHTML("beforeend", `<div id="f-hint">${hint}</div>`);
  chipRow($("#f-region"), "region", [["전체", "서울+경기"], ["서울", "서울"], ["경기", "경기"]]);
}

// 판정 근거: 걸리는 것(✕, △)을 먼저, 충족한 것(✓)은 뒤에
function reasonList(reasons) {
  if (!reasons || !reasons.length) return "";
  const icon = { no: "✕", check: "△", ok: "✓" };
  const order = { no: 0, check: 1, ok: 2 };
  const sorted = [...reasons].sort((a, b) => order[a[0]] - order[b[0]]);
  return `<ul class="reasons">${sorted.map(([k, t]) => `<li class="r-${k}">${icon[k]} ${esc(t)}</li>`).join("")}</ul>`;
}

// ---------- 공급 정보 (단지·주택형별 모집인원, 보증금·월세) ----------
const man = (v) => {
  if (!v) return "";
  const m = v / 10000;
  return (m >= 100 ? Math.round(m).toLocaleString("ko-KR") : m.toFixed(1).replace(/\.0$/, "")) + "만";
};
// 단지 이름 맞추기: 공급정보(LH)와 마이홈의 표기가 달라서 '지명 + 첫 숫자'로 비교한다
// 예) "LH수서1" ↔ "수서역세권 A1BL 행복주택", "수원당수 1단지(A-1BL)" ↔ "수원당수 A-1블록 행복주택"
function cxParts(s) {
  const t = String(s || "").replace(/^LH/, "");
  return { place: (t.match(/[가-힣]+/) || [""])[0], num: (t.match(/\d+/) || [null])[0] };
}
function sameComplex(a, b) {
  const x = cxParts(a), y = cxParts(b);
  const [short, long] = x.place.length <= y.place.length ? [x.place, y.place] : [y.place, x.place];
  return short.length >= 2 && long.startsWith(short) && x.num === y.num;
}
const rentText = (r) => [r.deposit && `보증금 ${man(r.deposit)}`, r.rent && `월 ${man(r.rent)}`].filter(Boolean).join(" · ");

const HIDDEN_GROUPS = ["수급자", "고령자", "주거약자", "한부모"];

function supplyFold(n) {
  const s = n.supply, rents = n.rents || [];
  if (!s && !rents.length) return "";
  const used = new Set();
  const rentFor = (name) => {
    const i = rents.findIndex((x, j) => !used.has(j) && sameComplex(name, x.complex));
    if (i < 0) return "";
    used.add(i);
    return `<span class="rent">${rentText(rents[i])} <small>(대표)</small></span>`;
  };
  let body = "", summary = "";

  if (s?.kind === "units") {
    // 수급자·고령자(주거약자)·한부모 대상은 보지 않는다: 계층에서 빼고, 그 계층만 대상인 주택형은 통째로 뺀다
    const complexes = s.complexes.map((c) => ({
      ...c,
      units: c.units.map((u) => ({ ...u, groups: u.groups.filter((g) => !HIDDEN_GROUPS.includes(g)) }))
        .filter((u) => u.groups.length),
    })).filter((c) => c.units.length);
    const total = complexes.reduce((a, c) => a + c.units.reduce((b, u) => b + (u.count || 0), 0), 0);
    summary = `단지 ${complexes.length}곳` + (total ? ` · 이번 모집 ${total.toLocaleString("ko-KR")}세대` : "");
    const hasUnitRent = complexes.some((c) => c.units.some((u) => u.deposit || u.rent));
    // 비어 있는 열(주택형 없음, 대상이 모두 '일반')은 숨겨 표를 좁게
    const showType = complexes.some((c) => c.units.some((u) => u.type));
    const showGroup = complexes.some((c) => c.units.some((u) => u.groups.join() !== "일반"));
    for (const c of complexes) {
      const byGroup = {};
      for (const u of c.units) { const g = u.groups.join("·"); byGroup[g] = (byGroup[g] || 0) + (u.count || 0); }
      body += `<div class="cx">
        <div class="cx-head"><b>${esc(c.name)}</b>${rentFor(c.name)}</div>
        <div class="grp">${Object.entries(byGroup).map(([g, v]) => `<span class="gchip">${esc(g)} <b>${v}</b></span>`).join("")}</div>
        <table class="mini"><tr>${showType ? "<th>주택형</th>" : ""}${showGroup ? "<th>대상</th>" : ""}<th>전용면적</th><th class="num">모집</th>${hasUnitRent ? `<th>보증금 / 월세${s.rentBasis ? ` <small>(${esc(s.rentBasis)})</small>` : ""}</th>` : ""}</tr>
        ${c.units.map((u) => `<tr>${showType ? `<td>${esc(u.type || "-")}</td>` : ""}${showGroup ? `<td>${esc(u.groups.join("·"))}</td>` : ""}
          <td>${u.area ? `${u.area}㎡ <small>(${(u.area / 3.3058).toFixed(1)}평)</small>` : "-"}</td>
          <td class="num">${u.count ?? "-"}</td>${hasUnitRent ? `<td class="nowrap">${u.deposit || u.rent ? `${man(u.deposit) || "-"} / 월 ${man(u.rent) || "-"}` : "공고문 참조"}</td>` : ""}</tr>`).join("")}
        </table></div>`;
    }
  } else if (s?.kind === "areas") {
    const homes = s.rows.reduce((a, r) => a + (r.homes || 0), 0), people = s.rows.reduce((a, r) => a + (r.applicants || 0), 0);
    summary = `지역 ${s.rows.length}곳 · 공급 ${homes}호 · 모집 ${people}명`;
    body += `<table class="mini"><tr><th>지역</th><th class="num">공급호수</th><th class="num">모집인원</th></tr>
      ${s.rows.map((r) => `<tr><td>${esc(r.area)}</td><td class="num">${r.homes ?? "-"}</td><td class="num">${r.applicants ?? "-"}</td></tr>`).join("")}</table>`;
  }

  const rest = rents.filter((_, i) => !used.has(i));
  if (rest.length) {
    if (!summary) summary = `단지 ${rest.length}곳`;
    body += `<div class="cx"><div class="small muted">단지별 대표 보증금·월세</div>
      <table class="mini">${rest.map((r) => `<tr><td>${esc(r.complex)}</td><td>${rentText(r)}</td>
        <td class="num">${r.units ? r.units + "세대" : ""}</td></tr>`).join("")}</table></div>`;
  }
  const note = s?.rentBasis ? `보증금·월세는 공고문 PDF의 ${s.rentBasis} 기준 금액입니다. 신청 전 공고문에서 다시 확인하세요.`
    : rents.length ? "보증금·월세는 마이홈 기준 단지 대표값이며 주택형·계층별로 다릅니다. 정확한 금액은 공고문에서 확인하세요."
    : "보증금·월세는 공고문에서 확인하세요.";
  return `<details class="fold supply"><summary>공급 정보 · ${summary}</summary>${body}<p class="small muted">${note}</p></details>`;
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
    ["접수", n.applyStart ? `${fmt(n.applyStart)} ~ ${fmt(n.applyEnd)}` : n.applyEnd ? `~ ${fmt(n.applyEnd)}` : "일정은 공고문 확인"],
    ["발표", fmt(n.winnerDate)],
    ["공급", n.units ? `${n.units.toLocaleString("ko-KR")}세대` : ""],
  ].filter((r) => r[1]);
  const homepage = safeUrl(n.homepage) !== "#" ? n.homepage : null;
  return `<article class="card notice">
    <div class="head">
      <span class="badge ${st.cls}">${st.label}</span>
      ${n._as ? `<span class="badge b-couple">💍 ${n._as === "couple" ? "예비신혼 자격" : "미혼·예비신혼"}</span>` : ""}
      <span class="tag">${esc(n.kind)} · ${esc(n.region)} · ${esc(n.agency || n.source)}</span>
      ${ddayHtml}
    </div>
    <h2>${esc(n.title)}</h2>
    ${rows.length ? `<dl class="dates">${rows.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join("")}</dl>` : ""}
    ${reasonList(n._reasons)}
    ${supplyFold(n)}
    <details class="fold note">
      <summary>유형 설명·위치</summary>
      <p>${esc(n.type)}${n.address ? " · " + esc(n.address) : ""}${n.status ? " · " + esc(n.status) : ""}</p>
      <p>${esc(n._rule.note)}</p>
    </details>
    <div class="actions">
      <a class="btn primary" href="${esc(safeUrl(n.url))}" target="_blank" rel="noopener">공고문 보기</a>
      ${applyButton(n)}
      ${homepage ? `<a class="btn" href="${esc(homepage)}" target="_blank" rel="noopener">단지 홈페이지</a>` : ""}
      ${n.applyEnd || n.applyStart ? `<button class="btn" data-ics="${esc(n.id)}">📅 일정 저장</button>` : ""}
    </div>
  </article>`;
}

// ---------- 내가 지원한 공고 (이 휴대폰에만 저장) ----------
// { [id]: { id, title, url, region, agency, type, applyStart, applyEnd, winnerDate, appliedAt,
//           result: "" | "당첨" | "예비" | "미당첨", reserveNo, memo, manual, winnerDateEdited } }
function loadApplied() {
  try { return JSON.parse(localStorage.getItem("applied") || "{}"); } catch { return {}; }
}
function saveApplied() { localStorage.setItem("applied", JSON.stringify(state.applied)); }
const SNAPSHOT_FIELDS = ["title", "url", "region", "agency", "type", "applyStart", "applyEnd", "winnerDate"];

function applyButton(n) {
  const on = !!state.applied[n.id];
  return `<button class="btn apply${on ? " on" : ""}" data-apply="${esc(n.id)}">${on ? "⭐ 지원함" : "☆ 지원"}</button>`;
}

function toggleApplied(id) {
  if (state.applied[id]) {
    if (!confirm("지원 목록에서 뺄까요? 기록한 결과와 메모도 함께 지워집니다.")) return;
    delete state.applied[id];
  } else {
    const n = state.data.notices.find((x) => x.id === id);
    if (!n) return;
    state.applied[id] = { id, ...Object.fromEntries(SNAPSHOT_FIELDS.map((k) => [k, n[k] ?? ""])),
      appliedAt: todayStr(), result: "", reserveNo: "", memo: "" };
  }
  saveApplied(); renderViews(); renderApplied();
}

// 공고가 아직 목록에 있으면 날짜·링크를 최신으로 맞춘다 (직접 고친 발표일은 그대로 둔다)
function syncApplied() {
  let changed = false;
  for (const a of Object.values(state.applied)) {
    const n = state.data.notices.find((x) => x.id === a.id);
    if (!n) continue;
    for (const k of SNAPSHOT_FIELDS) {
      if (k === "winnerDate" && a.winnerDateEdited) continue;
      if (n[k] && n[k] !== a[k]) { a[k] = n[k]; changed = true; }
    }
  }
  if (changed) saveApplied();
}

const RESULTS = [["", "발표 전"], ["당첨", "당첨"], ["예비", "예비"], ["미당첨", "미당첨"]];

function appliedCard(a) {
  const d = dday(a.winnerDate);
  const when = !a.winnerDate ? "발표일 미정" : d > 0 ? `발표 D-${d}` : d === 0 ? "오늘 발표" : "발표 완료";
  const badge = a.result ? `<span class="badge res-${esc(a.result)}">${esc(a.result)}${a.result === "예비" && a.reserveNo ? ` ${esc(a.reserveNo)}번` : ""}</span>`
    : `<span class="badge b-check">발표 전</span>`;
  return `<article class="card notice applied" data-applied="${esc(a.id)}">
    <div class="head">${badge}<span class="tag">${esc([a.region, a.agency].filter(Boolean).join(" · ") || (a.manual ? "직접 추가" : ""))}</span>
      <span class="dday${d !== null && d >= 0 && d <= 3 ? " urgent" : ""}">${when}</span></div>
    <h2>${esc(a.title)}</h2>
    <dl class="dates">
      ${a.applyEnd ? `<dt>접수</dt><dd>${a.applyStart ? `${fmt(a.applyStart)} ~ ` : "~ "}${fmt(a.applyEnd)}</dd>` : ""}
      <dt>발표</dt><dd><input type="date" class="inline-date" data-field="winnerDate" value="${esc(a.winnerDate || "")}"></dd>
    </dl>
    <div class="seg">${RESULTS.map(([v, l]) => `<button class="seg-btn${a.result === v ? " on" : ""}" data-result="${v}">${l}</button>`).join("")}</div>
    ${a.result === "예비" ? `<label class="small">예비 번호 <input class="inline-num" type="number" inputmode="numeric" min="1" data-field="reserveNo" value="${esc(a.reserveNo || "")}"></label>` : ""}
    <textarea class="memo" rows="2" data-field="memo" placeholder="메모 (지원한 단지·평형, 서류 제출 여부 등)">${esc(a.memo || "")}</textarea>
    <div class="actions">
      ${safeUrl(a.url) !== "#" ? `<a class="btn primary" href="${esc(a.url)}" target="_blank" rel="noopener">공고문 보기</a>` : ""}
      <button class="btn" data-unapply="${esc(a.id)}">지원 목록에서 빼기</button>
    </div>
  </article>`;
}

function renderApplied() {
  const today = todayStr();
  const all = Object.values(state.applied);
  const waiting = all.filter((a) => !a.result && (!a.winnerDate || a.winnerDate >= today))
    .sort((a, b) => (a.winnerDate || "9999").localeCompare(b.winnerDate || "9999"));
  const done = all.filter((a) => !waiting.includes(a))
    .sort((a, b) => (b.winnerDate || "").localeCompare(a.winnerDate || ""));
  const section = (label, items) => items.length ? `<h3>${label} <span class="muted">${items.length}</span></h3>${items.map(appliedCard).join("")}` : "";
  $("#applied-list").innerHTML = all.length ? section("발표 예정", waiting) + section("발표 완료·결과", done)
    : `<p class="empty">아직 지원한 공고가 없습니다.<br>공고 카드의 ☆ 지원 버튼을 눌러 추가하세요.</p>`;
}

function updateApplied(id, field, value) {
  const a = state.applied[id];
  if (!a) return;
  a[field] = value;
  if (field === "winnerDate") a.winnerDateEdited = true;
  saveApplied();
}

function renderList(list) {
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
    && !/^(서울특별시|경기도|서울시|년|차|일반|제\d+차)$/.test(w));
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
    if (n.winnerDate === date && !state.applied[n.id]) out.push({ n, what: "win" });
  }
  // 내가 지원한 공고의 발표일은 필터와 상관없이, 목록에서 사라진 공고도 항상 보여 준다
  for (const a of Object.values(state.applied)) {
    if (a.winnerDate === date) out.push({ n: a, what: "mywin" });
  }
  const order = { mywin: -1, end: 0, start: 1, period: 2, win: 3 };
  return out.sort((a, b) => order[a.what] - order[b.what]);
}

function renderCal(list = filtered()) {
  const today = todayStr();
  if (!state.month) state.month = today.slice(0, 7);
  if (!state.selected) state.selected = today;
  const [y, m] = state.month.split("-").map(Number);
  $("#cal-title").textContent = `${y}년 ${m}월`;
  const first = new Date(y, m - 1, 1);
  const startDay = new Date(y, m - 1, 1 - first.getDay());
  const weeks = Math.ceil((first.getDay() + new Date(y, m, 0).getDate()) / 7);
  let html = "일월화수목금토".split("").map((d, i) => `<div class="cal-dow${i === 0 ? " sun" : i === 6 ? " sat" : ""}">${d}</div>`).join("");
  for (let i = 0; i < weeks * 7; i++) {
    const d = new Date(startDay); d.setDate(startDay.getDate() + i);
    const ds = ymd(d);
    const evs = eventsOn(ds, list, false);
    const cls = ["cal-cell", d.getMonth() !== m - 1 && "other", ds < today && "past", ds === today && "today",
      ds === state.selected && "sel", d.getDay() === 0 && "sun", d.getDay() === 6 && "sat"].filter(Boolean).join(" ");
    const chips = evs.slice(0, 3).map((e) =>
      `<span class="ev ev-${e.what} st-${e.n._st}">${e.what === "mywin" ? "⭐" : ""}${esc(tinyTitle(e.n.title))}</span>`).join("");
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
  const groups = [["mywin", "⭐ 내가 지원한 공고 · 당첨 발표"], ["end", "접수 마감"], ["start", "접수 시작"], ["period", "접수 중"], ["win", "당첨 발표"]];
  let html = `<div class="day-head">${fmt(date)} <span class="muted small">${rel}</span></div>`;
  if (!evs.length) html += `<p class="empty small">이날 일정이 없습니다.</p>`;
  for (const [key, label] of groups) {
    const items = evs.filter((e) => e.what === key);
    if (!items.length) continue;
    html += `<h3>${label} <span class="muted">${items.length}</span></h3>`
      + items.map((e) => (key === "mywin" ? appliedCard(e.n) : noticeCard(e.n))).join("");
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
  for (const k of ["age", "children", "assets", "carValue", "parentIncome", "partnerIncome", "partnerAssets", "partnerCar"]) f[k].value = p[k] ?? "";
  f.residence.value = p.residence || "";
  f.marital.value = p.marital || "미혼";
  for (const k of ["newborn", "homeless", "recipient", "dualIncome", "onlyEligible", "alsoCouple", "partnerHomeless"]) f[k].checked = !!p[k];
  showCoupleBox();
  const base = state.rules.incomeTable.values[String(p.householdSize)];
  const pcts = [50, 70, 100, 120, 130, 150];
  $("#thresholds").innerHTML = `<table><tr><th>기준</th><th>월소득 상한</th><th></th></tr>${pcts.map((pct) => {
    const limit = (base * pct) / 100;
    const mark = p.monthlyIncome ? (p.monthlyIncome <= limit ? "✓ 이내" : "초과") : "";
    return `<tr><td>${pct}%</td><td class="num">${won(limit)}</td><td>${mark}</td></tr>`;
  }).join("")}</table>`;
  $("#table-label").textContent = state.rules.incomeTable.label;

  // 판정에 쓰는 선택 입력 항목 중 비어 있는 것 안내
  const fields = [["age", "나이"], ["residence", "거주지"], ["monthlyIncome", "가구 월소득"], ["assets", "총자산"],
    ["carValue", "자동차가액"], ["parentIncome", "부모 월소득"],
    ...(p.alsoCouple && p.marital === "미혼" ? [["partnerIncome", "상대방 월소득"], ["partnerAssets", "상대방 총자산"], ["partnerCar", "상대방 자동차가액"]] : [])];
  const missing = fields.filter(([k]) => p[k] === null || p[k] === "" || p[k] === undefined || (k === "monthlyIncome" && !p[k]));
  const done = fields.length - missing.length;
  $("#profile-progress").innerHTML = `
    <div class="progress-head"><b>입력 ${done}/${fields.length}</b>
      <span class="muted small">${missing.length ? "비어 있는 항목은 '확인 필요'로 표시됩니다" : "모든 항목을 입력했습니다"}</span></div>
    <div class="bar"><i style="width:${Math.round((done / fields.length) * 100)}%"></i></div>
    ${missing.length ? `<p class="small muted">빠진 항목: ${missing.map(([, l]) => l).join(", ")}</p>` : ""}`;
}

// 필터에 맞는 공고를 한 번만 골라 목록과 달력에 함께 쓴다
function renderViews() {
  const list = filtered();
  renderFilters(); renderList(list); renderCal(list);
}
function renderAll() {
  judgeAll(); renderViews(); renderProfile(); renderPushProfile();
}

// ---------- 캘린더(.ics) ----------
function downloadIcs(n) {
  const compact = (s) => s.replace(/-/g, "");
  const next = (s) => { const d = new Date(s + "T00:00:00Z"); d.setUTCDate(d.getUTCDate() + 1); return d.toISOString().slice(0, 10); };
  const icsEsc = (s) => String(s || "").replace(/[\\;,]/g, (c) => "\\" + c).replace(/\n/g, "\\n");
  const ev = (date, what) => [
    "BEGIN:VEVENT", `UID:${n.id}-${what}@cheongyak`, `DTSTAMP:${new Date().toISOString().replace(/[-:]/g, "").slice(0, 15)}Z`,
    `DTSTART;VALUE=DATE:${compact(date)}`, `DTEND;VALUE=DATE:${compact(next(date))}`,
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
  $("#profile-json").value = JSON.stringify(Object.fromEntries(PROFILE_KEYS.map((k) => [k, p[k]])));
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
    state.filter[t.dataset.key] = t.dataset.v; saveFilter(); renderViews();
  } else if (t.dataset.apply) {
    toggleApplied(t.dataset.apply);
  } else if (t.dataset.unapply) {
    toggleApplied(t.dataset.unapply);
  } else if (t.dataset.result !== undefined) {
    const id = t.closest("[data-applied]")?.dataset.applied;
    updateApplied(id, "result", t.dataset.result);
    renderApplied(); renderCal();
  } else if (t.id === "btn-add-applied") {
    $("#applied-form").hidden = false; $("#applied-form").noticeTitle.focus();
  } else if (t.id === "btn-cancel-applied") {
    $("#applied-form").hidden = true; $("#applied-form").reset();
  } else if (t.dataset.ics) {
    const n = state.data.notices.find((x) => x.id === t.dataset.ics); if (n) downloadIcs(n);
  } else if (t.classList.contains("copy")) {
    const ta = document.getElementById(t.dataset.target);
    navigator.clipboard?.writeText(ta.value).then(() => (t.textContent = "복사됨"), () => { ta.select(); document.execCommand("copy"); t.textContent = "복사됨"; });
    setTimeout(() => (t.textContent = "복사"), 1500);
  }
});
// 지원 카드의 발표일·예비 번호·메모는 입력을 마치면 바로 저장
document.addEventListener("change", (e) => {
  const el = e.target, card = el.closest("[data-applied]");
  if (!card || !el.dataset.field) return;
  updateApplied(card.dataset.applied, el.dataset.field, el.value.trim());
  if (el.dataset.field === "winnerDate") { renderApplied(); renderCal(); }
});
$("#applied-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const f = e.target;
  const id = "manual-" + Date.now();
  state.applied[id] = { id, title: f.noticeTitle.value.trim(), url: f.url.value.trim(), region: "", agency: "", type: "",
    applyStart: "", applyEnd: f.applyEnd.value, winnerDate: f.winnerDate.value, appliedAt: todayStr(),
    result: "", reserveNo: "", memo: "", manual: true, winnerDateEdited: true };
  saveApplied(); f.reset(); f.hidden = true;
  renderApplied(); renderCal();
});
$("#btn-subscribe").addEventListener("click", subscribe);
$("#btn-test").addEventListener("click", testNotify);
// '예비신혼부부로도 보기'는 미혼일 때만, 상대방 입력칸은 켰을 때만 보인다
function showCoupleBox() {
  const f = $("#profile-form"), single = f.marital.value === "미혼";
  $("#couple-toggle").hidden = !single;
  $("#couple-box").hidden = !single || !f.alsoCouple.checked;
}
$("#profile-form").addEventListener("change", showCoupleBox);
$("#profile-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const f = e.target;
  const optNum = (el) => (el.value === "" ? null : Math.max(0, Number(el.value)));
  saveProfile({
    age: optNum(f.age),
    residence: f.residence.value,
    marital: f.marital.value,
    children: optNum(f.children) || 0,
    newborn: f.newborn.checked,
    homeless: f.homeless.checked,
    recipient: f.recipient.checked,
    householdSize: Number(f.householdSize.value),
    monthlyIncome: Math.max(0, Number(f.monthlyIncomeMan.value || 0)) * 10000,
    assets: optNum(f.assets),
    carValue: optNum(f.carValue),
    parentIncome: optNum(f.parentIncome),
    dualIncome: f.dualIncome.checked,
    alsoCouple: f.alsoCouple.checked,
    partnerIncome: optNum(f.partnerIncome),
    partnerAssets: optNum(f.partnerAssets),
    partnerCar: optNum(f.partnerCar),
    partnerHomeless: f.partnerHomeless.checked,
    onlyEligible: f.onlyEligible.checked,
  });
  renderAll();
  $("#profile-saved").hidden = false;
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
  // 수집에 실패한 출처가 있으면 알린다 (공고가 조용히 빠지지 않도록)
  const failed = Object.entries(state.data.sources || {}).filter(([, v]) => String(v).startsWith("실패")).map(([k]) => k);
  if (failed.length) $("#updated").insertAdjacentHTML("afterend", `<p class="banner">⚠️ ${esc(failed.join("·"))} 서버가 응답하지 않아 이번에는 새 공고를 확인하지 못했습니다. 지난번에 모은 공고는 그대로 보이고, 다음 자동 확인(매일 8시·18시경) 때 다시 시도합니다.</p>`);
  if (state.data.sample) $("#updated").insertAdjacentHTML("afterend", `<p class="banner">예시 데이터입니다. 실제 공고가 아닙니다.</p>`);
  syncApplied();
  renderAll();
  renderApplied();
}
start();
