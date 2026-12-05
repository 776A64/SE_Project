/**
 * stats.js —— 组织者活动统计：指标卡、场次分布、票种明细、报名名单、CSV 导出。
 * 后端返回结构在字段命名上有多种可能，这里做一次宽松归一化。
 */

import { get, errorText } from "./api.js";
import {
  qs, el, clear, fmtMoney, fmtDateTime, statusMeta, renderState, toastErr,
} from "./ui.js";

const state = {
  eventId: null,
  event: null,
  sessions: [],
  types: [],
  registrations: [],
  totals: {},
  keyword: "",
  status: "",
  loading: false,
};
const dom = {};

function numberOr(...values) {
  for (const value of values) {
    if (value === null || value === undefined || value === "") continue;
    const num = Number(value);
    if (Number.isFinite(num)) return num;
  }
  return null;
}

function statusOf(reg) {
  return String(reg.status || reg.registration_status || "").toUpperCase();
}

function regName(reg) {
  return reg.display_name || reg.user_name || reg.username || reg.buyer_name || reg.attendee || "—";
}

function typeLabel(row) {
  return row.ticket_type_name || row.type_name || row.name || "—";
}

function normalize(data) {
  const event = data.event || (data.title ? data : {});
  const sessions = data.sessions || event.sessions || [];
  const types = data.ticket_types || data.ticketTypes || data.by_ticket_type
    || sessions.flatMap((session) => (session.ticket_types || []).map((type) => ({
      ...type, session_id: type.session_id ?? session.id, session_name: session.name,
    })));
  const registrations = data.registrations || data.attendees || data.roster || data.items || [];
  const totals = data.totals || data.summary || data.metrics || data.stats || {};

  const confirmed = registrations.filter((reg) => ["CONFIRMED", "CHECKED_IN"].includes(statusOf(reg))).length;
  const checked = registrations.filter((reg) => statusOf(reg) === "CHECKED_IN").length;
  const pending = registrations.filter((reg) => statusOf(reg) === "PENDING").length;
  const quota = types.reduce((sum, type) => sum + (numberOr(type.quota) || 0), 0);
  const reserved = types.reduce((sum, type) => sum + (numberOr(type.reserved, type.sold, type.confirmed) || 0), 0);

  return {
    event,
    sessions,
    types,
    registrations,
    totals: {
      registrations: numberOr(totals.registrations, totals.registration_count, totals.total, registrations.length) ?? 0,
      confirmed: numberOr(totals.confirmed, totals.confirmed_count, confirmed) ?? 0,
      checked: numberOr(totals.checked_in, totals.checked_in_count, checked) ?? 0,
      pending: numberOr(totals.pending, totals.pending_count, pending) ?? 0,
      quota: numberOr(totals.quota, totals.quota_count, quota) ?? 0,
      reserved: numberOr(totals.reserved, totals.sold, reserved) ?? 0,
      waitlist: numberOr(totals.waitlist, totals.waitlist_count, 0) ?? 0,
    },
  };
}

function renderMetrics() {
  const { totals } = state;
  const rate = totals.registrations ? Math.round((totals.confirmed / totals.registrations) * 100) : 0;
  const cards = [
    { k: "报名总数", v: totals.registrations, accent: true },
    { k: "已确认", v: totals.confirmed },
    { k: "已核验", v: totals.checked },
    { k: "名额总数", v: totals.quota },
    { k: "候补中", v: totals.waitlist },
    { k: "确认率", v: `${rate}%`, small: `${totals.confirmed}/${totals.registrations}` },
  ];
  clear(dom.metricGrid);
  for (const card of cards) {
    dom.metricGrid.append(el("div", { class: `metric-card${card.accent ? " accent" : ""}` },
      el("div", { class: "k", text: card.k }),
      el("div", { class: "v" }, String(card.v), card.small ? el("small", { text: ` ${card.small}` }) : null),
    ));
  }
}

function renderSessionChart() {
  clear(dom.sessionChart);
  const rows = state.sessions.filter((session) => session);
  if (!rows.length) {
    dom.sessionChart.append(el("p", { class: "text-sm text-muted mb-0", text: "暂无可统计的场次。" }));
    return;
  }
  for (const session of rows) {
    const quota = numberOr(session.quota) || 0;
    const confirmed = numberOr(session.confirmed_count, session.confirmed, session.registration_count) || 0;
    const percent = quota > 0 ? Math.min(100, Math.round((confirmed / quota) * 100)) : 0;
    dom.sessionChart.append(el("div", { class: "bar-row mb-12" },
      el("span", { class: "bar-label", title: session.name || "", text: session.name || "未命名场次" }),
      el("div", { class: "bar-track" },
        el("div", { class: "bar-fill", style: `width:${percent}%` }),
      ),
      el("span", { class: "bar-value", text: quota ? `${confirmed}/${quota}` : String(confirmed) }),
    ));
  }
}

