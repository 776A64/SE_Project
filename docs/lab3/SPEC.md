# 实验三 技术规格书（实现契约）

版本：v1.0　日期：2026-12-05
对应需求：`requirements.md` v0.2（REQ-001 ~ REQ-025）
对应设计：`UML/UML类图.puml`、`UML/UML时序图.puml`、`UML/UML状态图.puml`、`UI界面/`
本文档是代码生成与验收的唯一契约。实现与本文档冲突时，以本文档为准；确需变更，先改文档再改代码。

---

## 1. 目标与范围

把实验二的设计实现为可运行的 Python 应用，满足：

- 四类角色与权限隔离（REQ-001、REQ-022）
- 活动全生命周期：草稿 → 待审 → 发布/驳回 → 修改重审 → 取消（REQ-002~005）
- 场次/票种配置与余票计算（REQ-006）
- 多条件查询、排序、分页（REQ-007）
- 名单导出、容量统计（REQ-008、REQ-009）
- 报名 15 分钟预留、确认、取消、过期释放（REQ-010、REQ-016、REQ-017）
- 六态报名状态机（REQ-011）
- 候补与自动递补（REQ-012）
- 检票核验与重复核验幂等（REQ-013）
- 最后名额并发不超卖（REQ-014、REQ-023）
- 重复报名/重复提交幂等（REQ-015）
- 缺席标记（REQ-018）
- 操作日志与查询（REQ-019、REQ-020）
- 前后端分离（REQ-025）

非目标（本轮不做，报告中说明）：真实支付、短信/邮件、对象存储、分布式部署、摄像头扫码（用手工票号+二维码图片替代）、异步导出队列（数据量阈值内同步导出）。

## 2. 技术选型

| 项 | 选择 | 理由 |
|---|---|---|
| 语言 | Python 3.13 | 课程允许，生态成熟，开发效率高 |
| Web 框架 | Flask 3.1 | 轻量、路由清晰、便于分层；前后端分离 |
| 持久化 | SQLite 3（stdlib `sqlite3`） | 零部署、事务完备、支持 WAL 与并发测试；不引入 ORM 黑盒，便于展示 SQL 与锁 |
| 前端 | Jinja2 模板 + 原生 ES6 + CSS | 不引入 Node 构建链，符合实验环境；页面由手写模板实现，不使用 UI 设计工具导出的 HTML |
| 认证 | 服务端 Session（签名 Cookie）+ PBKDF2 | 无额外依赖，满足角色与越权校验 |
| 二维码 | `segno` 生成 SVG | 纯 Python，用于电子票展示；缺失时降级为票号文本 |
| 测试 | pytest + requests/Flask test client + threading | 单元、接口、并发、端到端 |
| 质量 | pylint + ruff | 对应课程要求的代码风格检测 |

运行形态：本地启动 Flask，浏览器访问 `http://127.0.0.1:5001`。属于桌面端 Web 应用（非移动应用），满足后续实验在桌面环境分析/测试的需要。

## 3. 目录结构与文件归属

```
app/
  __init__.py            create_app 工厂、蓝图注册、错误处理、请求钩子
  config.py              配置（SECRET_KEY、DB_PATH、HOLD_SECONDS、SCHEDULER_*）
  db.py                  连接管理、事务上下文、初始化、重试
  security.py            密码哈希、登录态、装饰器、CSRF/Origin 校验
  errors.py              ApiError / DomainError 及错误码
  clock.py               UTC 时间工具与可注入时钟
  validators.py          输入校验（时间、名额、分页、枚举）
  models.py              dataclass 领域模型（与 UML 类图对应）
  repositories/          SQL 访问层（users, events, registrations, waitlist, tickets, checkins, logs）
  services/              auth, event, query, registration, waitlist, checkin, export, stats, audit
  api/                   auth, events, admin, registrations, checkin, exports, logs, health
  web/                   页面路由（返回模板）
  scheduler.py           到期释放、候补递补、缺席标记、活动结束
  seed.py                演示数据
  templates/             Jinja2 页面
  static/css/app.css     设计系统（对照 UI 稿）
  static/js/*.js         页面脚本
tests/                   单元、接口、并发、端到端
scripts/                 启动、初始化、风格检查、行数统计
docs/lab3/               本规格、计划、Prompt 记录、验证记录
schema.sql               建表 DDL
requirements.txt
pylintrc
pyproject.toml           ruff/pytest 配置
```

