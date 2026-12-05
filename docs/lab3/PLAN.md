# 实验三 开发计划

版本：v1.0　日期：2026-12-05

## 1. 范围与约束

在实验一需求（`requirements.md`）和实验二设计（`UML/`、`UI界面/`）的基础上，实现“拾光现场”活动票务与报名系统，并完成风格检查、测试与功能验证。

- 技术栈：Python 3.13、Flask 3.1、SQLite（stdlib `sqlite3`）、Jinja2、原生 ES Modules。
- 规模：Python 业务代码不少于 1500 行（不含 GUI 工具生成代码）。
- 质量：`pytest` 全绿；`ruff` 零告警；`pylint app` 不低于 9.0/10；`compileall` 通过。
- 运行形态：本机 Web 应用，`python run.py` 后访问 `http://127.0.0.1:5001`。

## 2. 设计产物复核

复核对象：`requirements.md`、`UML/*.puml`、`UI界面/*`。只做实现所必需的最小修订，不改变任何 REQ 的验收意图。

| 编号 | 发现 | 判断 | 处置 |
|---|---|---|---|
| A-01 | REQ-007 默认排序“按喜好或是否交推广费”不可验收 | 需澄清 | 定义为 `promo_paid DESC, 最近场次开始时间 ASC`，写入 SPEC §8 |
| A-02 | 已发布活动修改关键字段后是否重审未说明 | 需澄清 | 进入 `PENDING_REVIEW` 暂停新报名，已出票继续有效 |
| A-03 | “检票授权场次”缺少数据模型 | 设计缺口 | 新增 `checkin_assignments` 表 |
| A-04 | 类图缺少 `CheckinAssignment`、`promo_paid`、`cancel_reason` 等字段 | 设计缺口 | 更新 `.puml` 并重新导出 PNG |
| A-05 | UI 9 个界面缺登录页、活动编辑页、候补入口 | 设计缺口 | 补登录页与组织者编辑页，详情页加候补按钮 |
| A-06 | UI 为 1440×900 绝对定位稿，不能直接作为实现 | 正常 | 只提取颜色、圆角、间距等设计 token，手写响应式 CSS |
| A-07 | 桌面环境无摄像头，无法真实扫码 | 环境限制 | 支持票号输入与二维码图片展示，扫码作为后续扩展 |
| A-08 | 15 分钟预留无法在演示中等待 | 可测试性 | `HOLD_SECONDS` 配置化，默认 900，演示时可改小 |
| A-09 | 名单导出未定义大数据量策略 | 需澄清 | 同步导出，超过 5000 行给出提示 |
| A-10 | REQ-021 要求 100 并发 10 分钟 | 环境限制 | 提供 100 线程 × 3 轮并发用例，报告如实说明单机环境 |

## 3. 开发阶段

每个阶段都以“可运行、可回归”为完成标准，不把问题留到集成阶段。

| 阶段 | 内容 | 完成标准 |
|---|---|---|
| S0 规格与骨架 | `SPEC.md`、配置、应用工厂、`schema.sql` | 应用可创建、空库可初始化 |
| S1 持久化 | 连接与事务、领域模型、仓储、校验器 | `test_db/test_models/test_repositories` 通过 |
| S2 服务层 | auth、event、query、registration、waitlist、checkin、audit、stats、export | 服务测试通过；并发用例可复现不超卖 |
| S3 接口与路由 | `app/api/`、`app/web/`、安全钩子、调度器 | `test_api_*`、`test_web` 通过；`/api/health` 返回 200 |
| S4 前端 | 13 个模板、`app.css`、各页面 ES Module | 13 个页面可打开，主流程可点通，375px 无横向滚动 |
| S5 数据与验收 | `seed_demo.py`、接口烟测、浏览器 E2E、对账 | `reconcile=0`；22 项接口断言、11 项浏览器检查通过 |
| S6 质量收尾 | 风格、代码异味、行数、报告 | ruff 0、pylint 10.00、`pytest` 全绿、PDF 可生成 |

依赖关系：S0 → S1 → S2 → S3 → S4 → S5 → S6。S4 可以在 S3 的接口字段确定后提前开始，但字段以 `SPEC.md` 为准。

## 4. 与大模型的分工

- 我负责：需求复核、数据模型与接口契约、任务拆分、代码评审、测试与验收、文档和报告。
- 大模型负责：按模块起草实现与测试，先给文件计划与函数签名，再补实现。
- 每轮只处理一个模块或一组文件，给清楚上下文（SPEC 章节、现有签名、验收命令），避免一次生成整个系统。
- 每轮结束在本地跑 `pytest / ruff / pylint / compileall`，读 diff，把偏差写回 `SPEC.md` 或 `AI_LOG.md`。

具体提示词和逐轮修正见 [`AI_LOG.md`](AI_LOG.md)。

## 5. 风险与应对

| 风险 | 影响 | 应对 |
|---|---|---|
| SQLite 并发写锁导致 500 | 并发验收失败 | WAL、`busy_timeout`、`BEGIN IMMEDIATE` + 有限重试 |
| 服务层与接口层字段不一致 | 页面空白或统计为 0 | 先定 JSON 字段与示例，接口测试和 E2E 双重校验 |
| 需求歧义导致返工 | 进度 | 复核表 A-01~A-10 先澄清再实现 |
| 大模型生成代码风格差 | 风格分被扣 | ruff 自动修复 + pylint 逐条处理，不靠事后“洗”代码 |
| 生成代码缺少边界处理 | 并发/幂等缺陷 | 反例驱动测试：最后一张票、重复报名、越权、时间窗外 |
| 行数不足 1500 | 硬性不达标 | 按模块统计有效行，当前约 1 万行 |

## 6. 里程碑检查点

| 检查点 | 证据 |
|---|---|
| M1 持久化完成 | `pytest tests/test_db.py tests/test_models.py tests/test_repositories.py -q` |
| M2 服务完成 | `pytest tests/test_services_business.py tests/test_concurrency.py -q` |
| M3 接口完成 | `pytest tests/test_api_auth.py tests/test_api_events.py tests/test_api_registration.py -q` |
| M4 前端完成 | 浏览器截图 `docs/lab3/shots/`，375px 检查 |
| M5 验收完成 | `python tools/smoke_api.py`、`cd tools/e2e && node smoke.mjs` |
| M6 收尾完成 | `VERIFY.md` 的 G1~G8 记录 |
