/**
 * ui.js —— 共享 UI 工具：toast、确认框、分页器、空/加载/错误态、格式化、状态标签、
 * 以及基础 DOM 构造工具。所有用户数据一律经 textContent 或 escapeHtml 输出。
 */

const ROLE_LABELS = {
  PARTICIPANT: "参与者",
  ORGANIZER: "组织者",
  INSPECTOR: "检票人员",
  ADMIN: "平台管理员",
};
const ROLE_PRIORITY = ["ADMIN", "ORGANIZER", "INSPECTOR", "PARTICIPANT"];

const STATUS_META = {
  event: {
    DRAFT: { label: "草稿", tone: "muted" },
    PENDING_REVIEW: { label: "待审核", tone: "warn" },
    PUBLISHED: { label: "已发布", tone: "ok" },
    REJECTED: { label: "已驳回", tone: "danger" },
    CANCELLED: { label: "已取消", tone: "muted" },
    FINISHED: { label: "已结束", tone: "info" },
  },
  registration: {
    PENDING: { label: "待确认", tone: "warn" },
    CONFIRMED: { label: "已确认", tone: "ok" },
    CANCELLED: { label: "已取消", tone: "muted" },
    EXPIRED: { label: "已过期", tone: "muted" },
    CHECKED_IN: { label: "已核验", tone: "info" },
    NO_SHOW: { label: "未到场", tone: "danger" },
  },
  ticket: {
    VALID: { label: "有效", tone: "ok" },
    ISSUED: { label: "有效", tone: "ok" },
    USED: { label: "已使用", tone: "info" },
    CHECKED_IN: { label: "已核验", tone: "info" },
    CANCELLED: { label: "已作废", tone: "muted" },
    VOID: { label: "已作废", tone: "muted" },
  },
  waitlist: {
    WAITING: { label: "候补中", tone: "warn" },
    PROMOTED: { label: "已递补", tone: "ok" },
    CANCELLED: { label: "已取消", tone: "muted" },
    EXPIRED: { label: "已过期", tone: "muted" },
  },
  checkin: {
    OK: { label: "核验通过", tone: "ok" },
    ALREADY_CHECKED_IN: { label: "重复核验", tone: "warn" },
    NOT_FOUND: { label: "票号不存在", tone: "danger" },
    WRONG_SESSION: { label: "场次不符", tone: "danger" },
    OUT_OF_WINDOW: { label: "不在核验时段", tone: "warn" },
    NOT_AUTHORIZED: { label: "无核验权限", tone: "danger" },
    NOT_CONFIRMED: { label: "报名未确认", tone: "danger" },
    EVENT_CANCELLED: { label: "活动已取消", tone: "muted" },
  },
  logresult: {
    SUCCESS: { label: "成功", tone: "ok" },
    FAILURE: { label: "失败", tone: "danger" },
    DENIED: { label: "拒绝", tone: "warn" },
  },
};

const CHECKIN_COPY = {
  OK: "核验通过，请放行入场。",
  ALREADY_CHECKED_IN: "该票已核验过，请勿重复入场。",
  NOT_FOUND: "未找到对应票号，请核对后重试。",
  WRONG_SESSION: "该票不属于当前场次，请确认入口。",
  OUT_OF_WINDOW: "当前不在该场次的核验时段内。",
  NOT_AUTHORIZED: "你没有该场次的核验权限，请联系管理员。",
  NOT_CONFIRMED: "报名尚未确认或已失效，不能入场。",
  EVENT_CANCELLED: "活动已取消，所有票券失效。",
};

/* ------------------------------------------------------------------ */
/* DOM 基础                                                           */
/* ------------------------------------------------------------------ */

export function qs(selector, root = document) {
  return root.querySelector(selector);
}

export function qsa(selector, root = document) {
  return Array.from(root.querySelectorAll(selector));
}

export function escapeHtml(value) {
  return String(value == null ? "" : value).replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  }[ch]));
}

/**
 * 创建元素：el("div", {class:"card", text:"标题", dataset:{id:1}}, child1, child2)
 * attrs 支持 class / id / text / html(仅静态可信内容) / dataset / on / 其他 HTML 属性。
 */