硬性分层规则：

1. `api/` 与 `web/` 不得直接写 SQL；只能调用 `services/`。
2. `services/` 不得依赖 Flask `request`/`session`；通过参数接收 `actor`、`conn`、`now`。
3. `repositories/` 只做 SQL 与行映射，不含业务判断。
4. 所有写操作必须在 `db.transaction()` 内完成，并写操作日志。
5. 所有外部输入在 API 层校验，业务不变量在 service 层再次校验。

## 4. 数据模型

### 4.1 DDL（`schema.sql`）

```sql
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  username      TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  display_name  TEXT NOT NULL,
  phone         TEXT,
  created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS roles (
  id   INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_roles (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  role_id INTEGER NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
  PRIMARY KEY (user_id, role_id)
);

CREATE TABLE IF NOT EXISTS events (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  organizer_id  INTEGER NOT NULL REFERENCES users(id),
  title         TEXT NOT NULL,
  type          TEXT NOT NULL,
  city          TEXT NOT NULL,
  venue         TEXT NOT NULL,
  description   TEXT NOT NULL DEFAULT '',
  cover_color   TEXT NOT NULL DEFAULT '#1d4ed8',
  promo_paid    INTEGER NOT NULL DEFAULT 0,
  status        TEXT NOT NULL,
  reject_reason TEXT,
  submitted_at  TEXT,
  approved_by   INTEGER REFERENCES users(id),
  approved_at   TEXT,
  created_at    TEXT NOT NULL,
  updated_at    TEXT NOT NULL,
  version       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sessions (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id        INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  name            TEXT NOT NULL,
  start_time      TEXT NOT NULL,
  end_time        TEXT NOT NULL,
  checkin_start   TEXT NOT NULL,
  checkin_end     TEXT NOT NULL,
  signup_deadline TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ticket_types (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  name       TEXT NOT NULL,
  price_cents INTEGER NOT NULL DEFAULT 0,
  quota      INTEGER NOT NULL,
  reserved   INTEGER NOT NULL DEFAULT 0,
  CHECK (quota > 0),
  CHECK (reserved >= 0 AND reserved <= quota)
);

CREATE TABLE IF NOT EXISTS registrations (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id          INTEGER NOT NULL REFERENCES users(id),
  event_id         INTEGER NOT NULL REFERENCES events(id),
  session_id       INTEGER NOT NULL REFERENCES sessions(id),
  ticket_type_id   INTEGER NOT NULL REFERENCES ticket_types(id),
  status           TEXT NOT NULL,
  idempotency_key  TEXT NOT NULL UNIQUE,
  created_at       TEXT NOT NULL,
  expires_at       TEXT,
  confirmed_at     TEXT,
  cancelled_at     TEXT,
  cancel_reason    TEXT,
  version          INTEGER NOT NULL DEFAULT 0
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_reg_active
  ON registrations(user_id, session_id)
  WHERE status IN ('PENDING', 'CONFIRMED', 'CHECKED_IN');
CREATE INDEX IF NOT EXISTS ix_reg_user ON registrations(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_reg_event ON registrations(event_id, status);

CREATE TABLE IF NOT EXISTS tickets (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  registration_id INTEGER NOT NULL UNIQUE REFERENCES registrations(id),
  ticket_no       TEXT NOT NULL UNIQUE,
  qr_token        TEXT NOT NULL UNIQUE,
  status          TEXT NOT NULL,
  issued_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS waitlist (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id       INTEGER NOT NULL REFERENCES users(id),
  event_id      INTEGER NOT NULL REFERENCES events(id),
  session_id    INTEGER NOT NULL REFERENCES sessions(id),
  ticket_type_id INTEGER NOT NULL REFERENCES ticket_types(id),
  status        TEXT NOT NULL,
  joined_at     TEXT NOT NULL,
  promoted_registration_id INTEGER REFERENCES registrations(id),
  cancelled_at  TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_wait_active
  ON waitlist(user_id, ticket_type_id) WHERE status = 'WAITING';
CREATE INDEX IF NOT EXISTS ix_wait_queue ON waitlist(ticket_type_id, status, joined_at);

CREATE TABLE IF NOT EXISTS checkins (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  ticket_id       INTEGER NOT NULL UNIQUE REFERENCES tickets(id),
  registration_id INTEGER NOT NULL REFERENCES registrations(id),
  operator_id     INTEGER NOT NULL REFERENCES users(id),
  session_id      INTEGER NOT NULL REFERENCES sessions(id),
  checked_at      TEXT NOT NULL,
  result          TEXT NOT NULL,
  note            TEXT
);

CREATE TABLE IF NOT EXISTS checkin_assignments (
  user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  PRIMARY KEY (user_id, session_id)
);

CREATE TABLE IF NOT EXISTS operation_logs (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  actor_id      INTEGER REFERENCES users(id),
  actor_role    TEXT NOT NULL,
  object_type   TEXT NOT NULL,
  object_id     INTEGER,
  action        TEXT NOT NULL,
  before_status TEXT,
  after_status  TEXT,
  result        TEXT NOT NULL,
  detail        TEXT,
  request_id    TEXT,
  ip            TEXT,
  created_at    TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_log_created ON operation_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS ix_log_actor ON operation_logs(actor_id, created_at DESC);
```

