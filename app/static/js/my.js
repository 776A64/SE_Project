/**
 * my.js —— 我的报名：状态筛选、服务端 expires_at 倒计时、确认/取消、票号与二维码。
 */

import { get, post, del, errorText } from "./api.js";
import {
  qs, el, clear, parseTime, fmtMoney, fmtRange, fmtDateTime, fmtRelative, fmtCountdown,
  statusMeta, renderState, toastOk, toastErr, confirmDialog, setBusy,
  normalizeRegistration, normalizeTicket,
} from "./ui.js";

const FILTERS = [
  { key: "ALL", label: "全部" },
  { key: "PENDING", label: "待确认" },
  { key: "CONFIRMED", label: "已确认" },
  { key: "CANCELLED", label: "已取消" },
];

const state = {
  items: [],
  tickets: new Map(),
  filter: "ALL",
  timer: null,
  expiring: new Set(),
  loading: false,
};

const dom = {};

function readFilter() {
  const value = (new URLSearchParams(window.location.search).get("status") || "ALL").toUpperCase();
  state.filter = FILTERS.some((f) => f.key === value) ? value : "ALL";
}

function syncFilter() {
  const params = new URLSearchParams(window.location.search);
  if (state.filter === "ALL") params.delete("status");
  else params.set("status", state.filter);
  const query = params.toString();
  window.history.replaceState(null, "", `${window.location.pathname}${query ? `?${query}` : ""}`);
}

function badgeNode(kind, status) {
  const meta = statusMeta(kind, status);
  return el("span", { class: `badge badge-${meta.tone}`, text: meta.label });
}

function matches(reg) {
  if (state.filter === "ALL") return true;
  if (state.filter === "CONFIRMED") return ["CONFIRMED", "CHECKED_IN", "NO_SHOW"].includes(reg.status);
  if (state.filter === "CANCELLED") return ["CANCELLED", "EXPIRED"].includes(reg.status);
  return reg.status === state.filter;
}

function counts() {
  const result = { ALL: state.items.length, PENDING: 0, CONFIRMED: 0, CANCELLED: 0 };
  let checked = 0;
  let cancelled = 0;
  for (const reg of state.items) {
    if (reg.status === "PENDING") result.PENDING += 1;
    else if (["CONFIRMED", "CHECKED_IN", "NO_SHOW"].includes(reg.status)) result.CONFIRMED += 1;
    else result.CANCELLED += 1;
    if (reg.status === "CHECKED_IN") checked += 1;
    if (["CANCELLED", "EXPIRED"].includes(reg.status)) cancelled += 1;
  }
  dom.statPending.textContent = String(result.PENDING);
  dom.statConfirmed.textContent = String(result.CONFIRMED);
  dom.statChecked.textContent = String(checked);
  dom.statCancelled.textContent = String(cancelled);
  return result;
}

function renderFilters() {
  const numbers = counts();
  clear(dom.regFilters);
  for (const filter of FILTERS) {
    dom.regFilters.append(el("button", {
      class: `chip${state.filter === filter.key ? " active" : ""}`,
      type: "button",
      "aria-pressed": state.filter === filter.key ? "true" : "false",
      text: `${filter.label} ${numbers[filter.key] ?? 0}`,
      on: {
        click: () => {
          state.filter = filter.key;
          syncFilter();
          renderFilters();
          renderList();
        },
      },
    }));
  }
}

function ticketQr(ticket) {
  const box = el("div", { class: "qr-inline", title: ticket.ticket_no || "" });
  const img = el("img", {
    alt: `电子票 ${ticket.ticket_no || ""} 的二维码`,
    src: `/api/tickets/${encodeURIComponent(ticket.id)}/qrcode`,
  });
  img.addEventListener("error", () => box.classList.add("is-fallback"), { once: true });
  const fallback = el("div", { class: "qr-fallback", text: ticket.ticket_no || ticket.qr_token || "电子票" });
  box.append(img, fallback);
  return box;
}

function countdownCell(reg) {
  const expires = parseTime(reg.expires_at);
  if (!expires) {
    return el("div", { class: "text-warn text-xs", text: "请尽快确认" });
  }
  const node = el("div", {
    class: "countdown countdown-sm",
    "data-expires": String(expires.getTime()),
    text: fmtCountdown(expires.getTime() - Date.now()),
  });
  node.classList.toggle("is-urgent", expires.getTime() - Date.now() <= 60000);
  return el("div", { class: "stack", style: "gap:2px;align-items:flex-end" },
    el("div", { class: "text-xs text-muted", text: "剩余确认时间" }),
    node,
  );
}

function actionsFor(reg) {
  if (reg.status === "PENDING") {
    const confirmBtn = el("button", {
      class: "btn btn-green btn-sm", type: "button", text: "确认报名",
      on: { click: () => confirmRegistration(reg, confirmBtn) },
    });
    const cancelBtn = el("button", {
      class: "btn btn-danger-ghost btn-sm", type: "button", text: "取消",
      on: { click: () => cancelRegistration(reg, cancelBtn) },
    });
    return el("div", { class: "row" }, confirmBtn, cancelBtn);
  }
  if (["CONFIRMED", "CHECKED_IN", "NO_SHOW"].includes(reg.status)) {
    return el("div", { class: "row" },
      el("a", { class: "btn btn-ghost btn-sm", href: "/me/tickets", text: "查看电子票" }),
    );
  }
  return null;
}

