/**
 * tickets.js —— 电子票卡片：二维码占位（/api/tickets/<id>/qrcode）、票号文本、状态筛选。
 */

import { get, errorText } from "./api.js";
import {
  qs, el, clear, parseTime, fmtRange, fmtDateTime, fmtMoney, statusMeta,
  renderState, normalizeTicket, normalizeRegistration, toastErr,
} from "./ui.js";

const FILTERS = [
  { key: "ALL", label: "全部", test: () => true },
  { key: "VALID", label: "有效", test: (t) => String(t.status || "VALID").toUpperCase() === "VALID" },
  { key: "USED", label: "已检票", test: (t) => String(t.status).toUpperCase() === "USED" || t.registration_status === "CHECKED_IN" },
  { key: "INVALID", label: "已失效", test: (t) => ["CANCELLED", "EXPIRED", "REFUNDED"].includes(String(t.status).toUpperCase()) },
];

const state = { tickets: [], filter: "VALID", loading: false };
const dom = {};

function badgeNode(status) {
  const meta = statusMeta("ticket", status);
  return el("span", { class: `badge badge-${meta.tone}`, text: meta.label });
}

function qrBox(ticket) {
  const box = el("div", { class: "qr-box" });
  if (ticket.id != null) {
    const img = el("img", {
      alt: `电子票 ${ticket.ticket_no || ""} 的二维码`,
      src: `/api/tickets/${encodeURIComponent(ticket.id)}/qrcode`,
    });
    img.addEventListener("error", () => box.classList.add("is-fallback"), { once: true });
    box.append(img);
  } else {
    box.classList.add("is-fallback");
  }
  box.append(el("div", { class: "qr-fallback", text: ticket.ticket_no || "二维码待生成" }));
  return box;
}

function buildCard(ticket) {
  const start = parseTime(ticket.session_start_time);
  const eventTitle = ticket.event_title || "未命名活动";
  const valid = String(ticket.status || "VALID").toUpperCase() === "VALID";
  const typeName = ticket.ticket_type_name || ticket.type_name || "";
  const price = ticket.price_cents;

  const top = el("div", { class: "tc-top" },
    el("div", { class: "grow" },
      el("div", { class: "tc-kind", text: valid ? "ADMIT ONE · 电子票" : "E-TICKET · 不可入场" }),
      el("div", { class: "tc-title", text: eventTitle }),
      el("div", { class: "tc-meta", text: [ticket.session_name, start ? fmtRange(ticket.session_start_time, ticket.session_end_time) : ""].filter(Boolean).join(" · ") || "场次待定" }),
    ),
    el("div", { class: "tc-status" }, badgeNode(ticket.status || "VALID")),
  );

  const info = el("div", { class: "tc-info" });
  const addRow = (key, value, mono = false) => {
    if (!value) return;
    info.append(el("div", { class: "tc-row" },
      el("div", { class: "k", text: key }),
      el("div", { class: `v${mono ? " mono" : ""}`, text: value }),
    ));
  };
  addRow("票号", ticket.ticket_no || "—", true);
  addRow("票种", typeName || "标准票");
  addRow("场地", ticket.event_venue || "—");
  addRow("票价", price != null ? fmtMoney(price) : "");
  addRow("发票时间", ticket.issued_at ? fmtDateTime(ticket.issued_at) : "");

  const qr = el("div", { class: "tc-qr" },
    qrBox(ticket),
    el("div", { class: "qr-token", text: ticket.qr_token || ticket.ticket_no || "" }),
  );

  const foot = el("div", { class: "row", style: "padding:0 22px 20px;gap:8px" },
    ticket.event_id != null
      ? el("a", { class: "btn btn-ghost btn-sm", href: `/events/${encodeURIComponent(ticket.event_id)}`, text: "活动详情" })
      : null,
    el("a", { class: "btn btn-ghost btn-sm", href: "/me/registrations", text: "报名记录" }),
    el("span", { class: "text-xs", style: "margin-left:auto;color:#7f8ba1", text: valid ? "入场时请调高屏幕亮度" : "此票已不可入场" }),
  );

  return el("div", { class: "ticket-card", style: `background:linear-gradient(150deg, ${ticket.event_cover_color || "#16213a"} 0%, #16213a 100%)` },
    top,
    el("div", { class: "tc-divider" }),
    el("div", { class: "tc-bottom" }, info, qr),
    foot,
  );
}