初始化数据：`roles` 固定四条：`PARTICIPANT` 参与者、`ORGANIZER` 组织者、`INSPECTOR` 检票人员、`ADMIN` 平台管理员。

### 4.2 时间

- 数据库统一存 UTC ISO 8601 秒级字符串，例如 `2026-12-05T07:00:00Z`。
- 展示层转换为 `Asia/Shanghai`（UTC+8）。
- 所有“截止/过期/时间窗”判断以服务端 UTC 时间为准。
- 测试可通过 `app.config["CLOCK"]` 注入可控时钟（默认 `clock.utc_now`）。

### 4.3 不变量

1. `ticket_types.reserved` 恒等于该票种 `PENDING/CONFIRMED/CHECKED_IN/NO_SHOW` 记录数之和；恒有 `0 <= reserved <= quota`。
2. 同一用户同一场次最多一条有效报名（PENDING/CONFIRMED/CHECKED_IN），由部分唯一索引 + 应用校验双重保证。
3. 同一用户同一票种最多一条 `WAITING` 候补。
4. 一张报名最多一张电子票；一张票最多一条核验记录（唯一约束）。
5. `NO_SHOW` 不释放名额；`CANCELLED/EXPIRED` 释放名额。
6. 已核验记录不可取消；已取消/已过期不可再流转。
7. 操作日志只追加，无更新/删除接口。

## 5. 状态机

### 5.1 活动 Event

| 当前 | 事件 | 目标 | 规则 |
|---|---|---|---|
| — | 创建 | DRAFT | 组织者 |
| DRAFT | 提交审核 | PENDING_REVIEW | 至少一个场次、每个场次至少一个票种，信息完整 |
| PENDING_REVIEW | 撤回 | DRAFT | 仅本人 |
| PENDING_REVIEW | 审核通过 | PUBLISHED | 管理员；记录审核人/时间 |
| PENDING_REVIEW | 驳回 | REJECTED | 管理员；理由必填 |
| REJECTED | 修改后提交 | PENDING_REVIEW | 仅本人 |
| PUBLISHED | 关键字段修改 | PENDING_REVIEW | 见 5.3；已出票不受影响，期间停止新报名 |
| PUBLISHED | 取消 | CANCELLED | 未结束；级联失效 |
| PUBLISHED | 结束 | FINISHED | 最后场次结束后由调度器置位 |