export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value == null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key === "html") node.innerHTML = value;
    else if (key === "dataset") Object.assign(node.dataset, value);
    else if (key === "on") {
      for (const [evt, handler] of Object.entries(value)) node.addEventListener(evt, handler);
    } else if (key in node && key !== "style") {
      node[key] = value;
    } else {
      node.setAttribute(key, value === true ? "" : value);
    }
  }
  for (const child of children.flat(Infinity)) {
    if (child == null || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

export function clear(node) {
  while (node && node.firstChild) node.removeChild(node.firstChild);
}

export function setBusy(button, busy, busyText = "处理中…") {
  if (!button) return;
  if (busy) {
    if (!button.dataset.label) button.dataset.label = button.textContent;
    button.disabled = true;
    button.textContent = busyText;
    button.classList.add("is-busy");
  } else {
    button.disabled = false;
    if (button.dataset.label) button.textContent = button.dataset.label;
    button.classList.remove("is-busy");
  }
}

export function debounce(fn, wait = 300) {
  let timer = null;
  return function debounced(...args) {
    clearTimeout(timer);
    timer = setTimeout(() => fn.apply(this, args), wait);
  };
}

/* ------------------------------------------------------------------ */
/* 格式化                                                             */
/* ------------------------------------------------------------------ */

export function fmtMoney(cents) {
  if (cents == null || Number.isNaN(Number(cents))) return "—";
  const value = Number(cents) / 100;
  if (value === 0) return "免费";
  return `¥${value.toFixed(2)}`;
}

/** 解析服务端时间：兼容 "YYYY-MM-DD HH:MM:SS"、"…T…Z"、带偏移与纯日期。 */
export function parseTime(input) {
  if (!input) return null;
  if (input instanceof Date) return Number.isNaN(input.getTime()) ? null : input;
  let text = String(input).trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(text)) text += "T00:00:00Z";
  else if (/^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2})?$/.test(text)) {
    text = text.replace(" ", "T") + "Z";
  } else if (/^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}\.\d+$/.test(text)) {
    text = text.replace(" ", "T") + "Z";
  }
  const date = new Date(text);
  return Number.isNaN(date.getTime()) ? null : date;
}

const TZ = "Asia/Shanghai";

export function fmtDate(input, withWeekday = false) {
  const date = parseTime(input);
  if (!date) return "—";
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit",
    ...(withWeekday ? { weekday: "short" } : {}),
  }).format(date).replace(/\//g, ".").replace(/(周[一二三四五六日])$/, " $1");
}

export function fmtTime(input) {
  const date = parseTime(input);
  if (!date) return "—";
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: TZ, hour: "2-digit", minute: "2-digit", hour12: false,
  }).format(date);
}

export function fmtDateTime(input) {
  const date = parseTime(input);
  if (!date) return "—";
  return `${fmtDate(date, true)} ${fmtTime(date)}`;
}

export function fmtRange(start, end) {
  const a = parseTime(start);
  const b = parseTime(end);
  if (!a) return "—";
  if (!b) return fmtDateTime(a);
  const sameDay = new Intl.DateTimeFormat("en-CA", { timeZone: TZ }).format(a)
    === new Intl.DateTimeFormat("en-CA", { timeZone: TZ }).format(b);
  return sameDay ? `${fmtDate(a, true)} ${fmtTime(a)}–${fmtTime(b)}` : `${fmtDateTime(a)} — ${fmtDateTime(b)}`;
}

export function fmtRelative(input) {
  const date = parseTime(input);
  if (!date) return "—";
  const diff = date.getTime() - Date.now();
  const abs = Math.abs(diff);
  const minute = 60000;
  const hour = 3600000;
  const day = 86400000;
  let text;
  if (abs < minute) text = "刚刚";
  else if (abs < hour) text = `${Math.round(abs / minute)} 分钟`;
  else if (abs < day) text = `${Math.round(abs / hour)} 小时`;
  else text = `${Math.round(abs / day)} 天`;
  if (text === "刚刚") return text;
  return diff >= 0 ? `${text}后` : `${text}前`;
}

