/**
 * org_events.js —— 组织者活动管理：状态筛选、搜索、表格操作（提交/撤回/取消）。
 */

import { get, post, errorText } from "./api.js";
import {
  qs, el, clear, debounce, fmtMoney, fmtDateTime, statusMeta, renderState,
  toastOk, toastErr, confirmDialog, promptDialog, setBusy, normalizeEvent,
} from "./ui.js";

const FILTERS = [
  { key: "ALL", label: "全部" },
  { key: "DRAFT", label: "草稿" },
  { key: "PENDING_REVIEW", label: "待审核" },
  { key: "PUBLISHED", label: "已发布" },
  { key: "REJECTED", label: "已驳回" },
  { key: "CANCELLED", label: "已取消" },
  { key: "FINISHED", label: "已结束" },
];

const state = { items: [], filter: "ALL", keyword: "", loading: false };
const dom = {};

function readFilter() {
  const key = (new URLSearchParams(window.location.search).get("status") || "ALL").toUpperCase();
  state.filter = FILTERS.some((f) => f.key === key) ? key : "ALL";
}

function syncFilter() {
  const params = new URLSearchParams(window.location.search);
  if (state.filter === "ALL") params.delete("status");
  else params.set("status", state.filter);
  const query = params.toString();
  window.history.replaceState(null, "", `${window.location.pathname}${query ? `?${query}` : ""}`);
}

function badgeNode(status) {
  const meta = statusMeta("event", status);
  return el("span", { class: `badge badge-${meta.tone}`, text: meta.label });
}

function countMetrics() {
  const counts = { ALL: state.items.length, PUBLISHED: 0, PENDING_REVIEW: 0, DRAFT: 0 };
  for (const event of state.items) {
    if (event.status === "PUBLISHED") counts.PUBLISHED += 1;
    if (event.status === "PENDING_REVIEW") counts.PENDING_REVIEW += 1;
    if (["DRAFT", "REJECTED", "CANCELLED", "FINISHED"].includes(event.status)) counts.DRAFT += 1;
  }
  dom.statAll.textContent = String(counts.ALL);
  dom.statPublished.textContent = String(counts.PUBLISHED);
  dom.statPending.textContent = String(counts.PENDING_REVIEW);
  dom.statDraft.textContent = String(counts.DRAFT);
}

function filterCount(key) {
  if (key === "ALL") return state.items.length;
  return state.items.filter((event) => event.status === key).length;
}

function renderFilters() {
  clear(dom.filters);
  for (const filter of FILTERS) {
    const count = filterCount(filter.key);
    if (filter.key !== "ALL" && count === 0 && filter.key !== state.filter) continue;
    dom.filters.append(el("button", {
      class: `chip${state.filter === filter.key ? " active" : ""}`,
      type: "button",
      text: `${filter.label} ${count}`,
      "aria-pressed": state.filter === filter.key ? "true" : "false",
      on: {
        click: () => {
          state.filter = filter.key;
          syncFilter();
          renderFilters();
          renderTable();
        },
      },
    }));
  }
}

function actionLink(label, href, extraClass = "btn btn-ghost btn-sm") {
  return el("a", { class: extraClass, href, text: label });
}

function actionButton(label, handler, extraClass = "btn btn-ghost btn-sm") {
  return el("button", { class: extraClass, type: "button", text: label, on: { click: handler } });
}

async function submitEvent(event, button) {
  const ok = await confirmDialog({
    title: "提交审核",
    message: `提交后活动「${event.title}」将进入平台审核，审核期间不可编辑场次与票种。是否继续？`,
    confirmText: "提交审核",
  });
  if (!ok) return;
  setBusy(button, true, "提交中…");
  try {
    await post(`/api/events/${event.id}/submit`, {});
    toastOk("已提交审核，请等待平台处理。");
    await load();
  } catch (err) {
    toastErr(errorText(err));
  } finally {
    setBusy(button, false);
  }
}

async function withdrawEvent(event, button) {
  const ok = await confirmDialog({
    title: "撤回审核",
    message: `撤回后活动「${event.title}」将回到草稿状态，可继续编辑。是否继续？`,
    confirmText: "撤回",
  });
  if (!ok) return;
  setBusy(button, true, "撤回中…");
  try {
    await post(`/api/events/${event.id}/withdraw`, {});
    toastOk("已撤回，活动回到草稿状态。");
    await load();
  } catch (err) {
    toastErr(errorText(err));
  } finally {
    setBusy(button, false);
  }
}

async function cancelEvent(event, button) {
  const reason = await promptDialog({
    title: "取消活动",
    message: `取消「${event.title}」后，已报名用户将收到通知，且活动不可恢复。请填写取消原因。`,
    label: "取消原因",
    placeholder: "例如：场地临时不可用",
    confirmText: "确认取消活动",
    required: true,
  });
  if (reason == null) return;
  setBusy(button, true, "取消中…");
  try {
    await post(`/api/events/${event.id}/cancel`, { reason });
    toastOk("活动已取消。");
    await load();
  } catch (err) {
    toastErr(errorText(err));
  } finally {
    setBusy(button, false);
  }
}

