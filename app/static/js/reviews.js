/**
 * reviews.js —— 平台管理员审核：待审队列、活动详情、通过 / 驳回（理由必填）。
 */

import { get, post, errorText } from "./api.js";
import {
  qs, el, clear, fmtMoney, fmtDateTime, fmtRange, statusMeta,
  renderState, toastOk, toastErr, confirmDialog, promptDialog, setBusy,
} from "./ui.js";

const state = { items: [], current: null, detail: null, loading: false };
const dom = {};

function normalizeEvent(row) {
  return {
    ...row,
    id: row.id ?? row.event_id,
    title: row.title || row.event_title || "未命名活动",
    status: String(row.status || "PENDING_REVIEW").toUpperCase(),
  };
}

function renderCount() {
  dom.reviewCount.textContent = `待审 ${state.items.length}`;
  dom.reviewCount.className = `badge badge-${state.items.length ? "warn" : "muted"}`;
}

function renderList() {
  clear(dom.reviewList);
  renderCount();
  if (!state.items.length) {
    renderState(dom.reviewList, {
      kind: "empty",
      title: "暂无待审活动",
      desc: "所有提交都已处理完毕，新的提交会出现在这里。",
    });
    return;
  }
  state.items.forEach((event, index) => {
    const active = state.current && Number(state.current.id) === Number(event.id);
    dom.reviewList.append(el("button", {
      class: `list-row${active ? " is-active" : ""}`,
      type: "button",
      on: { click: () => selectEvent(event) },
    },
      el("span", { class: "idx", text: String(index + 1).padStart(2, "0") }),
      el("span", { class: "grow" },
        el("span", { class: "name", text: event.title }),
        el("span", { class: "sub" }, `${event.type || "活动"} · ${event.city || "—"} · ${event.submitted_at ? fmtDateTime(event.submitted_at) : "刚刚提交"}`),
      ),
    ));
  });
}

function renderDetail() {
  const event = state.detail;
  if (!event) {
    dom.detailBody.classList.add("hidden");
    renderState(dom.detailEmpty, { kind: "empty", title: "选择左侧活动", desc: "点击待审队列中的活动查看完整信息。" });
    return;
  }
  clear(dom.detailEmpty);
  dom.detailBody.classList.remove("hidden");

  dom.detailTitle.textContent = event.title || "未命名活动";

  const meta = statusMeta("event", event.status || "PENDING_REVIEW");
  clear(dom.detailStatus);
  dom.detailStatus.append(el("span", { class: `badge badge-${meta.tone}`, text: meta.label }));

  clear(dom.detailTags);
  for (const tag of [event.type, event.city, event.promo_paid ? "推广位" : ""]) {
    if (tag) dom.detailTags.append(el("span", { class: "badge badge-muted", text: tag }));
  }

  const info = [
    ["城市", event.city || "—"],
    ["场地", event.venue || "—"],
    ["组织者", event.organizer_name || event.organizer_display_name || (event.organizer_id != null ? `#${event.organizer_id}` : "—")],
    ["提交时间", event.submitted_at ? fmtDateTime(event.submitted_at) : "—"],
    ["更新时间", event.updated_at ? fmtDateTime(event.updated_at) : "—"],
    ["活动编号", event.id != null ? `#${event.id}` : "—"],
  ];
  clear(dom.detailMeta);
  for (const [key, value] of info) {
    dom.detailMeta.append(el("div", { class: "info-item" },
      el("div", { class: "k", text: key }),
      el("div", { class: "v", text: value }),
    ));
  }

  dom.detailDesc.textContent = event.description || "（组织者未填写活动介绍）";

  const sessions = Array.isArray(event.sessions) ? event.sessions : [];
  dom.detailSessionCount.textContent = `${sessions.length} 个场次`;
  clear(dom.detailSessions);
  if (!sessions.length) {
    dom.detailSessions.append(el("tr", {}, el("td", { colspan: "4", class: "table-empty", text: "未配置场次" })));
  }
  for (const session of sessions) {
    const types = session.ticket_types || [];
    const typeBox = el("div", { class: "stack", style: "gap:2px" });
    if (!types.length) typeBox.append(el("span", { class: "text-xs text-muted", text: "无票种" }));
    for (const type of types) {
      const name = type.name || "票种";
      const money = fmtMoney(type.price_cents);
      const priceText = money === name ? "" : `${money} `;
      typeBox.append(el("div", { class: "text-xs" },
        el("span", { class: "strong", text: name }),
        ` ${priceText}· 名额 ${type.quota ?? "—"}`,
      ));
    }
    dom.detailSessions.append(el("tr", {},
      el("td", { class: "strong", text: session.name || "—" }),
      el("td", { class: "text-xs text-muted", text: fmtRange(session.start_time, session.end_time) }),
      el("td", {}, typeBox),
      el("td", { class: "num", text: types.length ? String(types.reduce((sum, type) => sum + (Number(type.quota) || 0), 0)) : "—" }),
    ));
  }

  dom.detailOrganizer.textContent = `组织者：${event.organizer_name || event.organizer_display_name || `#${event.organizer_id ?? "—"}`} · 提交审核请核对信息真实性`;
}

