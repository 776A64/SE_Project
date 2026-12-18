/**
 * edit_event.js —— 组织者新建 / 编辑活动。
 * 基本信息 + 多场次、多票种动态表单；前端校验 + 服务端字段错误回显。
 * 所有时间以 Asia/Shanghai 展示，提交时转换为 UTC ISO。
 */

import { get, post, put, errorText } from "./api.js";
import {
  qs, el, clear, setBusy, fmtMoney, parseTime, statusMeta,
  toastOk, toastErr, confirmDialog, renderState,
} from "./ui.js";

const TZ = "Asia/Shanghai";
const inputFormatter = new Intl.DateTimeFormat("sv-SE", {
  timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", hour12: false,
});

const state = { eventId: null, version: null, status: null, loading: false };
const dom = {};

/* ------------------------------------------------------------------ */
/* 时间转换                                                            */
/* ------------------------------------------------------------------ */

function toInputValue(value) {
  const date = parseTime(value);
  if (!date) return "";
  return inputFormatter.format(date).replace(" ", "T").slice(0, 16);
}

function fromInputValue(value) {
  if (!value) return null;
  const text = value.length === 16 ? `${value}:00` : value;
  const date = new Date(`${text}+08:00`);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

function defaultStart() {
  const date = new Date(Date.now() + 7 * 24 * 3600 * 1000);
  date.setMinutes(0, 0, 0);
  return toInputValue(date.toISOString());
}

function plusHours(inputValue, hours) {
  const iso = fromInputValue(inputValue);
  if (!iso) return "";
  return toInputValue(new Date(new Date(iso).getTime() + hours * 3600 * 1000).toISOString());
}

/* ------------------------------------------------------------------ */
/* 错误展示                                                            */
/* ------------------------------------------------------------------ */

function clearFieldErrors() {
  for (const node of dom.form.querySelectorAll(".is-invalid")) node.classList.remove("is-invalid");
  for (const node of dom.form.querySelectorAll(".field > .err")) node.remove();
  clear(dom.formError);
}

function markField(input, message) {
  if (!input) return;
  input.classList.add("is-invalid");
  const host = input.closest(".field") || input.parentElement;
  if (!host) return;
  let err = host.querySelector(":scope > .err");
  if (!err) {
    err = el("div", { class: "err" });
    host.append(err);
  }
  err.textContent = message;
}

function showErrors(messages, firstInput = null) {
  clear(dom.formError);
  if (!messages.length) return;
  for (const message of messages) dom.formError.append(el("div", { class: "err", text: `• ${message}` }));
  const target = firstInput || messages.firstInput || null;
  if (target && typeof target.focus === "function") {
    target.scrollIntoView({ block: "center", behavior: "smooth" });
    target.focus({ preventScroll: true });
  }
}

function applyServerErrors(err) {
  const map = (err && err.fieldErrors) || {};
  const entries = Object.entries(map);
  const messages = [];
  let firstInput = null;
  for (const [field, message] of entries) {
    messages.push(`${field}：${message}`);
    const input = dom.form.querySelector(`[name="${CSS.escape(field)}"]`);
    if (input && !firstInput) firstInput = input;
    if (input) markField(input, message);
  }
  if (!messages.length) messages.push(errorText(err));
  showErrors(messages, firstInput);
}

/* ------------------------------------------------------------------ */
/* 动态表单                                                            */
/* ------------------------------------------------------------------ */

function field(labelText, input, spanClass = "") {
  return el("label", { class: `field${spanClass ? ` ${spanClass}` : ""}` },
    el("span", {}, labelText, el("em", { class: "req", text: "*" })),
    input,
  );
}

function timeInput(key, value) {
  return el("input", {
    class: "input", type: "datetime-local", "data-f": key, value: value || "", step: "900",
  });
}

function ticketRow(ticket = {}) {
  const row = el("div", { class: "ticket-type-row" });
  row.dataset.ticket = "";
  if (ticket.id != null) row.dataset.id = String(ticket.id);

  const name = el("input", {
    class: "input", "data-f": "name", placeholder: "票种名称，如：预售票",
    value: ticket.name || "", maxlength: "40",
  });
  const price = el("input", {
    class: "input", "data-f": "price", type: "number", min: "0", step: "0.01",
    placeholder: "价格（元）",
    value: ticket.price_cents == null ? "" : (Number(ticket.price_cents) / 100).toFixed(2),
  });
  const quota = el("input", {
    class: "input", "data-f": "quota", type: "number", min: "1", step: "1",
    placeholder: "名额",
    value: ticket.quota == null ? "" : String(ticket.quota),
  });
  const remove = el("button", {
    class: "btn btn-danger-ghost btn-sm", type: "button", text: "删除",
    on: {
      click: () => {
        row.remove();
        syncEmpty();
      },
    },
  });

  row.append(name, price, quota, remove);
  return row;
}

function sessionBlock(session = {}) {
  const wrap = el("div", { class: "repeater-item" });
  if (session.id != null) wrap.dataset.id = String(session.id);

  const idx = el("span", { class: "idx" });
  const title = el("span", { class: "title" });
  const remove = el("button", {
    class: "btn btn-danger-ghost btn-sm remove", type: "button", text: "删除场次",
    on: {
      click: async () => {
        if (wrap.querySelectorAll("[data-ticket]").length > 1) {
          const ok = await confirmDialog({
            title: "删除场次",
            message: "该场次下的票种会一并删除，已产生的报名不会自动取消。确认删除？",
            confirmText: "删除",
            danger: true,
          });
          if (!ok) return;
        }
        wrap.remove();
        syncEmpty();
        renumber();
      },
    },
  });

  const head = el("div", { class: "repeater-head" }, idx, title, remove);

  const startValue = toInputValue(session.start_time) || defaultStart();
  const body = el("div", { class: "repeater-body" },
    field("场次名称", el("input", {
      class: "input", "data-f": "name", placeholder: "例如：首日 · 落日场",
      value: session.name || "", maxlength: "60",
    }), "span-3"),
    field("开始时间", timeInput("start_time", startValue)),
    field("结束时间", timeInput("end_time", toInputValue(session.end_time) || plusHours(startValue, 2))),
    field("报名截止", timeInput("signup_deadline", toInputValue(session.signup_deadline) || plusHours(startValue, -24))),
    field("检票开始", timeInput("checkin_start", toInputValue(session.checkin_start) || plusHours(startValue, -1))),
    field("检票结束", timeInput("checkin_end", toInputValue(session.checkin_end) || plusHours(startValue, 1))),
  );

  const rows = el("div", { class: "ticket-rows" });
  const tickets = Array.isArray(session.ticket_types) && session.ticket_types.length
    ? session.ticket_types : [{}];
  for (const ticket of tickets) rows.append(ticketRow(ticket));

  const addTicket = el("button", {
    class: "btn btn-ghost btn-sm add", type: "button", text: "+ 添加票种",
    on: { click: () => rows.append(ticketRow({})) },
  });

  const sub = el("div", { class: "sub-repeater" },
    el("div", { class: "sub-head" }, el("span", { class: "title", text: "票种与名额" }), addTicket),
    rows,
  );

  wrap.append(head, body, sub);
  return wrap;
}

function renumber() {
  const items = Array.from(dom.repeater.querySelectorAll(":scope > .repeater-item"));
  items.forEach((item, index) => {
    const idx = item.querySelector(":scope > .repeater-head > .idx");
    const title = item.querySelector(":scope > .repeater-head > .title");
    if (idx) idx.textContent = String(index + 1).padStart(2, "0");
    if (title) title.textContent = `场次 ${index + 1}`;
  });
}

function addSession(session = {}) {
  dom.repeater.append(sessionBlock(session));
  renumber();
  syncEmpty();
}

function syncEmpty() {
  const has = dom.repeater.querySelector(":scope > .repeater-item") != null;
  dom.sessionsEmpty.classList.toggle("hidden", has);
}

/* ------------------------------------------------------------------ */
/* 采集与校验                                                          */
/* ------------------------------------------------------------------ */

function collect() {
  const errors = [];
  let firstInput = null;

  const need = (input, label) => {
    const value = input.value.trim();
    if (!value) {
      errors.push(`请填写${label}`);
      markField(input, `请填写${label}`);
      if (!firstInput) firstInput = input;
    }
    return value;
  };

  const title = need(dom.titleInput, "活动名称");
  const type = need(dom.typeSelect, "活动类型");
  const city = need(dom.cityInput, "城市");
  const venue = need(dom.venueInput, "场地");

  const sessions = [];
  const sessionItems = Array.from(dom.repeater.querySelectorAll(":scope > .repeater-item"));

  if (!sessionItems.length) {
    errors.push("至少需要添加一个场次");
  }

  sessionItems.forEach((item, index) => {
    const label = `第 ${index + 1} 个场次`;
    const get = (key) => item.querySelector(`.repeater-body [data-f="${key}"]`);
    const nameInput = get("name");
    const startInput = get("start_time");
    const endInput = get("end_time");
    const deadlineInput = get("signup_deadline");
    const checkinStartInput = get("checkin_start");
    const checkinEndInput = get("checkin_end");

    const name = nameInput.value.trim();
    if (!name) {
      errors.push(`${label}：请填写场次名称`);
      markField(nameInput, "请填写场次名称");
      if (!firstInput) firstInput = nameInput;
    }

    const startIso = fromInputValue(startInput.value);
    const endIso = fromInputValue(endInput.value);
    if (!startIso) {
      errors.push(`${label}：请选择开始时间`);
      markField(startInput, "请选择开始时间");
      if (!firstInput) firstInput = startInput;
    }
    if (!endIso) {
      errors.push(`${label}：请选择结束时间`);
      markField(endInput, "请选择结束时间");
      if (!firstInput) firstInput = endInput;
    }
    if (startIso && endIso && endIso <= startIso) {
      errors.push(`${label}：结束时间必须晚于开始时间`);
      markField(endInput, "结束时间必须晚于开始时间");
      if (!firstInput) firstInput = endInput;
    }
    if (deadlineInput.value) {
      const deadlineIso = fromInputValue(deadlineInput.value);
      if (!deadlineIso) {
        errors.push(`${label}：报名截止时间不合法`);
        markField(deadlineInput, "时间不合法");
      } else if (startIso && deadlineIso > startIso) {
        errors.push(`${label}：报名截止时间不能晚于场次开始时间`);
        markField(deadlineInput, "报名截止应早于场次开始");
      }
    }
    if (checkinStartInput.value && checkinEndInput.value) {
      const a = fromInputValue(checkinStartInput.value);
      const b = fromInputValue(checkinEndInput.value);
      if (!a || !b) {
        errors.push(`${label}：检票时间不合法`);
      } else if (a >= b) {
        errors.push(`${label}：检票结束时间必须晚于检票开始时间`);
        markField(checkinEndInput, "检票结束必须晚于开始");
      }
    }

    const tickets = [];
    const rows = Array.from(item.querySelectorAll("[data-ticket]"));
    if (!rows.length) errors.push(`${label}：至少需要一个票种`);

    rows.forEach((row, ticketIndex) => {
      const rowLabel = `${label}的票种 ${ticketIndex + 1}`;
      const nameEl = row.querySelector('[data-f="name"]');
      const priceEl = row.querySelector('[data-f="price"]');
      const quotaEl = row.querySelector('[data-f="quota"]');

      const ticketName = nameEl.value.trim();
      if (!ticketName) {
        errors.push(`${rowLabel}：请填写票种名称`);
        markField(nameEl, "请填写票种名称");
        if (!firstInput) firstInput = nameEl;
      }

      const priceNumber = priceEl.value === "" ? NaN : Number(priceEl.value);
      if (!Number.isFinite(priceNumber) || priceNumber < 0) {
        errors.push(`${rowLabel}：价格必须是不小于 0 的数字`);
        markField(priceEl, "价格必须 ≥ 0");
        if (!firstInput) firstInput = priceEl;
      }

      const quotaNumber = quotaEl.value === "" ? NaN : Number(quotaEl.value);
      if (!Number.isInteger(quotaNumber) || quotaNumber <= 0) {
        errors.push(`${rowLabel}：名额必须是大于 0 的整数`);
        markField(quotaEl, "名额必须 > 0");
        if (!firstInput) firstInput = quotaEl;
      }

      const ticket = {
        name: ticketName,
        price_cents: Number.isFinite(priceNumber) ? Math.round(priceNumber * 100) : 0,
        quota: Number.isInteger(quotaNumber) ? quotaNumber : 0,
      };
      if (row.dataset.id) ticket.id = Number(row.dataset.id);
      tickets.push(ticket);
    });

    const session = {
      name,
      start_time: startIso,
      end_time: endIso,
      signup_deadline: fromInputValue(deadlineInput.value),
      checkin_start: fromInputValue(checkinStartInput.value),
      checkin_end: fromInputValue(checkinEndInput.value),
      ticket_types: tickets,
    };
    if (item.dataset.id) session.id = Number(item.dataset.id);
    sessions.push(session);
  });

  if (errors.length) {
    showErrors(errors, firstInput);
    return null;
  }

  const payload = {
    title, type, city, venue,
    description: dom.descInput.value.trim(),
    cover_color: /^#[0-9a-fA-F]{6}$/.test(dom.coverColor.value) ? dom.coverColor.value : "#1d4ed8",
    promo_paid: dom.promoPaid.checked ? 1 : 0,
    sessions,
  };
  if (state.version != null) payload.expected_version = state.version;
  return payload;
}

/* ------------------------------------------------------------------ */
/* 加载与保存                                                          */
/* ------------------------------------------------------------------ */

function fillForm(event) {
  dom.titleInput.value = event.title || "";
  dom.cityInput.value = event.city || "";
  dom.venueInput.value = event.venue || "";
  dom.descInput.value = event.description || "";
  dom.coverColor.value = /^#[0-9a-fA-F]{6}$/.test(event.cover_color || "") ? event.cover_color : "#1d4ed8";
  dom.promoPaid.checked = Boolean(Number(event.promo_paid));

  const type = event.type || "";
  if (type && !Array.from(dom.typeSelect.options).some((opt) => opt.value === type)) {
    dom.typeSelect.append(el("option", { value: type, text: type }));
  }
  dom.typeSelect.value = type;

  clear(dom.repeater);
  const sessions = Array.isArray(event.sessions) ? event.sessions : [];
  if (!sessions.length) addSession({});
  else for (const session of sessions) addSession(session);

  const meta = statusMeta("event", event.status);
  clear(dom.statusHint);
  dom.statusHint.append(el("span", { class: `badge badge-${meta.tone}`, text: meta.label }));
  if (event.status === "REJECTED" && event.reject_reason) {
    dom.pageSub.textContent = `该活动曾被驳回：${event.reject_reason}。修改后可重新提交审核。`;
  } else if (event.status === "PENDING_REVIEW") {
    dom.pageSub.textContent = "活动正在审核中，撤回后才可继续编辑。";
  }
}

async function load() {
  if (state.eventId == null) return;
  state.loading = true;
  renderState(dom.pageState, { kind: "loading", title: "正在加载活动…" });
  dom.form.classList.add("hidden");
  try {
    const data = await get(`/api/events/${encodeURIComponent(state.eventId)}`);
    const event = (data && (data.event || data)) || {};
    state.version = event.version != null ? event.version : null;
    state.status = event.status || null;
    fillForm(event);
    clear(dom.pageState);
    dom.form.classList.remove("hidden");
    dom.saveBtn.textContent = "保存修改";
  } catch (err) {
    renderState(dom.pageState, {
      kind: "error",
      title: "无法加载活动",
      desc: errorText(err),
      actionText: "返回活动管理",
      onAction: () => window.location.assign("/organizer/events"),
    });
  } finally {
    state.loading = false;
  }
}

async function save(button) {
  if (state.loading) return;
  clearFieldErrors();
  const payload = collect();
  if (!payload) {
    toastErr("请先修正表单中的错误");
    return;
  }

  setBusy(button, true, "保存中…");
  try {
    if (state.eventId == null) {
      await post("/api/events", payload);
      toastOk("活动已保存为草稿。");
    } else {
      const path = `/api/events/${encodeURIComponent(state.eventId)}`;
      try {
        await put(path, payload);
      } catch (err) {
        if (err && (err.status === 409 || err.code === "STATE_CONFLICT")) {
          const ok = await confirmDialog({
            title: "活动已被修改",
            message: "该活动在别处被修改过，继续保存会覆盖最新内容。是否刷新页面后重试？",
            confirmText: "刷新页面",
          });
          if (ok) window.location.reload();
          return;
        }
        throw err;
      }
      toastOk("修改已保存。");
    }
    window.setTimeout(() => window.location.assign("/organizer/events"), 350);
  } catch (err) {
    applyServerErrors(err);
    toastErr(errorText(err));
  } finally {
    setBusy(button, false);
  }
}

function init() {
  Object.assign(dom, {
    pageTitle: qs("#pageTitle"),
    pageSub: qs("#pageSub"),
    statusHint: qs("#statusHint"),
    backLink: qs("#backLink"),
    pageState: qs("#pageState"),
    form: qs("#eventForm"),
    titleInput: qs("#titleInput"),
    typeSelect: qs("#typeSelect"),
    cityInput: qs("#cityInput"),
    venueInput: qs("#venueInput"),
    descInput: qs("#descInput"),
    coverColor: qs("#coverColor"),
    promoPaid: qs("#promoPaid"),
    repeater: qs("#sessionsRepeater"),
    sessionsEmpty: qs("#sessionsEmpty"),
    addSessionBtn: qs("#addSessionBtn"),
    formError: qs("#formError"),
    saveBtn: qs("#saveBtn"),
  });

  const match = window.location.pathname.match(/\/organizer\/events\/(\d+)\/edit\/?$/);
  state.eventId = match ? Number(match[1]) : null;

  if (state.eventId == null) {
    dom.pageTitle.textContent = "新建活动";
    addSession({});
  } else {
    dom.pageTitle.textContent = "编辑活动";
    dom.backLink.href = "/organizer/events";
    load();
  }

  dom.addSessionBtn.addEventListener("click", () => addSession({}));

  dom.form.addEventListener("submit", (event) => {
    event.preventDefault();
    save(dom.saveBtn);
  });

  dom.form.addEventListener("input", (event) => {
    const target = event.target;
    if (!(target instanceof HTMLElement)) return;
    if (target.classList.contains("is-invalid")) {
      target.classList.remove("is-invalid");
      const host = target.closest(".field");
      const err = host && host.querySelector(":scope > .err");
      if (err) err.remove();
    }
  });
}

export { init };
document.addEventListener("DOMContentLoaded", init, { once: true });