function counts() {
  const result = { ALL: state.tickets.length, VALID: 0, USED: 0, INVALID: 0 };
  for (const ticket of state.tickets) {
    if (FILTERS[1].test(ticket)) result.VALID += 1;
    else if (FILTERS[2].test(ticket)) result.USED += 1;
    else result.INVALID += 1;
  }
  return result;
}

function renderFilters() {
  const numbers = counts();
  clear(dom.chips);
  for (const filter of FILTERS) {
    dom.chips.append(el("button", {
      class: `chip${state.filter === filter.key ? " active" : ""}`,
      type: "button",
      text: `${filter.label} ${numbers[filter.key] ?? 0}`,
      "aria-pressed": state.filter === filter.key ? "true" : "false",
      on: {
        click: () => {
          state.filter = filter.key;
          renderFilters();
          renderGrid();
        },
      },
    }));
  }
}

function renderGrid() {
  const filter = FILTERS.find((f) => f.key === state.filter) || FILTERS[0];
  const items = state.tickets.filter(filter.test);
  dom.ticketCount.textContent = `共 ${items.length} 张${state.filter === "ALL" ? "" : `（${filter.label}）`}`;

  if (!items.length) {
    dom.grid.classList.add("hidden");
    renderState(dom.state, {
      kind: "empty",
      title: state.tickets.length ? "该状态下没有电子票" : "还没有电子票",
      desc: state.tickets.length ? "切换上方筛选查看其他状态的电子票。" : "报名并确认后，电子票会自动出现在这里。",
      actionText: "发现活动",
      onAction: () => window.location.assign("/"),
    });
    return;
  }

  clear(dom.state);
  dom.grid.classList.remove("hidden");
  clear(dom.grid);
  const sorted = items.slice().sort((a, b) => {
    const order = { VALID: 0, USED: 1 };
    const diff = (order[String(a.status || "VALID").toUpperCase()] ?? 2) - (order[String(b.status || "VALID").toUpperCase()] ?? 2);
    if (diff !== 0) return diff;
    return (parseTime(a.session_start_time)?.getTime() || 0) - (parseTime(b.session_start_time)?.getTime() || 0);
  });
  for (const ticket of sorted) dom.grid.append(buildCard(ticket));
}

async function load() {
  if (state.loading) return;
  state.loading = true;
  dom.grid.classList.add("hidden");
  renderState(dom.state, { kind: "loading", title: "正在加载电子票…" });
  try {
    const [ticketData, regData] = await Promise.all([
      get("/api/tickets/mine"),
      get("/api/registrations/mine").catch(() => null),
    ]);
    const rawTickets = (ticketData && (ticketData.items || ticketData.tickets)) || (Array.isArray(ticketData) ? ticketData : []);

    const regMap = new Map();
    if (regData) {
      const rawRegs = (regData.items || regData.registrations) || (Array.isArray(regData) ? regData : []);
      for (const raw of rawRegs) {
        const reg = normalizeRegistration(raw);
        if (reg && reg.id != null) {
          regMap.set(String(reg.id), {
            ticket_type_name: reg.ticket_type?.name || "",
            price_cents: reg.ticket_type?.price_cents,
            registration_status: reg.status,
          });
        }
      }
    }

    state.tickets = rawTickets.map((raw) => {
      const ticket = normalizeTicket(raw);
      const extra = regMap.get(String(ticket.registration_id));
      if (extra) {
        ticket.ticket_type_name = ticket.ticket_type_name || extra.ticket_type_name;
        if (ticket.price_cents == null) ticket.price_cents = extra.price_cents;
        ticket.registration_status = ticket.registration_status || extra.registration_status;
      }
      return ticket;
    }).filter((ticket) => ticket && ticket.ticket_no);

    const hasValid = state.tickets.some(FILTERS[1].test);
    if (!state.tickets.length) state.filter = "ALL";
    else if (!hasValid) state.filter = "ALL";
    renderFilters();
    renderGrid();
  } catch (err) {
    dom.grid.classList.add("hidden");
    renderState(dom.state, {
      kind: "error",
      title: "电子票加载失败",
      desc: errorText(err),
      actionText: "重新加载",
      onAction: load,
    });
    toastErr(errorText(err));
  } finally {
    state.loading = false;
  }
}

function init() {
  Object.assign(dom, {
    chips: qs("#filterChips"),
    ticketCount: qs("#ticketCount"),
    grid: qs("#ticketGrid"),
    state: qs("#ticketsState"),
    refreshBtn: qs("#refreshBtn"),
  });
  dom.refreshBtn.addEventListener("click", load);
  load();
}

export { init };
document.addEventListener("DOMContentLoaded", init, { once: true });
