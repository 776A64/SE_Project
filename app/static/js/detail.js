/**
 * detail.js —— 活动详情：场次/票种余票、报名、候补、待确认倒计时。
 */

import { get, post, errorText, newIdempotencyKey } from "./api.js";
import {
  qs, el, clear, parseTime, fmtMoney, fmtRange, fmtCountdown, fmtDateTime,
  statusMeta, renderState, setBusy, toastOk, toastErr, toastWarn, confirmDialog,
  normalizeEvent, normalizeSession, normalizeTicketType, isLoggedIn,
} from "./ui.js";

const state = {
  eventId: null,
  event: null,
  sessions: [],
  sessionId: null,
  types: [],
  typeId: null,
  hold: null,
  timer: null,
  waitlisted: new Set(),
  loadingAvailability: false,
};

const dom = {};

function eventIdFromPath() {
  const match = window.location.pathname.match(/\/events\/(\d+)/);
  return match ? match[1] : "";
}

function metaBadge(node, kind, status) {
  const meta = statusMeta(kind, status);
  node.className = `badge badge-${meta.tone}`;
  node.textContent = meta.label;
  return meta;
}

function renderEvent() {
  const event = state.event;
  document.title = `${event.title} · 拾光现场`;
  dom.crumb.textContent = event.title;
  dom.eventTitle.textContent = event.title;
  dom.eventSub.textContent = [event.type, event.city, event.venue].filter(Boolean).join(" · ") || "活动详情";
  metaBadge(dom.eventStatus, "event", event.status);

  dom.heroEyebrow.textContent = `${event.type || "EVENT"} · ${event.city || "CITY"}`;
  dom.heroTitle.textContent = event.title;

  clear(dom.heroMeta);
  if (event.venue) dom.heroMeta.append(el("span", { text: event.venue }));
  if (state.sessions.length) {
    dom.heroMeta.append(el("span", { text: fmtRange(state.sessions[0].start_time, state.sessions[0].end_time) }));
    dom.heroMeta.append(el("span", { text: `共 ${state.sessions.length} 个场次` }));
  }

  clear(dom.detailTags);
  const tags = [
    el("span", { class: "badge badge-dark", text: event.type || "活动" }),
    event.promo_paid ? el("span", { class: "badge badge-warn", text: "推广" }) : null,
    event.city ? el("span", { class: "badge badge-muted", text: event.city }) : null,
  ].filter(Boolean);
  for (const tag of tags) dom.detailTags.append(tag);

  dom.eventDesc.textContent = event.description || "主办方暂未填写活动介绍，报名后可留意电子票上的入场信息。";

  const rows = [
    ["活动类型", event.type || "—"],
    ["城市", event.city || "—"],
    ["场地", event.venue || "—"],
    ["主办方", event.organizer_name || event.organizer || "—"],
    ["场次数量", `${state.sessions.length} 场`],
    ["最近一场", state.sessions.length ? fmtDateTime(state.sessions[0].start_time) : "—"],
  ];
  clear(dom.infoGrid);
  for (const [key, value] of rows) {
    dom.infoGrid.append(el("div", { class: "info-item" },
      el("div", { class: "k", text: key }),
      el("div", { class: "v", text: value }),
    ));
  }
}

function renderSessions() {
  clear(dom.sessionList);
  dom.sessionHint.textContent = state.sessions.length ? `共 ${state.sessions.length} 场可选` : "暂无场次";
  if (!state.sessions.length) {
    renderState(dom.sessionList, {
      kind: "empty",
      title: "暂无可选场次",
      desc: "主办方还没有公布场次，稍后再来看看。",
    });
    return;
  }

  for (const session of state.sessions) {
    const deadline = parseTime(session.signup_deadline);
    const ended = session.end_time ? parseTime(session.end_time) < new Date() : false;
    const closed = deadline ? deadline < new Date() : false;
    const item = el("div", {
      class: `session-item${String(session.id) === String(state.sessionId) ? " active" : ""}`,
      role: "radio",
      tabindex: "0",
      "aria-checked": String(String(session.id) === String(state.sessionId)),
      on: {
        click: () => selectSession(session.id),
        keydown: (ev) => {
          if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); selectSession(session.id); }
        },
      },
    },
      el("span", { class: "radio", "aria-hidden": "true" }),
      el("div", { class: "info" },
        el("div", { class: "name", text: session.name || "场次" }),
        el("div", { class: "time", text: fmtRange(session.start_time, session.end_time) }),
      ),
      el("div", { class: "session-state", text: ended ? "已结束" : (closed ? "报名已截止" : (deadline ? `截止 ${fmtDateTime(deadline)}` : "报名中")) }),
    );
    dom.sessionList.append(item);
  }
}

