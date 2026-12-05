/**
 * list.js —— 活动列表：筛选条件与 URL query 双向同步、卡片网格、分页、空/错/加载态。
 */

import { get, errorText } from "./api.js";
import {
  qs, el, clear, fmtMoney, parseTime, normalizeEvent, renderState, skeletonCards,
  renderPager, debounce, toastErr,
} from "./ui.js";

const TYPES = ["音乐节", "戏剧", "放映", "市集", "论坛", "摄影"];
const SORT_VALUES = ["recommend", "time_asc", "time_desc", "price_asc", "price_desc", "newest"];
const PAGE_SIZE = 12;

const state = {
  keyword: "",
  type: "",
  city: "",
  date_from: "",
  date_to: "",
  has_tickets: "",
  sort: "recommend",
  page: 1,
};

const dom = {};

function readUrl() {
  const params = new URLSearchParams(window.location.search);
  state.keyword = params.get("keyword") || "";
  state.type = params.get("type") || "";
  state.city = params.get("city") || "";
  state.date_from = params.get("date_from") || "";
  state.date_to = params.get("date_to") || "";
  state.has_tickets = params.get("has_tickets") === "1" || params.get("has_tickets") === "true" ? "1" : "";
  state.sort = SORT_VALUES.includes(params.get("sort")) ? params.get("sort") : "recommend";
  const page = Number(params.get("page"));
  state.page = Number.isFinite(page) && page > 0 ? Math.floor(page) : 1;
}

function syncUrl() {
  const params = new URLSearchParams();
  if (state.keyword) params.set("keyword", state.keyword);
  if (state.type) params.set("type", state.type);
  if (state.city) params.set("city", state.city);
  if (state.date_from) params.set("date_from", state.date_from);
  if (state.date_to) params.set("date_to", state.date_to);
  if (state.has_tickets) params.set("has_tickets", "1");
  if (state.sort && state.sort !== "recommend") params.set("sort", state.sort);
  if (state.page > 1) params.set("page", String(state.page));
  const query = params.toString();
  window.history.replaceState(null, "", `${window.location.pathname}${query ? `?${query}` : ""}`);
}

function fillForm() {
  dom.keyword.value = state.keyword;
  dom.city.value = state.city;
  dom.dateFrom.value = state.date_from;
  dom.dateTo.value = state.date_to;
  dom.hasTickets.checked = Boolean(state.has_tickets);
  dom.sort.value = state.sort;
}

function renderChips() {
  clear(dom.chips);
  const make = (label, value) => el("button", {
    class: `chip${state.type === value ? " active" : ""}`,
    type: "button",
    text: label,
    "aria-pressed": state.type === value ? "true" : "false",
    on: {
      click: () => {
        state.type = value;
        state.page = 1;
        renderChips();
        syncUrl();
        load();
      },
    },
  });
  dom.chips.append(make("全部", ""));
  for (const type of TYPES) dom.chips.append(make(type, type));
}

function monthCn(date) {
  const month = new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", month: "numeric" }).format(date);
  return `${month.replace(/\D/g, "")}月`;
}

function weekdayCn(date) {
  return new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", weekday: "short" }).format(date);
}

function dayOf(date) {
  return new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Shanghai", day: "2-digit" }).format(date);
}

function buildCard(event) {
  const date = parseTime(event.next_session_at);
  const gradient = `linear-gradient(135deg, ${event.cover_color || "#16213a"} 0%, #16213a 100%)`;

  let stock = null;
  if (event.available != null && event.available !== "") {
    const count = Number(event.available);
    stock = el("span", {
      class: `stock${count <= 0 ? " is-soldout" : ""}`,
      text: count > 0 ? `余票 ${count}` : "已售罄",
    });
  }

  const price = event.min_price_cents == null
    ? el("span", { class: "event-price", text: "价格待定" })
    : Number(event.min_price_cents) === 0
      ? el("span", { class: "event-price", text: "免费" })
      : el("span", { class: "event-price" }, fmtMoney(event.min_price_cents), el("small", { text: " 起" }));

  return el("a", { class: "event-card", href: `/events/${encodeURIComponent(event.id)}` },
    el("div", { class: "event-poster", style: `background:${gradient}` },
      el("div", { class: "date" }, date ? dayOf(date) : "—", el("span", { text: date ? monthCn(date) : "TBA" })),
      el("div", { class: "kind", text: `${event.type || "活动"} · ${event.city || "城市待定"}` }),
      stock,
    ),
    el("div", { class: "event-card-body" },
      el("div", { class: "event-title", title: event.title, text: event.title }),
      el("div", { class: "event-meta", text: event.venue || "场地待定" }),
      el("div", { class: "event-meta", text: date ? `${monthCn(date)}${dayOf(date)}日 ${weekdayCn(date)} · ${formatClock(date)}` : "时间待定" }),
      el("div", { class: "event-foot" },
        price,
        el("span", { class: "event-deadline", text: event.session_count ? `${event.session_count} 个场次` : "查看详情" }),
      ),
    ),
  );
}

