/**
 * api.js —— 极简 fetch 封装。
 * 约定：成功响应 {data: ...}；失败 {error:{code,message,details}}。
 * 所有请求同源、携带 Cookie（same-origin），并带 X-Requested-With 以通过后端的 CSRF 同源校验。
 */

const DEFAULT_TIMEOUT = 20000;

export class ApiError extends Error {
  constructor(message, { code = "NETWORK_ERROR", status = 0, details = null } = {}) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.details = details;
  }

  /** 后端字段级错误 {field: message}；无则返回空对象。 */
  get fieldErrors() {
    const details = this.details;
    if (!details) return {};
    if (Array.isArray(details)) {
      const map = {};
      for (const item of details) {
        if (item && item.field) map[item.field] = item.message || item.msg || "输入不合法";
      }
      return map;
    }
    if (typeof details === "object") {
      if (details.fields && typeof details.fields === "object") return details.fields;
      return Object.fromEntries(
        Object.entries(details).filter(([, value]) => typeof value === "string"),
      );
    }
    return {};
  }
}

/** 构造带查询参数的路径，跳过 null / undefined / 空字符串。 */
export function withQuery(path, params = {}) {
  const url = new URL(path, window.location.origin);
  for (const [key, value] of Object.entries(params || {})) {
    if (value === null || value === undefined || value === "") continue;
    if (Array.isArray(value)) {
      for (const item of value) if (item !== "") url.searchParams.append(key, item);
    } else {
      url.searchParams.set(key, String(value));
    }
  }
  return url.pathname + url.search;
}

export function redirectToLogin(next = window.location.pathname + window.location.search) {
  if (window.location.pathname === "/login") return;
  window.location.assign(`/login?next=${encodeURIComponent(next)}`);
}

function messageFromPayload(payload, status) {
  if (payload && payload.error) {
    if (typeof payload.error === "string") return payload.error;
    return payload.error.message || "请求失败";
  }
  if (payload && typeof payload.message === "string") return payload.message;
  if (status === 401) return "请先登录";
  if (status === 403) return "没有权限执行该操作";
  if (status === 404) return "请求的资源不存在";
  if (status >= 500) return "服务暂时不可用，请稍后重试";
  return `请求失败（HTTP ${status}）`;
}

/**
 * 发起请求并返回解包后的 data。
 * @param {"GET"|"POST"|"PUT"|"DELETE"} method
 * @param {string} path
 * @param {{body?: any, query?: object, timeout?: number, noRedirect?: boolean, signal?: AbortSignal}} options
 */
export async function request(method, path, options = {}) {
  const { body, query, timeout = DEFAULT_TIMEOUT, noRedirect = false } = options;
  const url = withQuery(path, query);
  const headers = { Accept: "application/json", "X-Requested-With": "XMLHttpRequest" };
  const init = { method, headers, credentials: "same-origin", cache: "no-store" };

  if (body !== undefined && body !== null) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }

  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeout);
  if (options.signal) {
    if (options.signal.aborted) controller.abort();
    else options.signal.addEventListener("abort", () => controller.abort(), { once: true });
  }
  init.signal = controller.signal;

  let response;
  try {
    response = await fetch(url, init);
  } catch (error) {
    window.clearTimeout(timer);
    if (error && error.name === "AbortError") {
      throw new ApiError("请求超时，请检查网络后重试", { code: "TIMEOUT" });
    }
    throw new ApiError("无法连接服务器，请检查网络后重试", { code: "NETWORK_ERROR" });
  } finally {
    window.clearTimeout(timer);
  }

  if (response.status === 401 && !noRedirect) {
    const payload = await response.clone().json().catch(() => null);
    const err = new ApiError(messageFromPayload(payload, 401), { code: "UNAUTHORIZED", status: 401 });
    redirectToLogin();
    throw err;
  }

  let payload = null;
  const contentType = response.headers.get("Content-Type") || "";
  if (response.status !== 204 && contentType.includes("application/json")) {
    payload = await response.json().catch(() => null);
  } else if (response.status !== 204) {
    const text = await response.text().catch(() => "");
    if (text) payload = { data: text };
  }

  if (!response.ok) {
    throw new ApiError(messageFromPayload(payload, response.status), {
      code: (payload && payload.error && payload.error.code) || `HTTP_${response.status}`,
      status: response.status,
      details: payload && payload.error ? payload.error.details : null,
    });
  }

  if (payload && Object.prototype.hasOwnProperty.call(payload, "data")) return payload.data;
  return payload;
}

export const get = (path, query, options = {}) => request("GET", path, { ...options, query });
export const post = (path, body, options = {}) => request("POST", path, { ...options, body });
export const put = (path, body, options = {}) => request("PUT", path, { ...options, body });
export const del = (path, options = {}) => request("DELETE", path, options);

/** 认证辅助。 */
export const auth = {
  login: (username, password) => post("/api/auth/login", { username, password }, { noRedirect: true }),
  register: (payload) => post("/api/auth/register", payload, { noRedirect: true }),
  logout: () => post("/api/auth/logout", {}, { noRedirect: true }),
  me: () => get("/api/auth/me", null, { noRedirect: true }),
};

/** 统一展示错误信息；字段错误优先拼接。 */
export function errorText(error) {
  if (!error) return "操作失败";
  const fields = error.fieldErrors || {};
  const fieldText = Object.values(fields).filter(Boolean).slice(0, 2).join("；");
  if (fieldText) return error.message && !Object.keys(fields).length ? error.message : fieldText;
  return error.message || "操作失败";
}

/** 生成幂等键（报名防重复提交）。 */
export function newIdempotencyKey() {
  if (window.crypto && typeof window.crypto.randomUUID === "function") return window.crypto.randomUUID();
  return `idem-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}