function rowActions(event) {
  const actions = el("div", { class: "actions" });
  const detail = actionLink("查看", `/events/${encodeURIComponent(event.id)}`);
  actions.append(detail);

  if (["DRAFT", "REJECTED", "PUBLISHED"].includes(event.status)) {
    actions.append(actionLink("编辑", `/organizer/events/${encodeURIComponent(event.id)}/edit`));
  }
  if (["DRAFT", "REJECTED"].includes(event.status)) {
    actions.append(actionButton("提交审核", (ev) => submitEvent(event, ev.currentTarget), "btn btn-primary btn-sm"));
  }
  if (event.status === "PENDING_REVIEW") {
    actions.append(actionButton("撤回", (ev) => withdrawEvent(event, ev.currentTarget), "btn btn-danger-ghost btn-sm"));
  }
  if (["PUBLISHED", "FINISHED", "CANCELLED"].includes(event.status)) {
    actions.append(actionLink("统计", `/organizer/events/${encodeURIComponent(event.id)}/stats`));
  }
  if (event.status === "PUBLISHED") {
    actions.append(actionButton("取消", (ev) => cancelEvent(event, ev.currentTarget), "btn btn-danger-ghost btn-sm"));
  }
  return actions;
}

function renderTable() {
  const keyword = state.keyword.trim().toLowerCase();
  const items = state.items.filter((event) => {
    if (state.filter !== "ALL" && event.status !== state.filter) return false;
    if (!keyword) return true;
    return `${event.title} ${event.city} ${event.venue}`.toLowerCase().includes(keyword);
  });

  dom.orgCount.textContent = `共 ${items.length} 个活动`;
  countMetrics();
  renderFilters();

  if (!items.length) {
    dom.table.classList.add("hidden");
    renderState(dom.state, {
      kind: "empty",
      title: state.items.length ? "没有符合条件的活动" : "还没有创建活动",
      desc: state.items.length ? "调整筛选条件或清空搜索关键词后再试。" : "从一场小型现场开始，创建你的第一个活动。",
      actionText: "新建活动",
      onAction: () => window.location.assign("/organizer/events/new"),
    });
    return;
  }

  clear(dom.state);
  dom.table.classList.remove("hidden");
  clear(dom.tbody);

  for (const event of items) {
    const sessions = Array.isArray(event.sessions) ? event.sessions.length : (event.session_count || 0);
    const typeCount = (event.sessions || []).reduce((sum, session) => sum + ((session.ticket_types || []).length), 0);
    const registrations = event.registration_count ?? event.registrations_count ?? event.confirmed_count;
    const minPrice = event.min_price_cents;

    dom.tbody.append(el("tr", {},
      el("td", {},
        el("div", { class: "strong", text: event.title }),
        el("div", { class: "text-xs text-muted", text: [event.type, event.city, event.venue].filter(Boolean).join(" · ") }),
        event.reject_reason ? el("div", { class: "text-xs text-danger", text: `驳回原因：${event.reject_reason}` }) : null,
      ),
      el("td", {}, badgeNode(event.status)),
      el("td", { class: "num", text: String(sessions || "—") }),
      el("td", { class: "num", text: String(typeCount || "—") }),
      el("td", { class: "num", text: registrations == null ? "—" : String(registrations) }),
      el("td", { class: "num", text: minPrice == null ? "—" : fmtMoney(minPrice) }),
      el("td", { class: "text-xs text-muted", text: event.updated_at ? fmtDateTime(event.updated_at) : "—" }),
      el("td", {}, rowActions(event)),
    ));
  }
}

async function load() {
  if (state.loading) return;
  state.loading = true;
  dom.table.classList.add("hidden");
  renderState(dom.state, { kind: "loading", title: "正在加载活动…" });
  try {
    const data = await get("/api/organizer/events");
    const rawItems = (data && (data.items || data.events)) || (Array.isArray(data) ? data : []);
    state.items = rawItems.map(normalizeEvent).filter(Boolean);
    if (!state.items.some((event) => event.status === state.filter) && state.filter !== "ALL") {
      state.filter = "ALL";
      syncFilter();
    }
    renderTable();
  } catch (err) {
    dom.table.classList.add("hidden");
    renderState(dom.state, {
      kind: "error",
      title: "活动列表加载失败",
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
    refreshBtn: qs("#refreshBtn"),
    newEventBtn: qs("#newEventBtn"),
    statAll: qs("#statAll"),
    statPublished: qs("#statPublished"),
    statPending: qs("#statPending"),
    statDraft: qs("#statDraft"),
    orgCount: qs("#orgCount"),
    filters: qs("#orgFilters"),
    search: qs("#orgSearch"),
    state: qs("#orgState"),
    table: qs("#orgTable"),
    tbody: qs("#orgTbody"),
  });

  readFilter();
  dom.refreshBtn.addEventListener("click", load);
  dom.search.addEventListener("input", debounce(() => {
    state.keyword = dom.search.value;
    renderTable();
  }, 200));

  load();
}

export { init };
document.addEventListener("DOMContentLoaded", init, { once: true });
