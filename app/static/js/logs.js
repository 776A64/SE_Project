/**
 * logs.js —— 平台管理员操作日志：多条件筛选、分页、只读表格。
 */

import { get, errorText } from "./api.js";
import {
  qs, el, clear, fmtDateTime, statusMeta, renderState, renderPager,
  roleLabel, toastErr,
} from "./ui.js";

const PAGE_SIZE = 20;
const state = {
  date_from: "", date_to: "", actor_id: "", action: "", object_type: "", page: 1,
  total: 0, items: [], loading: false,
};
const dom = {};

function readUrl() {
  const params = new URLSearchParams(window.location.search);
  state.date_from = params.get("date_from") || "";
  state.date_to = params.get("date_to") || "";
  state.actor_id = params.get("actor_id") || "";
  state.action = params.get("action") || "";
  state.object_type = params.get("object_type") || "";
  const page = Number(params.get("page"));
  state.page = Number.isFinite(page) && page > 0 ? Math.floor(page) : 1;
}

function syncUrl() {
  const params = new URLSearchParams();
  for (const key of ["date_from", "date_to", "actor_id", "action", "object_type"]) {
    if (state[key]) params.set(key, state[key]);
  }
  if (state.page > 1) params.set("page", String(state.page));
  const query = params.toString();
  window.history.replaceState(null, "", `${window.location.pathname}${query ? `?${query}` : ""}`);
}

function fillForm() {
  dom.dateFrom.value = state.date_from;
  dom.dateTo.value = state.date_to;
  dom.actorId.value = state.actor_id;
  dom.actionInput.value = state.action;
  dom.objectInput.value = state.object_type;
}

function actorCell(row) {
  const box = el("div", {});
  box.append(el("div", { class: "strong", text: row.actor_name || (row.actor_id != null ? `用户 #${row.actor_id}` : "系统") }));
  const sub = [row.actor_role ? roleLabel(row.actor_role) : "", row.actor_id != null ? `#${row.actor_id}` : ""].filter(Boolean).join(" · ");
  if (sub) box.append(el("div", { class: "text-xs text-muted", text: sub }));
  return box;
}

function statusChange(row) {
  if (!row.before_status && !row.after_status) return el("span", { class: "text-xs text-muted", text: "—" });
  return el("div", { class: "text-xs" },
    el("span", { class: "text-muted", text: row.before_status || "—" }),
    " → ",
    el("span", { class: "strong", text: row.after_status || "—" }),
  );
}

function renderRows() {
  clear(dom.tbody);
  dom.logCount.textContent = `共 ${state.total} 条`;
  if (!state.items.length) {
    dom.table.classList.add("hidden");
    renderState(dom.logState, {
      kind: "empty",
      title: "没有符合条件的日志",
      desc: "尝试放宽时间范围或清空筛选条件。",
    });
    clear(dom.pager);
    return;
  }

  clear(dom.logState);
  dom.table.classList.remove("hidden");
  for (const row of state.items) {
    const meta = statusMeta("logresult", row.result || "SUCCESS");
    const detail = row.detail ? String(row.detail) : "";
    dom.tbody.append(el("tr", {},
      el("td", { class: "text-xs", text: row.created_at ? fmtDateTime(row.created_at) : "—" }),
      el("td", {}, actorCell(row)),
      el("td", {}, el("code", { class: "text-xs", text: row.action || "—" })),
      el("td", { class: "text-xs" },
        el("div", { text: row.object_type || "—" }),
        row.object_id != null ? el("div", { class: "text-muted", text: `#${row.object_id}` }) : null,
      ),
      el("td", {}, statusChange(row)),
      el("td", {}, el("span", { class: `badge badge-${meta.tone}`, text: meta.label })),
      el("td", {},
        el("div", { class: "text-xs", title: detail, text: detail ? (detail.length > 46 ? `${detail.slice(0, 46)}…` : detail) : "—" }),
        el("div", { class: "text-xs text-muted", text: [row.ip, row.request_id].filter(Boolean).join(" · ") || "" }),
      ),
    ));
  }

  const totalPages = Math.max(1, Math.ceil(state.total / PAGE_SIZE));
  renderPager(dom.pager, {
    page: state.page,
    pageSize: PAGE_SIZE,
    total: state.total,
    onChange: (page) => {
      if (page === state.page) return;
      state.page = page;
      syncUrl();
      load();
      window.scrollTo({ top: 0, behavior: "smooth" });
    },
  });
  if (totalPages <= 1) clear(dom.pager);
}

async function load() {
  if (state.loading) return;
  state.loading = true;
  dom.table.classList.add("hidden");
  renderState(dom.logState, { kind: "loading", title: "正在加载日志…" });
  try {
    const query = {
      date_from: state.date_from || undefined,
      date_to: state.date_to || undefined,
      actor_id: state.actor_id || undefined,
      action: state.action || undefined,
      object_type: state.object_type || undefined,
      page: state.page,
      page_size: PAGE_SIZE,
    };
    const data = await get("/api/logs", query);
    state.items = (data && (data.items || data.logs)) || (Array.isArray(data) ? data : []);
    state.total = Number(data && data.total) || state.items.length;
    if (!state.items.length && state.page > 1) {
      state.page = 1;
      syncUrl();
      state.loading = false;
      return load();
    }
    renderRows();
  } catch (err) {
    dom.table.classList.add("hidden");
    renderState(dom.logState, {
      kind: "error",
      title: "日志加载失败",
      desc: errorText(err),
      actionText: "重新加载",
      onAction: load,
    });
  } finally {
    state.loading = false;
  }
}

function applyForm() {
  state.date_from = dom.dateFrom.value;
  state.date_to = dom.dateTo.value;
  state.actor_id = dom.actorId.value.trim();
  state.action = dom.actionInput.value.trim();
  state.object_type = dom.objectInput.value.trim();
  if (state.date_from && state.date_to && state.date_from > state.date_to) {
    toastErr("开始日期不能晚于结束日期");
    return false;
  }
  state.page = 1;
  syncUrl();
  load();
  return true;
}

function init() {
  Object.assign(dom, {
    form: qs("#logForm"),
    dateFrom: qs("#dateFrom"),
    dateTo: qs("#dateTo"),
    actorId: qs("#actorId"),
    actionInput: qs("#actionInput"),
    objectInput: qs("#objectInput"),
    resetBtn: qs("#resetBtn"),
    refreshBtn: qs("#refreshBtn"),
    logState: qs("#logState"),
    table: qs("#logTable"),
    tbody: qs("#logTbody"),
    logCount: qs("#logCount"),
    pager: qs("#pager"),
  });

  readUrl();
  fillForm();

  dom.form.addEventListener("submit", (event) => {
    event.preventDefault();
    applyForm();
  });
  dom.resetBtn.addEventListener("click", () => {
    dom.form.reset();
    state.date_from = state.date_to = state.actor_id = state.action = state.object_type = "";
    state.page = 1;
    syncUrl();
    load();
  });
  dom.refreshBtn.addEventListener("click", load);

  load();
}

export { init };
document.addEventListener("DOMContentLoaded", init, { once: true });