非法转换返回 `409 STATE_CONFLICT`，数据不变。重复审核：仅 `PENDING_REVIEW` 可审，第二次返回 409（不幂等成功）。

### 5.2 报名 Registration

允许：`PENDING → CONFIRMED | CANCELLED | EXPIRED`；`CONFIRMED → CANCELLED | CHECKED_IN | NO_SHOW`。
禁止：终态再流转；`CONFIRMED → PENDING`；`PENDING/EXPIRED → CHECKED_IN`；`CHECKED_IN → CANCELLED`。
所有转换带 `version` 乐观锁 + 事务内 `SELECT ... status` 复核；并发只有一方成功。

### 5.3 关键字段与重审

关键字段：任一场次的 `start_time/end_time/checkin_*/signup_deadline`、任一票种的 `quota`（新增/删除场次或票种也视为关键）。
非关键：`title/type/city/venue/description/cover_color`。
- 草稿/驳回状态：直接改。
- 已发布且存在报名：允许改非关键字段；关键字段修改要求 `新 quota >= 当前 reserved`，且修改后活动进入 `PENDING_REVIEW`（暂停新报名，已出票继续有效），管理员通过后恢复 `PUBLISHED`。
- 已发布无报名：关键修改同样进入重审，保证流程一致。
- 已结束/已取消：不可改。

### 5.4 候补 Waitlist

`WAITING → PROMOTED | CANCELLED | EXPIRED`。
- 仅当 `available == 0` 且未截止、活动已发布时允许加入；已有有效报名/已有 WAITING 拒绝/合并。
- 名额释放（取消、过期、活动扩容）后按 `joined_at, id` 顺序递补一人：创建 PENDING 报名（15 分钟），`reserved + 1`，候补记 `PROMOTED`。
- 递补对象已有有效报名、已截止、活动非 PUBLISHED 时跳过并继续下一位。
- 候补不占名额、不出票。

## 6. 并发与事务策略（核心）

- SQLite 开启 WAL，`busy_timeout=15000`；写事务使用 `BEGIN IMMEDIATE` 提前取写锁。
- 名额占用用单条条件更新，禁止“先查后改”：
  ```sql
  UPDATE ticket_types SET reserved = reserved + 1
   WHERE id = ? AND reserved < quota;
  ```
  `rowcount == 1` 才算抢到，否则 `409 SOLD_OUT`。SQLite 写锁串行化保证不超卖。
- 释放名额：`UPDATE ticket_types SET reserved = reserved - 1 WHERE id = ? AND reserved > 0`，并在同一事务内校验对应报名确为刚释放的状态。
- `db.transaction()` 对 `database is locked/busy` 做最多 5 次指数退避重试；其他 `OperationalError` 直接抛。
- 报名创建事务顺序：`BEGIN IMMEDIATE` → 校验活动/截止/重复 → 条件扣减名额 → 插入报名 → 提交。
- 确认：锁报名行 → 校验 PENDING 且未过期且未截止 → 置 CONFIRMED → 出票 → 提交。
- 取消：锁报名行 → 校验状态 → 置 CANCELLED → 释放名额 → 递补 → 提交。
- 过期：调度器批量选取 `PENDING AND expires_at <= now`，逐条事务置 EXPIRED + 释放 + 递补；幂等。
- 核验：锁票行 → 校验状态/场次/时间窗/授权 → 置 CHECKED_IN + 插核验；唯一约束兜底；重复核验返回首次记录。
- 对账：`scripts/reconcile.py` 校验 `reserved` 与明细一致，输出差异。