function renderTypes() {
  clear(dom.typeTbody);
  if (!state.types.length) {
    dom.typeTbody.append(el("tr", {}, el("td", { colspan: "8", class: "table-empty", text: "暂无票种数据。" })));
    dom.typeSummary.textContent = "";
    return;
  }
  dom.typeSummary.textContent = `共 ${state.types.length} 个票种`;
  for (const type of state.types) {
    const quota = numberOr(type.quota) || 0;
    const reserved = numberOr(type.reserved, type.sold) || 0;
    const confirmed = numberOr(type.confirmed_count, type.confirmed) || 0;
    const checked = numberOr(type.checked_in_count, type.checked_in) || 0;
    const percent = quota > 0 ? Math.min(100, Math.round((reserved / quota) * 100)) : 0;
    const fillClass = percent >= 100 ? " danger" : percent >= 80 ? " warn" : "";

    dom.typeTbody.append(el("tr", {},
      el("td", { text: type.session_name || "—" }),
      el("td", {}, el("div", { class: "strong", text: typeLabel(type) })),
      el("td", { class: "num", text: fmtMoney(type.price_cents) }),
      el("td", { class: "num", text: String(quota) }),
      el("td", { class: "num", text: String(reserved) }),
      el("td", { class: "num", text: String(confirmed) }),
      el("td", { class: "num", text: String(checked) }),
      el("td", {},
        el("div", { class: "row", style: "gap:8px;align-items:center" },
          el("div", { class: "progress-track", style: "flex:1;min-width:70px" },
            el("div", { class: `progress-fill${fillClass}`, style: `width:${percent}%` }),
          ),
          el("span", { class: "text-xs text-muted", text: `${percent}%` }),
        ),
      ),
    ));
  }
}

function visibleRegistrations() {
  const keyword = state.keyword.trim().toLowerCase();
  return state.registrations.filter((reg) => {
    if (state.status && statusOf(reg) !== state.status) return false;
    if (!keyword) return true;
    return [regName(reg), reg.username, reg.ticket_no, typeLabel(reg)]
      .filter(Boolean).join(" ").toLowerCase().includes(keyword);
  });
}

function renderRoster() {
  const items = visibleRegistrations();
  clear(dom.rosterTbody);
  dom.rosterEmpty.classList.toggle("hidden", items.length > 0);
  dom.rosterCount.textContent = `共 ${items.length} 条` + (state.registrations.length !== items.length ? ` / ${state.registrations.length}` : "");

  for (const reg of items) {
    const status = statusOf(reg);
    const meta = statusMeta("registration", status);
    const confirmedAt = reg.confirmed_at || reg.checked_in_at || reg.checked_at;
    dom.rosterTbody.append(el("tr", {},
      el("td", {},
        el("div", { class: "strong", text: regName(reg) }),
        el("div", { class: "text-xs text-muted", text: reg.username || reg.phone || "" }),
      ),
      el("td", { class: "text-xs", text: reg.session_name || "—" }),
      el("td", { class: "text-xs", text: typeLabel(reg) }),
      el("td", {}, el("span", { class: `badge badge-${meta.tone}`, text: meta.label })),
      el("td", { class: "text-xs", text: reg.ticket_no || "—" }),
      el("td", { class: "text-xs text-muted", text: reg.created_at ? fmtDateTime(reg.created_at) : "—" }),
      el("td", { class: "text-xs text-muted", text: confirmedAt ? fmtDateTime(confirmedAt) : "—" }),
    ));
  }
}

function renderAll() {
  const title = state.event.title ? `${state.event.title} · 统计` : "活动统计";
  dom.statsTitle.textContent = title;
  document.title = `${title} · 拾光现场`;
  if (state.event.status) {
    dom.statsSub.textContent = `状态：${statusMeta("event", state.event.status).label} · ${state.event.city || ""} ${state.event.venue || ""}`.trim();
  }
  renderMetrics();
  renderSessionChart();
  renderTypes();
  renderRoster();
}

async function load() {
  if (state.loading) return;
  state.loading = true;
  dom.statsRoot.classList.add("hidden");
  renderState(dom.statsState, { kind: "loading", title: "正在统计…" });
  try {
    const data = await get(`/api/events/${encodeURIComponent(state.eventId)}/stats`);
    Object.assign(state, normalize(data || {}));
    clear(dom.statsState);
    dom.statsRoot.classList.remove("hidden");
    renderAll();
  } catch (err) {
    renderState(dom.statsState, {
      kind: "error",
      title: "统计数据加载失败",
      desc: errorText(err),
      actionText: "重新加载",
      onAction: load,
    });
  } finally {
    state.loading = false;
  }
}

function init() {
  Object.assign(dom, {
    statsTitle: qs("#statsTitle"),
    statsSub: qs("#statsSub"),
    statsState: qs("#statsState"),
    statsRoot: qs("#statsRoot"),
    metricGrid: qs("#metricGrid"),
    sessionChart: qs("#sessionChart"),
    typeSummary: qs("#typeSummary"),
    typeTbody: qs("#typeTbody"),
    rosterCount: qs("#rosterCount"),
    rosterSearch: qs("#rosterSearch"),
    rosterStatus: qs("#rosterStatus"),
    rosterTbody: qs("#rosterTbody"),
    rosterEmpty: qs("#rosterEmpty"),
    exportBtn: qs("#exportBtn"),
    refreshBtn: qs("#refreshBtn"),
  });

  const match = window.location.pathname.match(/\/organizer\/events\/(\d+)\/stats\/?$/);
  state.eventId = match ? Number(match[1]) : null;
  if (state.eventId == null) {
    renderState(dom.statsState, { kind: "error", title: "缺少活动编号", desc: "请从活动管理页进入统计。" });
    return;
  }

  dom.refreshBtn.addEventListener("click", load);
  dom.rosterSearch.addEventListener("input", () => {
    state.keyword = dom.rosterSearch.value;
    renderRoster();
  });
  dom.rosterStatus.addEventListener("change", () => {
    state.status = dom.rosterStatus.value;
    renderRoster();
  });
  dom.exportBtn.addEventListener("click", () => {
    try {
      window.location.assign(`/api/events/${encodeURIComponent(state.eventId)}/export.csv`);
    } catch (err) {
      toastErr("导出失败，请稍后重试");
    }
  });

  load();
}

export { init };
document.addEventListener("DOMContentLoaded", init, { once: true });