async function selectEvent(event) {
  state.current = event;
  renderList();
  dom.detailBody.classList.add("hidden");
  renderState(dom.detailEmpty, { kind: "loading", title: "正在加载活动详情…" });
  try {
    const data = await get(`/api/events/${encodeURIComponent(event.id)}`);
    state.detail = (data && (data.event || data)) || event;
    renderDetail();
  } catch (err) {
    state.detail = null;
    renderState(dom.detailEmpty, {
      kind: "error",
      title: "详情加载失败",
      desc: errorText(err),
      actionText: "重试",
      onAction: () => selectEvent(event),
    });
  }
}

async function loadList() {
  if (state.loading) return;
  state.loading = true;
  dom.reviewState.classList.remove("hidden");
  renderState(dom.reviewState, { kind: "loading", title: "正在加载待审队列…" });
  clear(dom.reviewList);
  try {
    const data = await get("/api/admin/events", { status: "PENDING_REVIEW", page_size: 100 });
    const raw = (data && (data.items || data.events)) || (Array.isArray(data) ? data : []);
    state.items = raw.map(normalizeEvent);
    clear(dom.reviewState);
    dom.reviewState.classList.add("hidden");

    if (!state.items.length) {
      state.current = null;
      state.detail = null;
      renderList();
      renderDetail();
      return;
    }

    const stillThere = state.current && state.items.find((item) => Number(item.id) === Number(state.current.id));
    const next = stillThere || state.items[0];
    await selectEvent(next);
  } catch (err) {
    renderState(dom.reviewState, {
      kind: "error",
      title: "待审队列加载失败",
      desc: errorText(err),
      actionText: "重新加载",
      onAction: loadList,
    });
  } finally {
    state.loading = false;
  }
}

async function approve(button) {
  const event = state.detail;
  if (!event) return;
  const ok = await confirmDialog({
    title: "通过审核",
    message: `确认通过「${event.title}」？通过后活动将立即在公开列表展示。`,
    confirmText: "通过并发布",
    danger: false,
  });
  if (!ok) return;

  setBusy(button, true, "提交中…");
  try {
    await post(`/api/admin/events/${encodeURIComponent(event.id)}/approve`, {});
    toastOk("已通过审核，活动已发布。");
    state.current = null;
    state.detail = null;
    await loadList();
  } catch (err) {
    toastErr(errorText(err));
  } finally {
    setBusy(button, false);
  }
}

async function reject(button) {
  const event = state.detail;
  if (!event) return;
  const reason = await promptDialog({
    title: "驳回活动",
    message: `请说明驳回「${event.title}」的原因，组织者会看到该理由并据此修改。`,
    label: "驳回理由",
    placeholder: "例如：活动介绍过于简略，请补充阵容与入场须知",
    confirmText: "确认驳回",
    required: true,
    multiline: true,
  });
  if (reason == null) return;
  if (!reason.trim()) {
    toastErr("驳回理由不能为空");
    return;
  }

  setBusy(button, true, "提交中…");
  try {
    await post(`/api/admin/events/${encodeURIComponent(event.id)}/reject`, { reason: reason.trim() });
    toastOk("已驳回，理由已记录。");
    state.current = null;
    state.detail = null;
    await loadList();
  } catch (err) {
    toastErr(errorText(err));
  } finally {
    setBusy(button, false);
  }
}

function init() {
  Object.assign(dom, {
    reviewCount: qs("#reviewCount"),
    reviewState: qs("#reviewState"),
    reviewList: qs("#reviewList"),
    detailPane: qs("#detailPane"),
    detailEmpty: qs("#detailEmpty"),
    detailBody: qs("#detailBody"),
    detailTitle: qs("#detailTitle"),
    detailStatus: qs("#detailStatus"),
    detailTags: qs("#detailTags"),
    detailMeta: qs("#detailMeta"),
    detailDesc: qs("#detailDesc"),
    detailSessionCount: qs("#detailSessionCount"),
    detailSessions: qs("#detailSessions"),
    detailOrganizer: qs("#detailOrganizer"),
    approveBtn: qs("#approveBtn"),
    rejectBtn: qs("#rejectBtn"),
    refreshBtn: qs("#refreshBtn"),
  });

  dom.approveBtn.addEventListener("click", () => approve(dom.approveBtn));
  dom.rejectBtn.addEventListener("click", () => reject(dom.rejectBtn));
  dom.refreshBtn.addEventListener("click", loadList);

  loadList();
}

export { init };
document.addEventListener("DOMContentLoaded", init, { once: true });