并发验收：100 线程争 1 个名额，重复 3 轮，成功数恰为 1、报名记录 1、超卖 0、`reserved == quota`。

## 7. 服务层接口（必须实现）

```python
# app/services/auth_service.py
class AuthService:
    def authenticate(self, username: str, password: str) -> User
    def register_participant(self, username, password, display_name, phone) -> User
    def get_user(self, user_id: int) -> User
    def roles_of(self, user_id: int) -> list[str]

# app/services/event_service.py
class EventService:
    def create(self, actor, payload: dict) -> Event
    def update(self, actor, event_id: int, payload: dict, expected_version: int | None) -> Event
    def submit(self, actor, event_id: int) -> Event
    def withdraw(self, actor, event_id: int) -> Event
    def approve(self, actor, event_id: int) -> Event
    def reject(self, actor, event_id: int, reason: str) -> Event
    def cancel(self, actor, event_id: int, reason: str = "") -> Event
    def get_visible(self, actor, event_id: int) -> EventDetail
    def pending_reviews(self, actor) -> list[EventDetail]

# app/services/query_service.py
class QueryService:
    def search(self, filters: dict) -> Page[EventSummary]
    def detail(self, event_id: int) -> EventDetail

# app/services/registration_service.py
class RegistrationService:
    def quote(self, event_id: int, session_id: int, ticket_type_id: int) -> Availability
    def create(self, actor, session_id: int, ticket_type_id: int,
               idempotency_key: str, request_id: str = "") -> Registration
    def confirm(self, actor, registration_id: int) -> Registration
    def cancel(self, actor, registration_id: int, reason: str = "") -> Registration
    def mine(self, actor) -> list[RegistrationDetail]
    def expire_due(self, limit: int = 200) -> int
    def promote_waitlist(self, ticket_type_id: int) -> int

# app/services/waitlist_service.py
class WaitlistService:
    def join(self, actor, session_id: int, ticket_type_id: int) -> WaitlistEntry
    def cancel(self, actor, waitlist_id: int) -> None
    def mine(self, actor) -> list[WaitlistEntry]

# app/services/checkin_service.py
class CheckinService:
    def lookup(self, actor, ticket_no: str) -> TicketInfo
    def verify(self, actor, ticket_no: str, session_id: int | None = None) -> CheckinResult
    def mark_no_show(self, now=None) -> int
    def recent(self, actor, limit: int = 20) -> list[CheckinRecord]

# app/services/export_service.py
class ExportService:
    def export_csv(self, actor, event_id: int, filters: dict) -> tuple[str, int]  # (csv_text, rows)

# app/services/stats_service.py
class StatsService:
    def event_stats(self, actor, event_id: int) -> dict

# app/services/audit_service.py
class AuditService:
    def log(self, conn, actor, action, object_type, object_id=None,
            before_status=None, after_status=None, result="SUCCESS",
            detail="", request_id="") -> None
    def query(self, actor, filters: dict) -> Page[dict]
```

约定：
- `actor` 为 `CurrentUser(id, display_name, roles: list[str])`；未登录为 `None`。
- 服务内部用 `require_role(actor, "ADMIN")`、`require_owner(actor, obj)`。
- 业务错误抛 `DomainError(code, message, http_status=409)`；API 层统一转换。
- 每个成功写操作必须写一条审计日志；失败的操作在回滚后单独事务写 `result=FAILURE`。

### 7.1 安全与登录态契约（`app/security.py`）

```python
def hash_password(password: str) -> str            # pbkdf2:sha256, 迭代 >= 600000
def verify_password(password_hash: str, password: str) -> bool
def current_user() -> CurrentUser | None           # 从 Flask session["uid"] 读取，未登录 None
def login_session(user: CurrentUser) -> None       # 写入 session["uid"]、session["roles"]
def logout_session() -> None                       # session.clear()
def require_role(actor: CurrentUser | None, *codes: str) -> CurrentUser
def require_owner(actor: CurrentUser | None, owner_id: int) -> CurrentUser
def login_required(view)                           # 未登录 -> AuthError(401)
def roles_required(*codes: str)                    # 角色不符 -> ForbiddenError(403)
def ensure_csrf() -> None                          # 非安全方法校验 Origin 同源或 X-Requested-With
def register_security(app: Flask) -> None          # session cookie 配置 + before_request 钩子（可选）
```