/** 毫秒 → "14:59" / "1:02:03"；负数归零。 */
export function fmtCountdown(ms) {
  const total = Math.max(0, Math.floor(ms / 1000));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return hours > 0 ? `${hours}:${pad(minutes)}:${pad(seconds)}` : `${pad(minutes)}:${pad(seconds)}`;
}

export function statusMeta(kind, status) {
  const table = STATUS_META[kind] || {};
  const key = String(status || "").toUpperCase();
  if (table[key]) return table[key];
  return { label: key ? key.replace(/_/g, " ") : "—", tone: "muted" };
}

/** 返回状态徽标 HTML（label 已转义）。 */
export function badge(kind, status, extraClass = "") {
  const meta = statusMeta(kind, status);
  return `<span class="badge badge-${meta.tone} ${extraClass}">${escapeHtml(meta.label)}</span>`;
}

export function checkinCopy(result) {
  return CHECKIN_COPY[String(result || "").toUpperCase()] || "未知的核验结果。";
}

export function roleLabel(roles) {
  const list = normalizeRoles(roles);
  for (const code of ROLE_PRIORITY) if (list.includes(code)) return ROLE_LABELS[code];
  return "访客";
}

/* ------------------------------------------------------------------ */
/* 当前用户                                                           */
/* ------------------------------------------------------------------ */

export function normalizeRoles(roles) {
  if (!roles) return [];
  if (typeof roles === "string") return roles.split(",").map((s) => s.trim()).filter(Boolean);
  if (Array.isArray(roles)) {
    return roles.map((r) => (typeof r === "string" ? r : (r && (r.code || r.role)) || "")).filter(Boolean);
  }
  return [];
}

export function getUser() {
  const raw = window.__USER__;
  if (!raw) return null;
  return {
    ...raw,
    roles: normalizeRoles(raw.roles),
  };
}

export function hasRole(...codes) {
  const user = getUser();
  if (!user) return false;
  return codes.some((code) => user.roles.includes(code));
}

export function isLoggedIn() {
  return Boolean(getUser());
}

export function initShell() {
  const user = getUser();

  const pill = qs("#rolePillText");
  const pillBox = qs("#rolePill");
  if (pill) pill.textContent = user ? roleLabel(user.roles) : "访客";
  if (pillBox && user) pillBox.dataset.role = user.roles[0] || "GUEST";

  const avatar = qs("#avatarBox");
  const nameNode = qs("#profileName");
  const roleNode = qs("#profileRole");
  if (avatar) avatar.textContent = user ? (String(user.display_name || user.username || "访")[0] || "访") : "访";
  if (nameNode) nameNode.textContent = user ? (user.display_name || user.username || "已登录") : "未登录";
  if (roleNode) roleNode.textContent = user ? roleLabel(user.roles) : "访客";

  const logoutBtn = qs("#logoutBtn");
  const loginEntry = qs("#loginEntry");
  if (logoutBtn) logoutBtn.classList.toggle("hidden", !user);
  if (loginEntry) loginEntry.classList.toggle("hidden", Boolean(user));

  // 按角色显示/隐藏导航项与分组标题
  const nav = qs(".sidebar .nav");
  if (nav) {
    const children = Array.from(nav.children);
    for (const node of children) {
      const roles = (node.dataset.roles || "").split("|").filter(Boolean);
      if (roles.length && !roles.some((role) => user && user.roles.includes(role))) {
        node.classList.add("hidden");
      }
    }
    // 若某分组下所有条目都被隐藏，则隐藏分组标题
    for (let i = 0; i < children.length; i += 1) {
      const node = children[i];
      if (!node.classList.contains("nav-group") || node.classList.contains("hidden")) continue;
      let hasVisible = false;
      for (let j = i + 1; j < children.length; j += 1) {
        if (children[j].classList.contains("nav-group")) break;
        if (!children[j].classList.contains("hidden")) hasVisible = true;
      }
      if (!hasVisible) node.classList.add("hidden");
    }
  }

  if (logoutBtn && user) {
    logoutBtn.addEventListener("click", async () => {
      const ok = await confirmDialog({
        title: "退出登录",
        message: "退出后需要重新登录才能报名或管理活动，确定退出吗？",
        confirmText: "退出",
      });
      if (!ok) return;
      try {
        const { post } = await import("./api.js");
        await post("/api/auth/logout", {}, { noRedirect: true });
      } catch (err) {
        /* 忽略退出接口错误，仍回到登录页 */
      }
      window.location.assign("/login");
    });
  }

  setupDrawer();

  document.body.dataset.auth = user ? "in" : "out";
}