function formatClock(date) {
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai", hour: "2-digit", minute: "2-digit", hour12: false,
  }).format(date);
}

function showLoading() {
  dom.meta.textContent = "加载中…";
  dom.grid.classList.remove("is-empty");
  dom.pager.classList.add("hidden");
  skeletonCards(dom.grid, 6);
}

async function load() {
  showLoading();
  try {
    const data = await get("/api/events", {
      keyword: state.keyword,
      type: state.type,
      city: state.city,
      date_from: state.date_from,
      date_to: state.date_to,
      has_tickets: state.has_tickets,
      sort: state.sort,
      page: state.page,
      page_size: PAGE_SIZE,
    });
    const items = (data && (data.items || data.events || [])) || [];
    const total = Number((data && (data.total ?? items.length)) || 0);
    const pageCount = Number((data && data.page_size) || PAGE_SIZE) || PAGE_SIZE;
    const page = Number((data && data.page) || state.page) || 1;

    if (page !== state.page) state.page = page;
    dom.meta.textContent = total ? `共 ${total} 场活动 · 第 ${page}/${Math.max(1, Math.ceil(total / pageCount))} 页` : "共 0 场活动";
    dom.heroCount.textContent = total > 99 ? "99+" : String(total);

    clear(dom.grid);
    if (!items.length) {
      dom.grid.classList.add("is-empty");
      renderState(dom.grid, {
        kind: "empty",
        title: "没有符合条件的活动",
        desc: "换个关键词或放宽日期筛选，也许下一场就在附近。",
        actionText: "清空筛选",
        onAction: resetFilters,
      });
      dom.pager.classList.add("hidden");
      return;
    }

    dom.grid.classList.remove("is-empty");
    for (const raw of items) dom.grid.append(buildCard(normalizeEvent(raw)));

    renderPager(dom.pager, {
      page,
      pageSize: pageCount,
      total,
      onChange: (next) => {
        state.page = next;
        syncUrl();
        load();
        window.scrollTo({ top: 0, behavior: "smooth" });
      },
    });
  } catch (err) {
    dom.meta.textContent = "加载失败";
    dom.grid.classList.add("is-empty");
    renderState(dom.grid, {
      kind: "error",
      title: "活动列表加载失败",
      desc: errorText(err),
      actionText: "重新加载",
      onAction: load,
    });
  }
}

function resetFilters() {
  Object.assign(state, { keyword: "", type: "", city: "", date_from: "", date_to: "", has_tickets: "", sort: "recommend", page: 1 });
  fillForm();
  renderChips();
  syncUrl();
  load();
}

function applyFilters() {
  state.keyword = dom.keyword.value.trim();
  state.city = dom.city.value.trim();
  state.date_from = dom.dateFrom.value;
  state.date_to = dom.dateTo.value;
  state.has_tickets = dom.hasTickets.checked ? "1" : "";
  state.sort = SORT_VALUES.includes(dom.sort.value) ? dom.sort.value : "recommend";
  state.page = 1;
  syncUrl();
  load();
}

function bind() {
  dom.filterForm.addEventListener("submit", (event) => {
    event.preventDefault();
    applyFilters();
  });
  dom.resetBtn.addEventListener("click", resetFilters);
  dom.sort.addEventListener("change", applyFilters);
  dom.hasTickets.addEventListener("change", applyFilters);
  dom.dateFrom.addEventListener("change", applyFilters);
  dom.dateTo.addEventListener("change", applyFilters);
  dom.keyword.addEventListener("input", debounce(() => {
    if (dom.keyword.value.trim() === state.keyword) return;
    applyFilters();
  }, 450));
  dom.city.addEventListener("input", debounce(() => {
    if (dom.city.value.trim() === state.city) return;
    applyFilters();
  }, 450));

  // 浏览器前进/后退时按 URL 重新加载
  window.addEventListener("popstate", () => {
    readUrl();
    fillForm();
    renderChips();
    load();
  });
}

function init() {
  dom.chips = qs("#typeChips");
  dom.filterForm = qs("#filterForm");
  dom.keyword = qs("#keywordInput");
  dom.city = qs("#cityInput");
  dom.dateFrom = qs("#dateFrom");
  dom.dateTo = qs("#dateTo");
  dom.hasTickets = qs("#hasTickets");
  dom.sort = qs("#sortSelect");
  dom.resetBtn = qs("#resetBtn");
  dom.meta = qs("#resultMeta");
  dom.grid = qs("#eventGrid");
  dom.pager = qs("#pager");
  dom.heroCount = qs("#heroCount");

  readUrl();
  fillForm();
  renderChips();
  bind();
  load();
}

export { init };
document.addEventListener("DOMContentLoaded", init, { once: true });