约定：`require_role` 允许“任一角色命中”；`ADMIN` 不自动拥有其他角色能力，需显式判断；`ensure_csrf` 对 GET/HEAD/OPTIONS 放行。

## 8. HTTP API 契约

前缀 `/api`。请求/响应 `application/json; charset=utf-8`。成功响应 `{"data": ...}`；失败响应 `{"error": {"code": "...", "message": "..."}}`。
认证：Cookie `session`；写操作要求 `Origin` 同源或 `X-Requested-With: XMLHttpRequest`（防 CSRF），测试可用后者。

### 8.1 认证

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| POST | `/api/auth/login` | 公开 | `{username,password}` → `{user:{id,display_name,roles}}` |
| POST | `/api/auth/logout` | 登录 | 清 session |
| GET | `/api/auth/me` | 登录 | 当前用户与角色 |
| POST | `/api/auth/register` | 公开 | 参与者自助注册 |

错误：`401 INVALID_CREDENTIALS`、`429 TOO_MANY_ATTEMPTS`（5 次/5 分钟）、`400 VALIDATION_ERROR`。

### 8.2 活动与查询

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/events` | 公开 | query: `keyword,type,city,date_from,date_to,has_tickets,sort,page,page_size`；仅返回 PUBLISHED |
| GET | `/api/events/<id>` | 公开/属主/管理员 | 未发布仅属主或管理员可见 |
| POST | `/api/events` | ORGANIZER | 创建草稿（含 sessions/ticket_types 嵌套） |
| PUT | `/api/events/<id>` | 属主 | 修改；body 可含 `expected_version` |
| POST | `/api/events/<id>/submit` | 属主 | 提交审核 |
| POST | `/api/events/<id>/withdraw` | 属主 | 撤回 |
| POST | `/api/events/<id>/cancel` | 属主 | `{reason}` |
| GET | `/api/organizer/events` | ORGANIZER | 本人活动列表 |
| GET | `/api/admin/events?status=PENDING_REVIEW` | ADMIN | 待审/全部 |
| POST | `/api/admin/events/<id>/approve` | ADMIN | 通过 |
| POST | `/api/admin/events/<id>/reject` | ADMIN | `{reason}` 必填 |

`sort` 取值：`recommend`（默认：`promo_paid DESC, 最近场次开始时间 ASC`）、`time_asc`、`time_desc`、`price_asc`、`newest`。
`has_tickets=true` 只返回存在余票的活动。时间范围非法（from > to）→ `400 INVALID_TIME_RANGE`。

### 8.3 报名、候补、票

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/events/<id>/availability?session_id=` | 公开 | 各票种余量 |
| POST | `/api/registrations` | PARTICIPANT | `{session_id,ticket_type_id,idempotency_key}` → 201 PENDING；无票 409 SOLD_OUT；重复 200 原记录 |
| POST | `/api/registrations/<id>/confirm` | 本人 | 200 CONFIRMED + ticket；过期 409 EXPIRED；截止 409 DEADLINE_PASSED |
| POST | `/api/registrations/<id>/cancel` | 本人 | 200 CANCELLED；已核验 409 |
| GET | `/api/registrations/mine` | 登录 | 本人报名（含票、场次、活动） |
| GET | `/api/tickets/mine` | 登录 | 本人电子票 |
| GET | `/api/tickets/<id>/qrcode` | 本人/ADMIN/INSPECTOR | 二维码 PNG（`segno`），响应 `image/png` |
| POST | `/api/waitlist` | PARTICIPANT | `{session_id,ticket_type_id}`；有余票 409 TICKETS_AVAILABLE；重复 200 原记录 |
| DELETE | `/api/waitlist/<id>` | 本人 | 取消候补 |
| GET | `/api/waitlist/mine` | 登录 | 本人候补 |