function renderRow(reg, index) {
  const event = reg.event || {};
  const session = reg.session || {};
  const ticket = reg.ticket || state.tickets.get(String(reg.id)) || null;
  const type = reg.ticket_type || {};

  const title = el("div", { class: "name", text: event.title || "未命名活动" });
  const subParts = [
    session.name || "",
    session.start_time ? fmtRange(session.start_time, session.end_time) : "",
    event.city || "",
  ].filter(Boolean);
  const sub = el("div", { class: "sub", text: subParts.join(" · ") || "场次信息待确认" });

  const tagRow = el("div", { class: "row wrap mt-8" },
    badgeNode("registration", reg.status),
    type.name ? el("span", { class: "badge badge-muted", text: type.name }) : null,
    type.price_cents != null && fmtMoney(type.price_cents) !== type.name
      ? el("span", { class: "text-xs text-muted", text: fmtMoney(type.price_cents) })
      : null,
    reg.created_at ? el("span", { class: "text-xs text-muted", text: `报名于 ${fmtRelative(reg.created_at)}` }) : null,
    reg.status === "CANCELLED" && reg.cancel_reason
      ? el("span", { class: "text-xs text-muted", text: `原因：${reg.cancel_reason}` })
      : null,
  );

  const side = el("div", { class: "stack", style: "gap:8px;align-items:flex-end" });
  if (reg.status === "PENDING") side.append(countdownCell(reg));
  const ticketValid = Boolean(ticket) && ["CONFIRMED", "CHECKED_IN"].includes(reg.status)
    && !["CANCELLED", "REFUNDED"].includes(ticket.status);
  if (ticketValid) {
    side.append(el("div", { class: "row" },
      el("div", { class: "stack", style: "gap:2px;align-items:flex-end" },
        el("div", { class: "text-xs text-muted", text: "票号" }),
        el("div", { class: "mono text-xs text-strong", text: ticket.ticket_no || "—" }),
      ),
      ticket.id ? ticketQr(ticket) : null,
    ));
  } else if (["CONFIRMED", "CHECKED_IN"].includes(reg.status)) {
    side.append(el("div", { class: "text-xs text-muted", text: "电子票生成中…" }));
  } else if (["CANCELLED", "EXPIRED", "NO_SHOW"].includes(reg.status)) {
    side.append(el("div", { class: "text-xs text-muted", text: "该报名已失效，电子票不可用" }));
  }
  const actions = actionsFor(reg);
  if (actions) side.append(actions);

  return el("div", { class: "list-row" },
    el("span", { class: "idx", text: String(index + 1).padStart(2, "0") }),
    el("div", { class: "grow" }, title, sub, tagRow),
    side,
  );
}

function renderList() {
  const filtered = state.items
    .filter(matches)
    .slice()
    .sort((a, b) => {
      const order = { PENDING: 0, CONFIRMED: 1, CHECKED_IN: 2, NO_SHOW: 3, EXPIRED: 4, CANCELLED: 5 };
      const diff = (order[a.status] ?? 9) - (order[b.status] ?? 9);
      if (diff !== 0) return diff;
      return (parseTime(b.created_at)?.getTime() || 0) - (parseTime(a.created_at)?.getTime() || 0);
    });

  dom.regCount.textContent = `共 ${filtered.length} 条${state.filter === "ALL" ? "" : "（已筛选）"}`;
  if (!filtered.length) {
    dom.regList.classList.add("hidden");
    renderState(dom.regState, {
      kind: "empty",
      title: state.items.length ? "该状态下没有报名" : "还没有报名记录",
      desc: state.items.length ? "换一个状态看看，或者去发现新的活动。" : "挑一场喜欢的现场，报名后电子票会出现在这里。",
      actionText: "发现活动",
      onAction: () => window.location.assign("/"),
    });
    return;
  }

  clear(dom.regState);
  dom.regList.classList.remove("hidden");
  clear(dom.regList);
  filtered.forEach((reg, index) => dom.regList.append(renderRow(reg, index)));
}

function tick() {
  let needsReload = false;
  for (const node of dom.regList.querySelectorAll("[data-expires]")) {
    const expires = Number(node.dataset.expires);
    const left = expires - Date.now();
    node.textContent = fmtCountdown(left);
    node.classList.toggle("is-urgent", left <= 60000);
    if (left <= 0 && !state.expiring.has(expires)) {
      state.expiring.add(expires);
      needsReload = true;
    }
  }
  if (needsReload) {
    window.setTimeout(() => load({ silent: true }), 600);
  }
}

