/**
 * auth.js —— 登录 / 注册切换、演示账号填充、表单校验与跳转。
 */

import { auth, errorText } from "./api.js";
import { qs, el, clear, setBusy, toastErr, toastOk } from "./ui.js";

const DEMO_ACCOUNTS = [
  { username: "alice", password: "Alice12345", role: "参与者", desc: "林小满 · 已确认票 / 待确认 / 候补" },
  { username: "org", password: "Org123456", role: "组织者", desc: "拾光文化 · 活动与统计" },
  { username: "staff01", password: "Staff12345", role: "检票员", desc: "小赵 · 仅授权部分场次" },
  { username: "admin", password: "Admin12345", role: "管理员", desc: "平台运营 · 审核与日志" },
];

const state = { mode: "login", busy: false };
const dom = {};

function nextTarget() {
  const next = new URLSearchParams(window.location.search).get("next");
  if (next && next.startsWith("/") && !next.startsWith("//")) return next;
  return "/";
}

function showError(node, message) {
  if (!node) return;
  node.textContent = message || "";
  node.classList.toggle("hidden", !message);
}

function setMode(mode) {
  state.mode = mode === "register" ? "register" : "login";
  const isLogin = state.mode === "login";
  dom.tabLogin.classList.toggle("active", isLogin);
  dom.tabRegister.classList.toggle("active", !isLogin);
  dom.tabLogin.setAttribute("aria-selected", String(isLogin));
  dom.tabRegister.setAttribute("aria-selected", String(!isLogin));
  dom.loginForm.classList.toggle("hidden", !isLogin);
  dom.registerForm.classList.toggle("hidden", isLogin);
  dom.authTitle.textContent = isLogin ? "欢迎回来" : "创建账号";
  dom.authSub.textContent = isLogin
    ? "登录后即可报名活动、查看电子票。"
    : "注册后默认为参与者，可立即报名活动。";
  showError(dom.loginError, "");
  showError(dom.registerError, "");
  window.setTimeout(() => (isLogin ? dom.loginUsername : dom.regUsername).focus(), 60);
}

function renderDemo() {
  clear(dom.demoAccounts);
  for (const account of DEMO_ACCOUNTS) {
    dom.demoAccounts.append(el("button", {
      class: "demo-account", type: "button",
      on: {
        click: () => {
          setMode("login");
          dom.loginUsername.value = account.username;
          dom.loginPassword.value = account.password;
          dom.loginPassword.focus();
        },
      },
    },
      el("span", { class: "role", text: account.role }),
      el("b", { text: account.username }),
      el("span", { class: "desc", text: account.desc }),
    ));
  }
}

function validateLogin() {
  const username = dom.loginUsername.value.trim();
  const password = dom.loginPassword.value;
  if (!username) return showError(dom.loginError, "请输入用户名"), false;
  if (!password) return showError(dom.loginError, "请输入密码"), false;
  return true;
}

function validateRegister() {
  const username = dom.regUsername.value.trim();
  const displayName = dom.regDisplayName.value.trim();
  const phone = dom.regPhone.value.trim();
  const password = dom.regPassword.value;
  const password2 = dom.regPassword2.value;

  if (!/^[A-Za-z0-9_]{3,32}$/.test(username)) {
    showError(dom.registerError, "用户名需为 3-32 位字母、数字或下划线");
    dom.regUsername.focus();
    return false;
  }
  if (!displayName) {
    showError(dom.registerError, "请填写昵称");
    dom.regDisplayName.focus();
    return false;
  }
  if (phone && !/^1\d{10}$/.test(phone)) {
    showError(dom.registerError, "手机号格式不正确（11 位，以 1 开头）");
    dom.regPhone.focus();
    return false;
  }
  if (password.length < 8 || !/[A-Za-z]/.test(password) || !/\d/.test(password)) {
    showError(dom.registerError, "密码至少 8 位，且需同时包含字母和数字");
    dom.regPassword.focus();
    return false;
  }
  if (password !== password2) {
    showError(dom.registerError, "两次输入的密码不一致");
    dom.regPassword2.focus();
    return false;
  }
  return true;
}

async function submitLogin(event) {
  event.preventDefault();
  if (state.busy) return;
  if (!validateLogin()) return;
  state.busy = true;
  showError(dom.loginError, "");
  setBusy(dom.loginSubmit, true, "登录中…");
  try {
    await auth.login(dom.loginUsername.value.trim(), dom.loginPassword.value);
    toastOk("登录成功，正在进入…");
    window.location.assign(nextTarget());
  } catch (err) {
    showError(dom.loginError, errorText(err));
    dom.loginPassword.select();
  } finally {
    state.busy = false;
    setBusy(dom.loginSubmit, false);
  }
}

async function submitRegister(event) {
  event.preventDefault();
  if (state.busy) return;
  if (!validateRegister()) return;
  state.busy = true;
  showError(dom.registerError, "");
  setBusy(dom.registerSubmit, true, "创建中…");

  const username = dom.regUsername.value.trim();
  const password = dom.regPassword.value;
  const payload = {
    username,
    password,
    display_name: dom.regDisplayName.value.trim(),
    phone: dom.regPhone.value.trim() || undefined,
  };

  try {
    await auth.register(payload);
    try {
      await auth.login(username, password);
    } catch (loginErr) {
      toastOk("账号已创建，请使用新账号登录。");
      setMode("login");
      dom.loginUsername.value = username;
      dom.loginPassword.focus();
      return;
    }
    toastOk("注册成功，正在进入…");
    window.location.assign(nextTarget());
  } catch (err) {
    showError(dom.registerError, errorText(err));
  } finally {
    state.busy = false;
    setBusy(dom.registerSubmit, false);
  }
}

function init() {
  Object.assign(dom, {
    tabLogin: qs("#tabLogin"),
    tabRegister: qs("#tabRegister"),
    loginForm: qs("#loginForm"),
    registerForm: qs("#registerForm"),
    authTitle: qs("#authTitle"),
    authSub: qs("#authSub"),
    loginUsername: qs("#loginUsername"),
    loginPassword: qs("#loginPassword"),
    loginSubmit: qs("#loginSubmit"),
    loginError: qs("#loginError"),
    regUsername: qs("#regUsername"),
    regDisplayName: qs("#regDisplayName"),
    regPhone: qs("#regPhone"),
    regPassword: qs("#regPassword"),
    regPassword2: qs("#regPassword2"),
    registerSubmit: qs("#registerSubmit"),
    registerError: qs("#registerError"),
    demoAccounts: qs("#demoAccounts"),
  });

  dom.tabLogin.addEventListener("click", () => setMode("login"));
  dom.tabRegister.addEventListener("click", () => setMode("register"));
  dom.loginForm.addEventListener("submit", submitLogin);
  dom.registerForm.addEventListener("submit", submitRegister);

  for (const input of [dom.loginUsername, dom.loginPassword]) {
    input.addEventListener("input", () => showError(dom.loginError, ""));
  }
  for (const input of [dom.regUsername, dom.regDisplayName, dom.regPhone, dom.regPassword, dom.regPassword2]) {
    input.addEventListener("input", () => showError(dom.registerError, ""));
  }

  renderDemo();
  setMode(new URLSearchParams(window.location.search).get("mode") === "register" ? "register" : "login");
}

export { init };
document.addEventListener("DOMContentLoaded", init, { once: true });
