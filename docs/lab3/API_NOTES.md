# T4 JSON API 与页面路由实现说明

本文记录 T4 的实现结果、与 `docs/lab3/T4.md` 的偏差以及刻意保留的取舍。接口路径、请求体与响应信封一律以
`docs/lab3/T4.md` 和前端 JS 实际读取的字段为准。

## 1. 文件结构

| 文件 | 职责 |
| --- | --- |
| `app/api/__init__.py` | `/api` 蓝图、`ok()` 信封、`json_body()/optional_body()/require_int()` 解析工具、子蓝图注册 |
| `app/api/serializers.py` | Row/数据类转 JSON、报名与票券嵌套展开、主办方列表项、最近核验记录补齐 |
| `app/api/auth.py` | 登录、登出（先写 `LOGOUT` 审计再清会话）、当前用户、自助注册 |
| `app/api/events.py` | 检索、详情、余票、草稿增改、提交/撤回/审核/取消、统计、CSV 导出、主办方列表、待审列表 |
| `app/api/registrations.py` | 占位下单、确认出票、取消、我的报名/票券、二维码 PNG、候补增删查 |
| `app/api/checkin.py` | 检票查询/核验/最近记录/爽约标记 |
| `app/api/admin.py` | 操作日志查询（仅 ADMIN） |
| `app/api/misc.py` | `GET /api/health` |
| `app/web/__init__.py` | 页面蓝图、`page_context()`（`me`/`roles`）、`render_error_page()` |
| `app/web/routes.py` | §8 全部页面路由与页面级守卫（302 登录跳转、403 错误页） |
| `app/scheduler.py` | daemon 线程调度：过期占位与爽约标记 |
| `app/__init__.py` | 只做接线：配置、建库、`register_security`、蓝图、错误处理、调度器 |

## 2. 统一约定

- 成功：`{"data": ...}`；失败：`{"error": {"code", "message", "details"}}`，HTTP 取 `AppError.http_status`。
- 全局处理器：`AppError`、`404`、`405`、`500`、`Exception`。`/api/*`（或 `Accept: application/json`、
  `X-Requested-With: XMLHttpRequest`）返回 JSON；页面请求渲染 `error.html`（`code`/`message`/`me`/`roles`）。
- CSRF 由 `security.register_security(app)` 的 `before_request` 统一校验，蓝图不重复实现。
- 未登录：API 401 JSON，页面 302 到 `/login?next=<path>`；角色不符：API 403 JSON，页面 403 错误页。

## 3. 与 T4.md 的偏差

1. **二维码生成 API**：T4.md 写 `segno.make(token).png(out, scale=6, border=2)`，但仓库安装的 segno 1.6.6
   没有 `QRCode.png` 方法，实现改为 `segno.make(token).save(buffer, kind="png", scale=6, border=2)`，
   响应仍是 `image/png`。
2. **`/api/organizer/events` 的数据来源**：`EventService` 没有「按主办方列出活动」的方法（只有
   `pending_reviews(actor)` 返回待审活动）。API 层按 T4 允许的方式组合已有的只读能力：
   `event_repo.list_by_organizer` + `QueryService.detail`，再补 `session_count/min_price_cents/registration_count`。
   这属于 service 层缺口，未改动 `app/services/**`。
3. **`/api/admin/events` 的状态过滤**：`pending_reviews()` 只服务待审场景。带 `status` 参数时改用
   `event_repo.list_by_status`；状态白名单 `DRAFT/PENDING_REVIEW/PUBLISHED/REJECTED/CANCELLED`，
   非法值 400，缺省 `PENDING_REVIEW`（与 `reviews.js` 的调用一致）。
4. **检票接口的角色前置校验**：`CheckinService` 只做 `require_actor`，未分配场次时才返回
   `NOT_AUTHORIZED`。为满足 T4 §5「INSPECTOR」，API 在 `lookup/verify/recent` 前补
   `require_role(current_user(), "INSPECTOR", "ADMIN")`；`verify` 的 `NOT_AUTHORIZED` 仍由 service 抛 403。
5. **`/api/checkin/recent` 字段补齐**：`checkin_repo.list_recent` 只返回 `c.*` + `ticket_no` + `operator_name`，
   而 `checkin.js` 会读 `event_title/session_name`，因此在 `serializers.recent_items()` 里用仓储只读补齐。
6. **核验失败审计**：`verify` 业务失败（`result != OK`）时 service 不写日志，API 层补一条
   `CHECKIN_FAIL`（`result=FAILURE`，`detail` 含票号与 result 码）。
7. **`/api/tickets/mine` 与 `/api/waitlist/mine` 字段补齐**：仓储行缺少
   `event_cover_color/ticket_type_name/price_cents/session_end_time`（票）与
   `event_title/session_name/ticket_type_name/price_cents`（候补），统一在 `serializers` 补齐。
8. **`/api/registrations/mine` 嵌套**：service 返回扁平行（`event_title` 等），
   `serializers.registration_items()` 组装前端需要的 `event/session/ticket_type` 嵌套与票种价格。
9. **候补重复加入返回 200**：`WaitlistService.join` 对已存在的排队记录返回原行，API 先读 `mine()` 判断
   是否已存在，已存在返回 200、新加入返回 201（符合 T4 §4）。
10. **额外接口**：`GET /events`（与 `/` 同模板，便于直接访问）、`POST /api/checkin/no-show`
    （ADMIN 手动触发爽约标记，配套 `scripts/` 与调度器）、`GET /api/health` 额外返回 `events` 总数。
11. **错误处理**：除 T4 要求的 404/405/500 外，额外注册了 `Exception` 兜底，避免未捕获异常泄露堆栈。

## 4. 已知缺口（不在 T4 文件范围内）

- T4 §3 的排序取值包含 `price_desc`，但 `QueryService.SORTS` 与 `list.js` 的 `SORT_VALUES` 都只有
  `recommend/time_asc/time_desc/price_asc/newest`。API 按 service 的能力校验，传 `price_desc` 返回
  400。补齐需要改 `app/services/query_service.py`（T5/service 归属），T4 未改动。
- `tests/test_security.py::test_register_security_configures_hook` 原本依赖「`ForbiddenError` 从 WSGI
  冒泡」的旧契约，与 SPEC §7.2 要求的全局 `AppError` 处理器冲突；经确认后改为断言 403 响应与错误码。

## 5. 时间与分页

- 时间统一由 `app.clock` 输出 `YYYY-MM-DDTHH:MM:SSZ`（UTC），前端自行转 `Asia/Shanghai`。
- 列表分页：`page`（≥1）、`page_size`（1–100），响应含 `total/page/page_size/pages`；
  主办方与待审列表额外支持 `page_size/limit` 上限 100。