async function confirmRegistration(reg, button) {
  const ok = await confirmDialog({
    title: "确认报名",
    message: `确认后将正式出票：${reg.event?.title || "该活动"}。是否继续？`,
    confirmText: "确认出票",
  });
  if (!ok) return;
  setBusy(button, true, "确认中…");
  try {
    await post(`/api/registrations/${reg.id}/confirm`, {});
    toastOk("确认成功，电子票已生成。");
    await load({ silent: true });
  } catch (err) {
    toastErr(errorText(err));
    await load({ silent: true });
  } finally {
    setBusy(button, false);
  }
}

async function cancelRegistration(reg, button) {
  const ok = await confirmDialog({
    title: "取消报名",
    message: "取消后名额会释放给其他人，已出的电子票将失效。确定取消吗？",
    confirmText: "确定取消",
    danger: true,
  });
  if (!ok) return;
  setBusy(button, true, "取消中…");
  try {
    await post(`/api/registrations/${reg.id}/cancel`, {});
    toastOk("报名已取消。");
    await load({ silent: true });
  } catch (err) {
    toastErr(errorText(err));
  } finally {
    setBusy(button, false);
  }
}

function renderWaitlist(items) {
  if (!items.length) {
    dom.waitlistSection.classList.add("hidden");
    return;
  }
  dom.waitlistSection.classList.remove("hidden");
  dom.waitlistHint.textContent = `共 ${items.length} 条`;
  clear(dom.waitlistList);
  items.forEach((entry, index) => {
    const cancelBtn = el("button", {
      class: "btn btn-danger-ghost btn-sm", type: "button", text: "取消候补",
      on: {
        click: async () => {
          const ok = await confirmDialog({ title: "取消候补", message: "确定不再等待这个场次的名额了吗？", confirmText: "取消候补", danger: true });
          if (!ok) return;
          setBusy(cancelBtn, true, "处理中…");
          try {
            await del(`/api/waitlist/${entry.id}`);
            toastOk("已取消候补。");
            await loadWaitlist();
          } catch (err) {
            toastErr(errorText(err));
          } finally {
            setBusy(cancelBtn, false);
          }
        },
      },
    });
    dom.waitlistList.append(el("div", { class: "list-row" },
      el("span", { class: "idx", text: String(index + 1).padStart(2, "0") }),
      el("div", { class: "grow" },
        el("div", { class: "name", text: entry.event_title || entry.event?.title || "候补活动" }),
        el("div", { class: "sub", text: [entry.session_name, entry.ticket_type_name, entry.joined_at ? `加入于 ${fmtDateTime(entry.joined_at)}` : ""].filter(Boolean).join(" · ") }),
      ),
      el("div", { class: "row" }, badgeNode("waitlist", entry.status), cancelBtn),
    ));
  });
}

async function loadWaitlist() {
  try {
    const data = await get("/api/waitlist/mine");
    const items = (data && (data.items || data.waitlist)) || (Array.isArray(data) ? data : []);
    renderWaitlist(items.filter((item) => !item.status || ["WAITING", "PENDING"].includes(item.status)));
  } catch (err) {
    dom.waitlistSection.classList.add("hidden");
  }
}

async function load({ silent = false } = {}) {
  if (state.loading) return;
  state.loading = true;
  if (!silent) {
    dom.regList.classList.add("hidden");
    renderState(dom.regState, { kind: "loading", title: "正在加载报名记录…" });
  }
  try {
    const [regData, ticketData] = await Promise.all([
      get("/api/registrations/mine"),
      get("/api/tickets/mine").catch(() => null),
    ]);
    const rawItems = (regData && (regData.items || regData.registrations)) || (Array.isArray(regData) ? regData : []);
    state.items = rawItems.map(normalizeRegistration).filter(Boolean);

    state.tickets = new Map();
    if (ticketData) {
      const ticketItems = (ticketData.items || ticketData.tickets) || (Array.isArray(ticketData) ? ticketData : []);
      for (const raw of ticketItems) {
        const ticket = normalizeTicket(raw);
        if (ticket && ticket.registration_id != null) state.tickets.set(String(ticket.registration_id), ticket);
      }
    }
    state.expiring.clear();
    renderFilters();
    renderList();
    await loadWaitlist();
  } catch (err) {
    dom.regList.classList.add("hidden");
    renderState(dom.regState, {
      kind: "error",
      title: "报名记录加载失败",
      desc: errorText(err),
      actionText: "重新加载",
      onAction: () => load(),
    });
  } finally {
    state.loading = false;
  }
}

function init() {
  Object.assign(dom, {
    refreshBtn: qs("#refreshBtn"),
    statPending: qs("#statPending"),
    statConfirmed: qs("#statConfirmed"),
    statChecked: qs("#statChecked"),
    statCancelled: qs("#statCancelled"),
    regCount: qs("#regCount"),
    regFilters: qs("#regFilters"),
    regList: qs("#regList"),
    regState: qs("#regState"),
    waitlistSection: qs("#waitlistSection"),
    waitlistHint: qs("#waitlistHint"),
    waitlistList: qs("#waitlistList"),
  });

  readFilter();
  dom.refreshBtn.addEventListener("click", () => load());
  if (state.timer) clearInterval(state.timer);
  state.timer = setInterval(tick, 1000);
  load();
}

export { init };
document.addEventListener("DOMContentLoaded", init, { once: true });
