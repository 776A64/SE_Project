# 拾光现场 · 活动票务与报名系统

软件工程课程实验一~三的实现仓库。实验一完成需求分析（`requirements.md`），实验二完成 UI 与 UML 设计（`UI界面/`、`UML/`），本仓库为实验三的软件实现：一个基于 **Flask + SQLite** 的本地 Web 应用，覆盖活动发布、报名出票、候补递补、现场检票、名单统计与操作审计。

## 1. 技术栈

| 层 | 选型 | 说明 |
| --- | --- | --- |
| 运行时 | Python 3.13 | 虚拟环境与依赖见 `requirements.txt` |
| Web | Flask 3.1 | 应用工厂 `app/__init__.py`，蓝图见 `app/api/`、`app/web/` |
| 持久化 | SQLite 3（stdlib `sqlite3`） | 建表 DDL 于 `schema.sql`，WAL 模式，无 ORM |
| 模板 | Jinja2 | 服务端渲染页面骨架，数据由前端 `fetch` 加载 |
| 前端 | 原生 ES Modules + CSS | `app/static/js/*.js`，无构建步骤 |
| 二维码 | segno | 电子票二维码由服务端生成 PNG |
| 测试/质量 | pytest、ruff、pylint | `pyproject.toml`、`pylintrc` |

## 2. 快速开始

```bash
# 1) 安装依赖（建议在虚拟环境中）
python -m pip install -r requirements.txt

# 2) 初始化数据库并写入演示数据
python -m scripts.init_db
python -m scripts.seed_demo --reset

# 3) 启动
python run.py            # http://127.0.0.1:5001
```

演示账号（密码见 `docs/lab3/DEMO_DATA.md`）：

| 账号 | 角色 | 用途 |
| --- | --- | --- |
| `admin` | 平台管理员 | 活动审核、操作日志、全平台统计 |
| `org` | 组织者（兼参与者） | 创建/提交活动、名单统计、CSV 导出 |
| `alice` / `bob` / `carol` | 参与者 | 报名、确认、候补、电子票 |
| `staff01` / `staff02` | 检票人员 | 现场验票（按场次授权） |

## 3. 目录结构

```text
app/
  __init__.py        应用工厂、蓝图注册、错误处理
  config.py          配置（DATABASE/HOLD_SECONDS/SECRET_KEY…）
  db.py              连接、事务（BEGIN IMMEDIATE/SAVEPOINT）、schema 初始化
  models.py          dataclass 领域模型（Event/Session/TicketType/Registration…）
  security.py        口令哈希、登录态、角色与属主校验、CSRF
  errors.py          统一 DomainError 与 HTTP 状态映射
  validators.py      字段校验
  api/               JSON API 蓝图（只做解析→service→序列化）
  web/               页面路由（Jinja2 模板）
  services/          业务服务（auth/event/query/registration/waitlist/checkin/stats/export/audit）
  repositories/      SQL 访问层（每表一个模块）
  templates/         Jinja2 模板（列表/详情/我的报名/检票/审核/日志…）
  static/            app.css + js/（api、ui、各页面模块）
schema.sql           建表 DDL（触发器/索引/约束）
scripts/             init_db / seed_demo / reconcile / count_lines
tests/               单元与集成测试（pytest）
docs/lab3/           实验三的规格、开发计划、AI 协作记录、测试计划与验证证据
tools/              接口烟测、浏览器 E2E、PlantUML 渲染工具
UML/                 类图/时序图/状态图/用例图/组件图（PlantUML）
UI界面/              实验二界面设计稿
```

## 4. 测试与质量门禁

```bash
python -m pytest tests -q                       # 全量测试
python -m ruff check app tests scripts          # 风格（line-length=100）
python -m pylint app --rcfile=pylintrc --score=y
python -m compileall -q app                     # 语法编译
python scripts/count_lines.py                   # 有效代码行统计
python -m scripts.reconcile                     # 票种 reserved 与有效报名数对账
```

## 5. 关键设计

- **状态机**：活动 `DRAFT → PENDING_REVIEW → PUBLISHED/REJECTED`，可 `CANCELLED`；报名 `PENDING → CONFIRMED → CHECKED_IN`，另有 `CANCELLED/EXPIRED/NO_SHOW`。
- **最后名额不超卖**：`UPDATE ticket_types SET reserved = reserved + 1 WHERE id = ? AND reserved < quota`，以 `rowcount` 判定，配合 `BEGIN IMMEDIATE` 与唯一索引兜底。
- **15 分钟预留**：报名即占位，`expires_at` 到期由 `expire_due()` 释放并推进候补（应用启动后台线程 + 请求前轻量清理）。
- **检票幂等**：票状态 `VALID → USED` 条件更新，重复核验返回 `ALREADY_CHECKED_IN`，不产生第二条核验记录。
- **审计**：关键写操作与业务事务同事务写入 `operation_logs`，管理员可按时间/操作人/动作筛选。

更完整的契约见 `docs/lab3/SPEC.md`，设计与取舍见 `docs/lab3/DECISIONS.md`，验证记录见 `docs/lab3/VERIFY.md`。

## 6. 文档与验证工具

- 实验三报告由 `docs/lab3/build_report.py` 生成，报告文件属于本地产物，不纳入版本库；全部文档导航见 [`docs/lab3/README.md`](docs/lab3/README.md)。
- `tools/smoke_api.py`：对运行中的服务做 22 项接口断言（需先启动 `python run.py`）。
- `tools/e2e/smoke.mjs`：用 Playwright 驱动本机 Chrome 走 11 项页面检查。首次使用：

  ```bash
  cd tools/e2e
  npm ci
  node smoke.mjs
  ```

- `tools/plantuml.jar`：重新渲染 `UML/*.puml` 用，不参与运行时；未纳入版本库（`.gitignore`），需要时从 PlantUML 官方发布页下载同版本。