async function selectSession(sessionId) {
  if (String(sessionId) === String(state.sessionId) && state.types.length) return;
  state.sessionId = sessionId;
  state.typeId = null;
  state.types = [];
  state.session = state.sessions.find((s) => String(s.id) === String(sessionId)) || null;
  renderSessions();
  updateBooking();
  await loadAvailability(sessionId);
}

function mergeAvailability(list) {
  const live = new Map();
  for (const raw of list) {
    const type = normalizeTicketType(raw);
    if (type && type.id != null) live.set(String(type.id), type);
  }
  const base = (state.session && state.session.ticket_types) || [];
  const merged = base.map((type) => {
    const fresh = live.get(String(type.id));
    return fresh ? { ...type, ...fresh } : type;
  });
  if (!merged.length) merged.push(...live.values());
  state.types = merged;
}

async function loadAvailability(sessionId) {
  if (!sessionId) return;
  state.loadingAvailability = true;
  dom.ticketHint.textContent = "正在加载余票…";
  renderState(dom.ticketList, { kind: "loading", title: "正在查询余票…" });
  try {
    const data = await get(`/api/events/${state.eventId}/availability`, { session_id: sessionId });
    const list = (data && (data.ticket_types || data.items || data.tickets)) || [];
    mergeAvailability(list);
    if (!state.types.length) {
      dom.ticketHint.textContent = "暂未开票";
      renderState(dom.ticketList, {
        kind: "empty",
        title: "该场次暂未开放票种",
        desc: "可以关注活动动态，开票后再来报名。",
      });
      updateBooking();
      return;
    }
    renderTickets();
  } catch (err) {
    // 后端联调期接口若尚未就绪，退回详情里自带的票种数据
    if (state.session && state.session.ticket_types.length) {
      state.types = state.session.ticket_types.slice();
      renderTickets();
    } else {
      dom.ticketHint.textContent = "余票加载失败";
      renderState(dom.ticketList, {
        kind: "error",
        title: "余票加载失败",
        desc: errorText(err),
        actionText: "重试",
        onAction: () => loadAvailability(sessionId),
      });
      updateBooking();
    }
  } finally {
    state.loadingAvailability = false;
  }
}

function renderTickets() {
  clear(dom.ticketList);
  dom.ticketHint.textContent = `共 ${state.types.length} 种票`;
  for (const type of state.types) {
    const soldOut = Number(type.available) <= 0;
    const node = el("div", {
      class: `ticket-option${soldOut ? " is-disabled" : ""}${String(type.id) === String(state.typeId) ? " active" : ""}`,
      role: "radio",
      tabindex: soldOut ? "-1" : "0",
      "aria-checked": String(String(type.id) === String(state.typeId)),
      on: {
        click: () => { if (!soldOut) selectType(type.id); },
        keydown: (ev) => {
          if (soldOut) return;
          if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); selectType(type.id); }
        },
      },
    },
      el("span", { class: "radio", "aria-hidden": "true" }),
      el("div", { class: "info" },
        el("div", { class: "name", text: type.name || "票种" }),
        el("div", { class: "sub", text: soldOut ? "已售罄" : `余票 ${type.available} 张 · 共 ${type.quota} 张` }),
      ),
      el("div", { class: "price", text: fmtMoney(type.price_cents) }),
    );
    dom.ticketList.append(node);
  }

  const firstOpen = state.types.find((type) => Number(type.available) > 0);
  if (firstOpen) selectType(firstOpen.id, { silent: true });
  else updateBooking();
}

function selectType(typeId, { silent = false } = {}) {
  state.typeId = typeId;
  const nodes = dom.ticketList.querySelectorAll(".ticket-option");
  state.types.forEach((type, index) => {
    const active = String(type.id) === String(typeId);
    if (nodes[index]) {
      nodes[index].classList.toggle("active", active);
      nodes[index].setAttribute("aria-checked", String(active));
    }
  });
  if (!silent) updateBooking();
  else updateBooking();
}

function selectedType() {
  return state.types.find((type) => String(type.id) === String(state.typeId)) || null;
}

function sessionClosed() {
  const session = state.session;
  if (!session) return true;
  const now = new Date();
  if (session.end_time && parseTime(session.end_time) < now) return true;
  if (session.signup_deadline && parseTime(session.signup_deadline) < now) return true;
  return false;
}

