/**
 * checkin.js —— 现场检票：票号查询、核验、结果分级展示、最近核验记录。
 */

import { get, post, errorText } from "./api.js";
import {
  qs, el, clear, setBusy, fmtDateTime, statusMeta, checkinCopy,
  renderState, toastErr, toastOk,
} from "./ui.js";

const RESULT_ICON = {
  OK: "✓",
  ALREADY_CHECKED_IN: "!",
  NOT_FOUND: "×",
  WRONG_SESSION: "×",
  OUT_OF_WINDOW: "!",
  NOT_AUTHORIZED: "×",
  NOT_CONFIRMED: "×",
  EVENT_CANCELLED: "–",
};

const state = { ticket: null, ticketNo: "", loading: false, recentLoading: false };
const dom = {};

function setOnline() {
  const online = navigator.onLine !== false;
  dom.onlineBadge.textContent = online ? "在线" : "离线";
  dom.onlineBadge.className = `badge badge-${online ? "ok" : "danger"}`;
}

function resultCard(result, payload = {}) {
  const meta = statusMeta("checkin", result);
  const tone = meta.tone === "ok" ? "ok" : meta.tone === "warn" ? "warn" : meta.tone === "muted" ? "muted" : "danger";
  const card = el("div", { class: `result-card tone-${tone}` });

  card.append(el("div", { class: "result-icon", text: RESULT_ICON[result] || "?" }));

  const head = el("div", { class: "r-head" },
    el("div", { class: "r-title", text: meta.label }),
    el("div", { class: "r-code", text: payload.ticket_no || state.ticketNo || "—" }),
  );
  card.append(head);

  const rows = [];
  const ticket = payload.ticket || state.ticket || {};
  const push = (key, value) => {
    if (value === undefined || value === null || value === "") return;
    rows.push(el("div", { class: "row" },
      el("span", { class: "k", text: key }),
      el("span", { class: "v", text: String(value) }),
    ));
  };

  push("提示", checkinCopy(result));
  push("活动", ticket.event_title || payload.event_title);
  push("场次", ticket.session_name || payload.session_name);
  push("票种", ticket.ticket_type_name || payload.ticket_type_name);
  push("观众", ticket.display_name || ticket.user_name || payload.display_name);
  push("报名状态", ticket.registration_status || payload.registration_status);
  push("核验时间", payload.checked_at ? fmtDateTime(payload.checked_at) : "");

  if (rows.length) card.append(el("div", { class: "result-detail" }, rows));

  return card;
}