### 8.4 检票

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/checkin/lookup?ticket_no=` | INSPECTOR | 只读查询票信息与资格 |
| POST | `/api/checkin/verify` | INSPECTOR | `{ticket_no,session_id?}` → `{result,...}` |
| GET | `/api/checkin/recent` | INSPECTOR | 最近核验记录（仅授权场次） |

`result` 枚举：`OK`、`ALREADY_CHECKED_IN`、`NOT_FOUND`、`WRONG_SESSION`、`OUT_OF_WINDOW`、`NOT_AUTHORIZED`、`NOT_CONFIRMED`、`EVENT_CANCELLED`。
`OK` 时 HTTP 200 并附 `registration`、`ticket`、`checkin`；业务失败也返回 200 + result（便于前端展示），仅认证/权限失败用 401/403。

### 8.5 统计、导出、日志

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/events/<id>/stats` | 属主/ADMIN | 总/已确认/预留/剩余/候补/已核验/未到场/到场率 |
| GET | `/api/events/<id>/export.csv` | 属主/ADMIN | query: `session_id,ticket_type_id,status,checked_in`；UTF-8 BOM CSV；记录导出日志 |
| GET | `/api/logs` | ADMIN | `date_from,date_to,actor_id`（兼容 `actor`）`,action,object_type,page,page_size`；时间倒序 |
| GET | `/api/health` | 公开 | `{status:"ok",now:...}` |

补充（与前端 `app/static/js` 对齐）：所有成功响应包裹在 `{"data": ...}`；分页对象为 `{"items","total","page","page_size"}`；登录返回 `{"user":{id,username,display_name,phone,roles}}`；票据列表项含 `event_title/session_name/ticket_type_name/start_at`。

## 9. 前端页面

统一设计语言取自 UI 稿：深色侧栏 `#0f172a`、主色 `#ff5a3c`、背景 `#f4f6fb`、卡片圆角 16px、字体 `Microsoft YaHei`。所有页面响应式，最小宽度 1100px。

| 路由 | 模板 | 内容 |
|---|---|---|
| `/login` | `login.html` | 登录/注册切换，演示账号提示 |
| `/` | `events/list.html` | Hero、类型 chips、关键词/城市/时间/余票筛选、排序、卡片网格、分页 |
| `/events/<id>` | `events/detail.html` | 活动信息、场次与票种、余票、报名按钮/候补、报名待确认倒计时入口 |
| `/me/registrations` | `me/registrations.html` | 状态标签、倒计时、确认/取消、票号、二维码 |
| `/me/tickets` | `me/tickets.html` | 电子票卡片与二维码 |
| `/organizer/events` | `organizer/events.html` | 本人活动表格、新建入口、提交审核/取消/统计/导出 |
| `/organizer/events/new`、`/organizer/events/<id>/edit` | `organizer/edit_event.html` | 基本信息和场次/票种动态表单 |
| `/organizer/events/<id>/stats` | `organizer/stats.html` | 指标卡、票种表、名单表、导出 |
| `/admin/reviews` | `admin/reviews.html` | 待审列表、详情、通过/驳回（理由弹窗） |
| `/admin/logs` | `admin/logs.html` | 多条件查询、分页、只读 |
| `/checkin` | `checkin/index.html` | 票号输入、查询结果、核验按钮、最近记录 |

交互要求：
- 所有请求走 `fetch`，统一处理 401（跳登录）与错误提示（toast）。
- 金额以分存储，展示 `¥xx.xx`。
- 倒计时以服务端 `expires_at` 为准，每秒刷新；到 0 自动刷新状态。
- 空状态、加载态、错误态必须有。
- 不使用 UI 设计工具生成的 HTML/CSS；仅参考视觉。