function updateBooking() {
  const type = selectedType();
  const published = String(state.event.status).toUpperCase() === "PUBLISHED";

  dom.bookingPrice.textContent = type ? fmtMoney(type.price_cents) : "—";
  dom.bookingUnit.textContent = type && Number(type.price_cents) > 0 ? "/ 人" : "";
  dom.bookingLeft.className = "badge badge-muted";
  dom.bookingLeft.textContent = type ? (Number(type.available) > 0 ? `余票 ${type.available}` : "已售罄") : "—";

  dom.waitlistBtn.classList.add("hidden");
  dom.registerBtn.classList.remove("hidden");

  if (!type) {
    dom.bookingHint.textContent = state.sessionId ? "该场次暂无可选票种" : "请选择场次与票种";
    dom.registerBtn.disabled = true;
    dom.registerBtn.textContent = "立即报名";
    return;
  }

  if (!published) {
    dom.bookingHint.textContent = `活动当前状态：${statusMeta("event", state.event.status).label}，暂不可报名`;
    dom.registerBtn.disabled = true;
    dom.registerBtn.textContent = "暂不可报名";
    return;
  }
  if (sessionClosed()) {
    dom.bookingHint.textContent = "该场次报名已截止";
    dom.registerBtn.disabled = true;
    dom.registerBtn.textContent = "报名已截止";
    return;
  }
  if (Number(type.available) <= 0) {
    dom.bookingHint.textContent = "该票种已售罄，可加入候补等待释放名额";
    dom.registerBtn.classList.add("hidden");
    dom.waitlistBtn.classList.remove("hidden");
    const key = `${state.sessionId}:${type.id}`;
    const joined = state.waitlisted.has(key);
    dom.waitlistBtn.disabled = joined;
    dom.waitlistBtn.textContent = joined ? "已加入候补" : "加入候补";
    return;
  }

  dom.registerBtn.disabled = false;
  dom.registerBtn.textContent = isLoggedIn() ? "立即报名" : "登录后报名";
  dom.bookingHint.textContent = `报名后需在 15 分钟内确认 · 余票 ${type.available} 张`;
}

function stopHold() {
  if (state.timer) {
    clearInterval(state.timer);
    state.timer = null;
  }
}

function tickHold() {
  if (!state.hold) return;
  const expires = state.hold.expiresAt;
  if (!expires) {
    dom.holdCountdown.textContent = "--:--";
    return;
  }
  const left = expires.getTime() - Date.now();
  dom.holdCountdown.textContent = fmtCountdown(left);
  dom.holdCountdown.classList.toggle("is-urgent", left <= 60000);
  if (left <= 0) {
    stopHold();
    state.hold = null;
    dom.holdPanel.classList.add("hidden");
    toastWarn("预留已过期，名额已自动释放。");
    loadAvailability(state.sessionId);
  }
}

function startHold(registration) {
  const id = registration.id != null ? registration.id : registration.registration_id;
  const expires = parseTime(registration.expires_at);
  state.hold = { id, expiresAt: expires };
  dom.holdPanel.classList.remove("hidden");
  dom.registerBtn.classList.add("hidden");
  dom.ticketLink.classList.add("hidden");
  dom.holdNote.textContent = expires ? "请在倒计时结束前确认，逾期自动释放" : "请尽快确认名额";
  tickHold();
  stopHold();
  state.timer = setInterval(tickHold, 1000);
}

async function register() {
  if (!isLoggedIn()) {
    window.location.assign(`/login?next=${encodeURIComponent(window.location.pathname + window.location.search)}`);
    return;
  }
  const type = selectedType();
  if (!state.sessionId || !type) {
    toastWarn("请先选择场次与票种。");
    return;
  }
  setBusy(dom.registerBtn, true, "报名中…");
  try {
    const data = await post("/api/registrations", {
      session_id: state.sessionId,
      ticket_type_id: type.id,
      idempotency_key: newIdempotencyKey(),
    });
    const registration = (data && (data.registration || data)) || {};
    startHold(registration);
    toastOk("名额已为你保留，请在 15 分钟内确认。");
    loadAvailability(state.sessionId);
  } catch (err) {
    toastErr(errorText(err));
  } finally {
    setBusy(dom.registerBtn, false);
  }
}

async function confirmHold() {
  if (!state.hold || !state.hold.id) return;
  const ok = await confirmDialog({
    title: "确认报名",
    message: "确认后将正式出票，名额不再保留给其他人。是否继续？",
    confirmText: "确认出票",
  });
  if (!ok) return;
  setBusy(dom.confirmBtn, true, "确认中…");
  try {
    const data = await post(`/api/registrations/${state.hold.id}/confirm`, {});
    const ticket = data && (data.ticket || (data.registration && data.registration.ticket));
    stopHold();
    state.hold = null;
    dom.holdPanel.classList.add("hidden");
    dom.ticketLink.classList.remove("hidden");
    toastOk(ticket && ticket.ticket_no ? `出票成功，票号 ${ticket.ticket_no}` : "出票成功，可在我的电子票中查看。");
    loadAvailability(state.sessionId);
  } catch (err) {
    toastErr(errorText(err));
    loadAvailability(state.sessionId);
  } finally {
    setBusy(dom.confirmBtn, false);
  }
}