/** 移动端侧栏抽屉：汉堡按钮、遮罩、Esc 关闭。 */
function setupDrawer() {
  const app = qs(".app");
  const toggle = qs("#navToggle");
  const scrim = qs("#navScrim");
  const sidebar = qs("#appSidebar");
  if (!app || !toggle) return;

  const mq = window.matchMedia("(max-width: 900px)");
  const setOpen = (open) => {
    const next = Boolean(open) && mq.matches;
    app.classList.toggle("nav-open", next);
    toggle.setAttribute("aria-expanded", String(next));
    toggle.setAttribute("aria-label", next ? "关闭导航菜单" : "打开导航菜单");
    document.body.classList.toggle("nav-locked", next);
  };

  toggle.addEventListener("click", () => setOpen(!app.classList.contains("nav-open")));
  if (scrim) scrim.addEventListener("click", () => setOpen(false));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && app.classList.contains("nav-open")) setOpen(false);
  });
  if (sidebar) {
    sidebar.addEventListener("click", (event) => {
      if (event.target.closest("a")) setOpen(false);
    });
  }
  const onChange = () => { if (!mq.matches) setOpen(false); };
  if (typeof mq.addEventListener === "function") mq.addEventListener("change", onChange);
  else if (typeof mq.addListener === "function") mq.addListener(onChange);
}

/* ------------------------------------------------------------------ */
/* toast / 弹窗                                                       */
/* ------------------------------------------------------------------ */

function toastRoot() {
  let root = qs("#toastContainer");
  if (!root) {
    root = el("div", { class: "toast-container", id: "toastContainer" });
    document.body.append(root);
  }
  return root;
}

export function toast(message, type = "info", duration = 3600) {
  const root = toastRoot();
  const tone = type === "danger" ? "error" : type;
  const icon = tone === "ok" ? "✓" : (tone === "error" || tone === "warn") ? "!" : "i";
  const item = el("div", { class: `toast ${tone}`, role: "status" },
    el("span", { class: "toast-icon", "aria-hidden": "true", text: icon }),
    el("span", { class: "toast-text", text: message }),
  );
  root.append(item);
  window.setTimeout(() => {
    item.classList.add("is-hidden");
    window.setTimeout(() => item.remove(), 240);
  }, duration);
  return item;
}

export const toastOk = (msg) => toast(msg, "ok");
export const toastErr = (msg) => toast(msg, "danger");
export const toastWarn = (msg) => toast(msg, "warn");

function modalRoot() {
  let root = qs("#modalRoot");
  if (!root) {
    root = el("div", { id: "modalRoot" });
    document.body.append(root);
  }
  return root;
}

/**
 * 通用弹窗。bodyBuilder 返回 Node；resolveWith 由按钮决定。
 * 返回 Promise，关闭时 resolve(falsy)。
 */