function renderResult(result, payload = {}, canVerify = false) {
  clear(dom.resultArea);
  clear(dom.checkinState);
  const card = resultCard(result, payload);
  if (canVerify) {
    const verifyBtn = el("button", {
      class: "btn btn-primary btn-lg btn-block mt-12", type: "button", text: "核验入场",
      on: { click: () => verify(verifyBtn) },
    });
    card.append(verifyBtn);
  }
  dom.resultArea.append(card);
  dom.resultArea.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

function renderTicket(data, ticketNo) {
  const ticket = data.ticket || data;
  state.ticket = ticket;
  state.ticketNo = ticketNo;
  const result = String(data.result || ticket.result || "OK").toUpperCase();
  if (result !== "OK") {
    renderResult(result, { ...data, ...ticket, ticket_no: ticketNo }, false);
    return;
  }
  renderResult("OK", { ...ticket, ticket_no: ticket.ticket_no || ticketNo }, true);
  dom.checkinState.append(el("div", { class: "text-xs text-muted", text: "票号有效，请核对信息后点击“核验入场”。" }));
}

function renderError(err) {
  clear(dom.resultArea);
  clear(dom.checkinState);
  const card = el("div", { class: "result-card tone-danger" },
    el("div", { class: "result-icon", text: "!" }),
    el("div", { class: "r-head" },
      el("div", { class: "r-title", text: "查询失败" }),
      el("div", { class: "r-code", text: state.ticketNo || "—" }),
    ),
    el("div", { class: "result-detail" }, el("div", { class: "row" },
      el("span", { class: "k", text: "原因" }),
      el("span", { class: "v", text: errorText(err) }),
    )),
  );
  dom.resultArea.append(card);
}

async function lookup(rawTicketNo) {
  const ticketNo = String(rawTicketNo || "").trim();
  if (!ticketNo) {
    toastErr("请先输入电子票号");
    dom.ticketInput.focus();
    return;
  }
  if (state.loading) return;
  state.loading = true;
  state.ticketNo = ticketNo;
  state.ticket = null;
  setBusy(dom.lookupBtn, true, "查询中…");
  clear(dom.resultArea);
  clear(dom.checkinState);
  dom.checkinState.append(el("div", { class: "text-sm text-muted", text: "正在查询票号…" }));

  try {
    const data = await get("/api/checkin/lookup", { ticket_no: ticketNo });
    renderTicket(data || {}, ticketNo);
  } catch (err) {
    const code = String(err && err.code || "").toUpperCase();
    if (RESULT_ICON[code]) {
      renderResult(code, { ticket_no: ticketNo, message: err.message }, false);
    } else {
      renderError(err);
    }
  } finally {
    state.loading = false;
    setBusy(dom.lookupBtn, false);
  }
}

async function verify(button) {
  if (!state.ticket) return;
  const ticketNo = state.ticket.ticket_no || state.ticketNo;
  if (!ticketNo) return;
  const sessionId = state.ticket.session_id;
  const body = { ticket_no: ticketNo };
  if (sessionId != null) body.session_id = sessionId;

  setBusy(button, true, "核验中…");
  try {
    const data = await post("/api/checkin/verify", body);
    const result = String((data && data.result) || "OK").toUpperCase();
    const payload = { ...(data || {}), ticket_no: ticketNo, ticket: state.ticket };
    renderResult(result, payload, false);
    if (result === "OK") {
      toastOk("核验通过，请放行入场。");
      state.ticket = null;
      state.ticketNo = "";
      dom.ticketInput.value = "";
      dom.ticketInput.focus();
      loadRecent();
    } else {
      toastErr(checkinCopy(result));
    }
  } catch (err) {
    const code = String(err && err.code || "").toUpperCase();
    if (RESULT_ICON[code]) {
      renderResult(code, { ticket_no: ticketNo, ticket: state.ticket, message: err.message }, false);
    } else {
      renderError(err);
    }
    toastErr(errorText(err));
  } finally {
    setBusy(button, false);
  }
}

function recentItem(row) {
  const result = String(row.result || "OK").toUpperCase();
  const meta = statusMeta("checkin", result);
  const time = row.checked_at || row.created_at;
  return el("div", { class: "recent-item" },
    el("div", { class: "ticket", text: row.ticket_no || "—" }),
    el("div", { class: "meta", text: [time ? fmtDateTime(time) : "", row.event_title, row.session_name, row.operator_name ? `操作人 ${row.operator_name}` : ""].filter(Boolean).join(" · ") }),
    el("div", { class: "side" }, el("span", { class: `badge badge-${meta.tone}`, text: meta.label })),
  );
}

async function loadRecent() {
  if (state.recentLoading) return;
  state.recentLoading = true;
  renderState(dom.recentState, { kind: "loading", title: "加载中…" });
  try {
    const data = await get("/api/checkin/recent");
    const items = (data && (data.items || data.recent)) || (Array.isArray(data) ? data : []);
    clear(dom.recentState);
    clear(dom.recentList);
    dom.recentCount.textContent = items.length ? `最近 ${items.length} 条` : "";
    if (!items.length) {
      renderState(dom.recentState, { kind: "empty", title: "暂无核验记录", desc: "完成一次核验后会显示在这里。" });
      return;
    }
    for (const row of items) dom.recentList.append(recentItem(row));
  } catch (err) {
    if (err && (err.status === 403 || err.status === 401)) {
      renderState(dom.recentState, {
        kind: "empty",
        title: "尚未分配检票场次",
        desc: "当前账号还没有被分配到任何场次，请联系管理员分配后再使用检票工作台。",
      });
      return;
    }
    renderState(dom.recentState, {
      kind: "error",
      title: "记录加载失败",
      desc: errorText(err),
      actionText: "重试",
      onAction: loadRecent,
    });
  } finally {
    state.recentLoading = false;
  }
}

function init() {
  Object.assign(dom, {
    ticketInput: qs("#ticketInput"),
    lookupBtn: qs("#lookupBtn"),
    checkinState: qs("#checkinState"),
    resultArea: qs("#resultArea"),
    recentList: qs("#recentList"),
    recentState: qs("#recentState"),
    recentCount: qs("#recentCount"),
    refreshRecent: qs("#refreshRecent"),
    onlineBadge: qs("#onlineBadge"),
  });

  dom.lookupBtn.addEventListener("click", () => lookup(dom.ticketInput.value));
  dom.ticketInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      lookup(dom.ticketInput.value);
    }
  });
  dom.refreshRecent.addEventListener("click", loadRecent);
  window.addEventListener("online", setOnline);
  window.addEventListener("offline", setOnline);

  setOnline();
  renderState(dom.resultArea, {
    kind: "empty",
    title: "等待核验",
    desc: "扫描或输入票号后回车，结果会显示在这里。",
  });
  loadRecent();
}

export { init };
document.addEventListener("DOMContentLoaded", init, { once: true });
