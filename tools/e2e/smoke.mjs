// 浏览器端冒烟:真实 Chrome 打开各角色页面,截图并收集前端错误。
// 用法: node tools/e2e/smoke.mjs [baseUrl]
import { chromium } from "playwright-core";
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";

const BASE = process.argv[2] || "http://127.0.0.1:5001";
const SHOTS = fileURLToPath(new URL("../../docs/lab3/shots/", import.meta.url));
const CHROME = "C:/Program Files/Google/Chrome/Application/chrome.exe";
mkdirSync(SHOTS, { recursive: true });

const problems = [];
const notFound = [];
const checks = [];
function check(name, ok, detail = "") {
  checks.push({ name, ok, detail });
  console.log(`  ${ok ? "ok " : "FAIL"} ${name}${detail ? " " + detail : ""}`);
}

const browser = await chromium.launch({ executablePath: CHROME, headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: "zh-CN" });
const page = await context.newPage();
page.on("console", (msg) => {
  if (msg.type() === "error" && !msg.text().includes("favicon")) problems.push(`${msg.text()} @ ${msg.location().url}`);
});
page.on("pageerror", (err) => problems.push(String(err)));
page.on("response", (res) => {
  if (res.status() >= 500) problems.push(`${res.status()} ${res.url()}`);
  if (res.status() === 404 && !res.url().includes("favicon")) notFound.push(res.url());
});

async function login(username, password) {
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  await page.fill("#loginUsername", username);
  await page.fill("#loginPassword", password);
  await Promise.all([
    page.waitForURL((url) => !url.pathname.startsWith("/login"), { timeout: 8000 }),
    page.click("#loginSubmit"),
  ]);
  await page.waitForLoadState("networkidle");
}

async function shot(name) {
  await page.waitForTimeout(900);
  await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });
}

// 1. 访客:活动列表与详情
await page.goto(BASE, { waitUntil: "networkidle" });
await page.waitForSelector(".event-card, .list-row, [data-event-id]", { timeout: 8000 });
check("列表渲染活动卡片", (await page.locator(".event-card, .list-row").count()) >= 3);
await shot("01-list");

await page.goto(`${BASE}/events/1`, { waitUntil: "networkidle" });
check("详情标题", (await page.locator("h1").first().innerText()).includes("城市漫游"));
await shot("02-detail");

// 2. 参与者
await login("alice", "Alice12345");
await page.goto(`${BASE}/me/registrations`, { waitUntil: "networkidle" });
check("我的报名有条目", (await page.locator(".reg-card, .list-row").count()) >= 2);
await shot("03-my-registrations");

await page.goto(`${BASE}/me/tickets`, { waitUntil: "networkidle" });
check("电子票页", (await page.locator(".ticket-card, .ticket").count()) >= 1);
await shot("04-my-tickets");

// 3. 组织者
await login("org", "Org123456");
await page.goto(`${BASE}/organizer/events`, { waitUntil: "networkidle" });
check("组织者活动表", (await page.locator("tbody tr").count()) >= 5);
await shot("05-organizer-events");

await page.goto(`${BASE}/organizer/events/1/stats`, { waitUntil: "networkidle" });
check("统计指标", (await page.locator("#metricGrid").innerText()).length > 10);
await shot("06-stats");

// 4. 管理员
await login("admin", "Admin12345");
await page.goto(`${BASE}/admin/reviews`, { waitUntil: "networkidle" });
check("待审列表", (await page.locator("#reviewList .list-row, .review-row").count()) >= 2);
await shot("07-reviews");

await page.goto(`${BASE}/admin/logs`, { waitUntil: "networkidle" });
check("日志行", (await page.locator("tbody tr").count()) >= 10);
await shot("08-logs");

// 5. 检票员
await login("staff01", "Staff12345");
await page.goto(`${BASE}/checkin`, { waitUntil: "networkidle" });
await page.fill("#ticketInput", "T-1002");
await page.click("#lookupBtn");
await page.waitForTimeout(1200);
const resultText = await page.locator("#resultArea").innerText();
check("核验结果区有内容", resultText.length > 0);
check("重复核验提示", resultText.includes("已核验") || resultText.includes("核验"), resultText.slice(0, 60));
await shot("09-checkin");

// 6. 移动端
await page.setViewportSize({ width: 375, height: 812 });
await page.goto(BASE, { waitUntil: "networkidle" });
const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
check("375px 无横向滚动", !overflow);
await shot("10-mobile-list");

await browser.close();

console.log(`\n通过 ${checks.filter((c) => c.ok).length}/${checks.length}`);
if (problems.length) {
  console.log("前端错误:");
  for (const item of [...new Set(problems)]) console.log(" -", item);
}
if (notFound.length) {
  console.log("404:");
  for (const item of [...new Set(notFound)]) console.log(" -", item);
}
process.exit(checks.every((c) => c.ok) && problems.length === 0 ? 0 : 1);