export function openModal({ title, body, confirmText = "确定", cancelText = "取消", danger = false, onConfirm }) {
  return new Promise((resolve) => {
    const root = modalRoot();
    let settled = false;

    const finish = (value) => {
      if (settled) return;
      settled = true;
      document.removeEventListener("keydown", onKey);
      backdrop.classList.remove("show");
      window.setTimeout(() => backdrop.remove(), 180);
      resolve(value);
    };

    const confirmBtn = el("button", {
      class: `btn ${danger ? "btn-red" : "btn-primary"}`,
      type: "button",
      text: confirmText,
    });
    const cancelBtn = el("button", {
      class: "btn btn-ghost", type: "button", text: cancelText,
      on: { click: () => finish(false) },
    });
    const foot = el("div", { class: "modal-foot" }, cancelBtn, confirmBtn);
    const panel = el("div", { class: "modal", role: "dialog", "aria-modal": "true" },
      el("div", { class: "modal-head" },
        el("h3", { text: title }),
        el("button", { class: "modal-x", type: "button", "aria-label": "关闭", text: "×", on: { click: () => finish(false) } }),
      ),
      el("div", { class: "modal-body" }, typeof body === "function" ? body() : body),
      foot,
    );
    const backdrop = el("div", { class: "modal-backdrop" }, panel);
    backdrop.addEventListener("mousedown", (event) => {
      if (event.target === backdrop) finish(false);
    });

    const onKey = (event) => {
      if (event.key === "Escape") finish(false);
      if (event.key === "Enter" && !event.shiftKey && !(event.target instanceof HTMLTextAreaElement)) {
        event.preventDefault();
        confirmBtn.click();
      }
    };

    confirmBtn.addEventListener("click", async () => {
      if (!onConfirm) {
        finish(true);
        return;
      }
      setBusy(confirmBtn, true);
      try {
        const result = await onConfirm();
        finish(result === undefined ? true : result);
      } catch (err) {
        setBusy(confirmBtn, false);
        toastErr(err && err.message ? err.message : "操作失败");
      }
    });

    modalRoot().append(backdrop);
    requestAnimationFrame(() => backdrop.classList.add("show"));
    document.addEventListener("keydown", onKey);
    window.setTimeout(() => confirmBtn.focus(), 30);
  });
}

export function confirmDialog({ title = "请确认", message = "", confirmText = "确定", cancelText = "取消", danger = false }) {
  return openModal({
    title,
    body: el("p", { class: "modal-text", text: message }),
    confirmText,
    cancelText,
    danger,
  });
}

/**
 * 文本输入弹窗；required 时为空会提示且不关闭。
 * 返回 Promise<string|null>。
 */
export function promptDialog({
  title = "请输入", message = "", label = "", placeholder = "", value = "",
  required = true, confirmText = "提交", multiline = true,
}) {
  return new Promise((resolve) => {
    const root = modalRoot();
    let settled = false;
    let field;

    const finish = (result) => {
      if (settled) return;
      settled = true;
      document.removeEventListener("keydown", onKey);
      backdrop.classList.remove("show");
      window.setTimeout(() => backdrop.remove(), 180);
      resolve(result);
    };

    const errorNode = el("div", { class: "field err" });
    if (multiline) {
      field = el("textarea", { class: "textarea", rows: 4, placeholder, value });
    } else {
      field = el("input", { class: "input", placeholder, value });
    }
    const body = el("div", {},
      message ? el("p", { class: "modal-text", text: message }) : null,
      el("div", { class: "field" }, label ? el("label", { text: label }) : null, field),
      errorNode,
    );
    const confirmBtn = el("button", { class: "btn btn-primary", type: "button", text: confirmText });
    const cancelBtn = el("button", { class: "btn btn-ghost", type: "button", text: "取消", on: { click: () => finish(null) } });
    const panel = el("div", { class: "modal", role: "dialog", "aria-modal": "true" },
      el("div", { class: "modal-head" },
        el("h3", { text: title }),
        el("button", { class: "modal-x", type: "button", "aria-label": "关闭", text: "×", on: { click: () => finish(null) } }),
      ),
      el("div", { class: "modal-body" }, body),
      el("div", { class: "modal-foot" }, cancelBtn, confirmBtn),
    );
    const backdrop = el("div", { class: "modal-backdrop" }, panel);

    const submit = () => {
      const text = String(field.value || "").trim();
      if (required && !text) {
        errorNode.textContent = "该项为必填，请填写后再提交。";
        field.focus();
        return;
      }
      finish(text);
    };
    confirmBtn.addEventListener("click", submit);
    const onKey = (event) => {
      if (event.key === "Escape") finish(null);
      if (event.key === "Enter" && (!multiline || event.ctrlKey || event.metaKey)) {
        event.preventDefault();
        submit();
      }
    };
    backdrop.addEventListener("mousedown", (event) => {
      if (event.target === backdrop) finish(null);
    });
    document.addEventListener("keydown", onKey);
    root.append(backdrop);
    requestAnimationFrame(() => backdrop.classList.add("show"));
    window.setTimeout(() => field.focus(), 30);
  });
}