async function joinWaitlist() {
  const type = selectedType();
  if (!isLoggedIn()) {
    window.location.assign(`/login?next=${encodeURIComponent(window.location.pathname + window.location.search)}`);
    return;
  }
  if (!state.sessionId || !type) return;
  setBusy(dom.waitlistBtn, true, "提交中…");
  try {
    await post("/api/waitlist", { session_id: state.sessionId, ticket_type_id: type.id });
    state.waitlisted.add(`${state.sessionId}:${type.id}`);
    toastOk("已加入候补，有名额释放时会通知你。");
    updateBooking();
  } catch (err) {
    toastErr(errorText(err));
  } finally {
    setBusy(dom.waitlistBtn, false);
  }
}

function bind() {
  dom.registerBtn.addEventListener("click", register);
  dom.confirmBtn.addEventListener("click", confirmHold);
  dom.waitlistBtn.addEventListener("click", joinWaitlist);
}

async function load() {
  renderState(dom.detailState, { kind: "loading", title: "正在加载活动详情…" });
  try {
    const data = await get(`/api/events/${state.eventId}`);
    const raw = data.event || data;
    const event = normalizeEvent(raw);
    let sessions = (data.sessions || raw.sessions || []).map(normalizeSession);

    if (!sessions.length && raw.start_time) {
      sessions = [normalizeSession({
        id: raw.session_id || raw.id,
        name: raw.session_name || "默认场次",
        start_time: raw.start_time,
        end_time: raw.end_time,
        signup_deadline: raw.signup_deadline,
        ticket_types: data.ticket_types || raw.ticket_types || [],
      })];
    }

    state.event = event;
    state.sessions = sessions.filter(Boolean);
    state.sessionId = null;
    state.types = [];
    state.typeId = null;

    clear(dom.detailState);
    dom.detailRoot.classList.remove("hidden");
    renderEvent();
    renderSessions();

    if (state.sessions.length) {
      const now = new Date();
      const upcoming = state.sessions.find((s) => !s.end_time || parseTime(s.end_time) >= now);
      await selectSession((upcoming || state.sessions[0]).id);
    } else {
      updateBooking();
    }
  } catch (err) {
    dom.detailRoot.classList.add("hidden");
    renderState(dom.detailState, {
      kind: "error",
      title: "活动加载失败",
      desc: errorText(err),
      actionText: "重新加载",
      onAction: load,
    });
  }
}

function init() {
  state.eventId = eventIdFromPath();
  Object.assign(dom, {
    crumb: qs("#crumbTitle"),
    eventTitle: qs("#eventTitle"),
    eventSub: qs("#eventSub"),
    eventStatus: qs("#eventStatus"),
    detailState: qs("#detailState"),
    detailRoot: qs("#detailRoot"),
    heroEyebrow: qs("#heroEyebrow"),
    heroTitle: qs("#heroTitle"),
    heroMeta: qs("#heroMeta"),
    detailTags: qs("#detailTags"),
    eventDesc: qs("#eventDesc"),
    infoGrid: qs("#infoGrid"),
    sessionHint: qs("#sessionHint"),
    sessionList: qs("#sessionList"),
    ticketHint: qs("#ticketHint"),
    ticketList: qs("#ticketList"),
    bookingCard: qs("#bookingCard"),
    bookingPrice: qs("#bookingPrice"),
    bookingUnit: qs("#bookingUnit"),
    bookingLeft: qs("#bookingLeft"),
    bookingHint: qs("#bookingHint"),
    registerBtn: qs("#registerBtn"),
    waitlistBtn: qs("#waitlistBtn"),
    ticketLink: qs("#ticketLink"),
    holdPanel: qs("#holdPanel"),
    holdCountdown: qs("#holdCountdown"),
    holdNote: qs("#holdNote"),
    confirmBtn: qs("#confirmBtn"),
    policyList: qs("#policyList"),
  });

  if (!state.eventId) {
    renderState(dom.detailState, { kind: "error", title: "活动不存在", desc: "链接缺少活动编号，请从活动列表进入。", actionText: "返回列表", onAction: () => window.location.assign("/") });
    return;
  }
  bind();
  load();
}

export { init };
document.addEventListener("DOMContentLoaded", init, { once: true });