## 10. 配置项

| 键 | 默认 | 说明 |
|---|---|---|
| `SECRET_KEY` | 开发默认值 | 生产从环境变量读取 |
| `DB_PATH` | `instance/app.db` | 可用 `APP_DB` 覆盖 |
| `HOLD_SECONDS` | 900 | 预留时长，测试可设 2 |
| `SCHEDULER_ENABLED` | true | 测试关闭 |
| `SCHEDULER_INTERVAL` | 5 | 秒 |
| `PAGE_SIZE` | 12（页面）/20（API） | 分页 |
| `SESSION_COOKIE_SAMESITE` | Lax | 安全 |
| `TESTING` | false | 测试模式 |

## 11. 验收映射（REQ → 证据）

| REQ | 验收证据 |
|---|---|
| 001/022 | `tests/test_permissions.py` 角色矩阵、越权 403、未登录 401 |
| 002/003 | `tests/test_event_lifecycle.py` 创建→提交→通过/驳回→发布可见性 |
| 004/005 | `tests/test_event_edit_cancel.py` 关键字段重审、名额下限、取消级联 |
| 006 | `tests/test_event_config.py` 场次/票种校验、余票公式 |
| 007 | `tests/test_query.py` 五组筛选、排序、分页、非法时间 |
| 008/009 | `tests/test_export_stats.py` CSV 行数/字段、统计口径 |
| 010/016/017 | `tests/test_registration_flow.py` 预留、确认、过期、截止 |
| 011 | `tests/test_state_machine.py` 允许/禁止转换全覆盖 |
| 012 | `tests/test_waitlist.py` 1 名额 3 候补递补、超时顺延 |
| 013 | `tests/test_checkin.py` 核验、重复、跨场次、时间窗、越权 |
| 014/023 | `tests/test_concurrency.py` 100 线程 3 轮 |
| 015 | `tests/test_idempotency.py` 重复提交、并发重复 |
| 018 | `tests/test_no_show.py` 窗后标记、幂等 |
| 019/020 | `tests/test_logs.py` 字段、失败日志、只读、查询 |
| 021 | `scripts/bench.py` 采样 P95（报告说明环境限制） |
| 024 | `scripts/reconcile.py` 对账差异 0、故障注入说明 |
| 025 | 前端仅调用 API；`tests/test_frontend_contract.py` 检查模板无直接 SQL/写状态 |

## 12. 代码风格硬约束

- PEP 8；行宽 ≤ 100；4 空格缩进；模块/函数/变量 `snake_case`，类 `PascalCase`，常量 `UPPER_SNAKE`。
- 每个模块、类、公开函数必须有 docstring；docstring 用中文，首行祈使句。
- 禁止裸 `except:`；禁止吞异常；禁止 `print`（用 `logging`）。
- 函数圈复杂度 ≤ 12；单函数 ≤ 60 行；单文件 ≤ 600 行（schema/seed 除外）。
- 类型注解覆盖所有公开函数签名；使用 `from __future__ import annotations`。
- SQL 必须参数化，禁止字符串拼接用户输入。
- 所有金额用整数分；所有时间用 UTC。
- 不提交 `instance/`、`__pycache__`、`.pytest_cache`、截图临时文件。
- 目标：`pylint` ≥ 9.0（`app/`），`ruff check` 0 error。

## 13. 交付物

1. `app/` 可运行源码（Python 手写 ≥ 3000 行，不含模板/生成代码）。
2. `tests/` 自动化测试（≥ 80 个用例，覆盖上表）。
3. `schema.sql`、`requirements.txt`、`README.md`（安装/启动/账号）。
4. `docs/lab3/` 规格、计划、Prompt 记录、验证记录。
5. 实验三报告（含架构、关键实现、LLM 协作方法、风格与测试证据、截图）。
6. 演示数据与一键启动脚本。