/* ------------------------------------------------------------------ */
/* 加载 / 空 / 错误态                                                  */
/* ------------------------------------------------------------------ */

/**
 * renderState(container, {kind:"loading"|"error"|"empty", title, desc, actionText, onAction})
 */
export function renderState(container, options = {}) {
  if (!container) return;
  const { kind = "empty", title = "", desc = "", actionText = "", onAction = null } = options;
  clear(container);
  const box = el("div", { class: `state is-${kind}` });
  if (kind === "loading") {
    box.append(el("div", { class: "spinner", "aria-hidden": "true" }));
  } else {
    box.append(el("div", { class: "state-icon", "aria-hidden": "true", text: kind === "error" ? "!" : "○" }));
  }
  if (title) box.append(el("div", { class: "state-title", text: title }));
  if (desc) box.append(el("div", { class: "state-desc", text: desc }));
  if (actionText) {
    box.append(el("div", { class: "state-actions" }, el("button", {
      class: "btn btn-primary btn-sm", type: "button", text: actionText,
      on: { click: () => (onAction ? onAction() : window.location.reload()) },
    })));
  }
  container.append(box);
  return box;
}

export function skeletonCards(container, count = 6) {
  if (!container) return;
  clear(container);
  for (let i = 0; i < count; i += 1) {
    container.append(el("div", { class: "event-card", "aria-hidden": "true" },
      el("div", { class: "event-poster skeleton", style: "background:#e8edf6" }),
      el("div", { class: "event-card-body" },
        el("div", { class: "skeleton-line w-70" }),
        el("div", { class: "skeleton-line w-40" }),
      ),
    ));
  }
}

/* ------------------------------------------------------------------ */
/* 分页器                                                             */
/* ------------------------------------------------------------------ */

/** 生成页码窗口：1 … 4 5 [6] 7 8 … 20 */
function pageWindow(page, totalPages) {
  const pages = new Set([1, totalPages, page, page - 1, page + 1]);
  if (page <= 3) [2, 3, 4].forEach((p) => pages.add(p));
  if (page >= totalPages - 2) [totalPages - 1, totalPages - 2, totalPages - 3].forEach((p) => pages.add(p));
  const list = [...pages].filter((p) => p >= 1 && p <= totalPages).sort((a, b) => a - b);
  const result = [];
  list.forEach((p, index) => {
    if (index > 0 && p - list[index - 1] > 1) result.push("…");
    result.push(p);
  });
  return result;
}

export function renderPager(container, { page, pageSize, total, onChange }) {
  if (!container) return;
  clear(container);
  const totalPages = Math.max(1, Math.ceil((total || 0) / (pageSize || 20)));
  if (!total || totalPages <= 1) {
    container.classList.add("hidden");
    return;
  }
  container.classList.remove("hidden");
  container.append(el("span", { class: "total", text: `共 ${total} 条 · 第 ${page}/${totalPages} 页` }));

  const btn = (label, target, { disabled = false, active = false, ellipsis = false } = {}) => {
    if (ellipsis) return el("span", { class: "ellipsis", text: "…" });
    return el("button", {
      class: active ? "active" : "", type: "button", text: String(label),
      disabled,
      on: { click: () => { if (!disabled && target !== page) onChange(target); } },
    });
  };

  container.append(btn("上一页", page - 1, { disabled: page <= 1 }));
  for (const item of pageWindow(page, totalPages)) {
    if (item === "…") container.append(btn("…", 0, { ellipsis: true }));
    else container.append(btn(item, item, { active: item === page }));
  }
  container.append(btn("下一页", page + 1, { disabled: page >= totalPages }));
}

/* ------------------------------------------------------------------ */
/* 数据归一化（兼容后端的嵌套/扁平两种序列化风格）                      */
/* ------------------------------------------------------------------ */

export function pick(source, ...keys) {
  if (!source) return undefined;
  for (const key of keys) {
    if (source[key] !== undefined && source[key] !== null) return source[key];
  }
  return undefined;
}

export function normalizeEvent(raw) {
  if (!raw) return null;
  const sessions = raw.sessions || raw.event_sessions || [];
  return {
    ...raw,
    id: pick(raw, "id", "event_id"),
    title: pick(raw, "title", "name") || "未命名活动",
    type: pick(raw, "type", "event_type") || "OTHER",
    city: raw.city || "",
    venue: raw.venue || "",
    description: raw.description || "",
    cover_color: raw.cover_color || raw.event_cover_color || "#0f172a",
    promo_paid: Number(raw.promo_paid || 0),
    status: raw.status || "DRAFT",
    reject_reason: raw.reject_reason || "",
    min_price_cents: pick(raw, "min_price_cents", "min_price", "minPriceCents"),
    next_session_at: pick(raw, "next_session_at", "next_start", "next_start_time", "start_time"),
    session_count: pick(raw, "session_count", "sessionCount") ?? (sessions.length || 0),
    available: pick(raw, "available", "available_count", "remaining"),
    sessions: Array.isArray(sessions) ? sessions.map(normalizeSession) : [],
  };
}

export function normalizeSession(raw) {
  if (!raw) return null;
  const types = raw.ticket_types || raw.ticketTypes || [];
  return {
    ...raw,
    id: pick(raw, "id", "session_id"),
    name: raw.name || "场次",
    start_time: pick(raw, "start_time", "starts_at", "start"),
    end_time: pick(raw, "end_time", "ends_at", "end"),
    checkin_start: raw.checkin_start || null,
    checkin_end: raw.checkin_end || null,
    signup_deadline: raw.signup_deadline || null,
    ticket_types: Array.isArray(types) ? types.map(normalizeTicketType) : [],
  };
}

export function normalizeTicketType(raw) {
  if (!raw) return null;
  const quota = Number(pick(raw, "quota", "total") || 0);
  const reserved = Number(pick(raw, "reserved", "sold", "reserved_count") || 0);
  return {
    ...raw,
    id: pick(raw, "id", "ticket_type_id"),
    name: raw.name || "票种",
    price_cents: Number(raw.price_cents ?? raw.priceCents ?? 0),
    quota,
    reserved,
    available: pick(raw, "available", "remaining") ?? Math.max(0, quota - reserved),
  };
}

export function normalizeRegistration(raw) {
  if (!raw) return null;
  const event = normalizeEvent(raw.event || {
    id: raw.event_id, title: raw.event_title, city: raw.event_city, venue: raw.venue, type: raw.type,
    cover_color: raw.event_cover_color || raw.cover_color, status: raw.event_status,
  });
  const session = normalizeSession(raw.session || {
    id: raw.session_id, name: raw.session_name, start_time: raw.session_start_time,
    end_time: raw.session_end_time, signup_deadline: raw.signup_deadline,
  });
  const ticketRaw = raw.ticket || raw.tickets?.[0] || null;
  return {
    ...raw,
    id: pick(raw, "id", "registration_id"),
    status: raw.status || "PENDING",
    expires_at: raw.expires_at || null,
    created_at: raw.created_at || null,
    confirmed_at: raw.confirmed_at || null,
    event,
    session,
    ticket_type: normalizeTicketType(raw.ticket_type || raw.ticketType || {
      id: raw.ticket_type_id, name: raw.ticket_type_name, price_cents: raw.price_cents,
    }),
    ticket: ticketRaw ? normalizeTicket(ticketRaw) : null,
    waitlist: raw.waitlist || null,
  };
}

export function normalizeTicket(raw) {
  if (!raw) return null;
  return {
    ...raw,
    id: pick(raw, "id", "ticket_id"),
    ticket_no: pick(raw, "ticket_no", "ticketNo", "no") || "",
    qr_token: pick(raw, "qr_token", "qrToken", "token") || "",
    status: raw.status || "VALID",
    registration_id: pick(raw, "registration_id", "registrationId"),
  };
}
