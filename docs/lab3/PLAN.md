# 实验三 开发计划与评审记录

版本：v1.0　日期：2026-12-05
角色：本人（人类工程师）负责需求澄清、架构、任务分解、Prompt 设计、代码评审、验证与报告；子 Agent 负责按切片生成代码。所有产物以 `docs/lab3/SPEC.md` 为契约。

---

## 1. 设计产物复核（实验一/二）

复核对象：`requirements.md`、`UML/*.puml`、`UI界面/*`。

| 编号 | 发现 | 判断 | 处置 |
|---|---|---|---|
| A-01 | REQ-007 默认排序“按喜好或是否交推广费”表述含糊，不可验收 | 需澄清 | 定义为 `promo_paid DESC, 最近场次开始时间 ASC`，写入 SPEC §8.2 |
| A-02 | 需求未明确“已发布活动关键字段修改”与“可见性”的冲突 | 需澄清 | 定义为进入 `PENDING_REVIEW` 暂停新报名，已出票继续有效；SPEC §5.3 |
| A-03 | 需求未定义谁有检票权限（“授权场次”） | 缺失数据模型 | 新增 `checkin_assignments` 表，SPEC §4.1 |
| A-04 | 类图缺少 `CheckinAssignment`、`Session` 的票种关联字段、`promo_paid`、`cancel_reason` | 设计缺口 | 更新类图（本轮同步 `.puml`） |
| A-05 | UI 9 个界面无登录页、活动新建/编辑页、候补入口 | 设计缺口 | 新增登录页与组织者编辑页，详情页增加候补按钮；保持视觉一致 |
| A-06 | UI 为 1440×900 绝对定位稿，不能直接作为实现 | 正常 | 仅提取设计 token，手写响应式 CSS；不引用生成 HTML |
| A-07 | “扫码核验”在桌面环境无摄像头 | 环境限制 | 保留票号输入 + 二维码图片展示；扫码作为后续扩展 |
| A-08 | 15 分钟预留不可测试 | 可测试性 | 配置化 `HOLD_SECONDS`，默认 900 |
| A-09 | 名单导出“大数据量转异步”缺少阈值 | 需澄清 | 本轮同步导出，阈值 5000 行以上提示；报告说明 |
| A-10 | REQ-021 性能指标需 100 并发 10 分钟 | 环境限制 | 提供 `scripts/bench.py` 采样 P95，报告如实说明本机环境 |

结论：需求整体可实现，按上表做最小必要修订；不改变任何 REQ 的验收意图。

## 2. 任务分解（Tickets）

每个 Ticket 为一个垂直切片或一个基础层切片，含明确文件边界与验收命令。子 Agent 只允许修改自己 Ticket 内的文件。

### T1 基础设施与持久化
- 文件：`app/__init__.py`、`app/config.py`、`app/db.py`、`app/errors.py`、`app/clock.py`、`app/validators.py`、`app/models.py`、`app/repositories/*.py`、`schema.sql`
- 内容：应用工厂骨架、连接/事务（BEGIN IMMEDIATE、busy 重试）、DDL、行映射、仓储函数、领域异常、校验工具、时钟。
- 验收：`pytest tests/test_db.py tests/test_models.py -q` 通过；`python -m compileall app` 通过；`reserved` 条件更新有单测。

### T2 领域服务
- 文件：`app/services/*.py`（auth、event、query、registration、waitlist、checkin、export、stats、audit）
- 依赖：T1
- 内容：SPEC §7 全部接口、状态机、并发策略、审计、候补递补、核验。
- 验收：`pytest tests/test_state_machine.py tests/test_registration_flow.py tests/test_waitlist.py tests/test_checkin.py -q` 通过。

### T3 HTTP 与页面路由
- 文件：`app/api/*.py`、`app/web/*.py`、`app/security.py`、`app/scheduler.py`、`app/seed.py`、`app/__init__.py`（注册蓝图）
- 依赖：T2
- 内容：全部 API、登录态、权限装饰器、错误处理、CSRF/Origin、页面路由、调度器、演示数据。
- 验收：`pytest tests/test_api_*.py -q` 通过；`flask --app app run` 可启动；`/api/health` 200。

### T4 前端
- 文件：`app/templates/**`、`app/static/**`
- 依赖：T3 的路由名（契约已定，可与 T3 并行）
- 内容：登录、活动列表/详情、我的报名/票、组织者管理/编辑/统计、管理员审核/日志、检票，共 12 个模板；CSS 设计系统；JS 交互。
- 验收：页面 200、无 JS 控制台错误、关键流程可点通、截图对照 UI 稿。

### T5 测试补齐
- 文件：`tests/**`
- 依赖：T3
- 内容：SPEC §11 全部映射；并发 100×3；权限矩阵；幂等；导出统计；日志；E2E（Selenium 可选）。
- 验收：`pytest -q` 全绿；覆盖率 ≥ 75%（services ≥ 85%）。

### T6 质量与交付
- 文件：`pylintrc`、`pyproject.toml`、`requirements.txt`、`README.md`、`scripts/*`、`docs/lab3/VERIFICATION.md`
- 内容：pylint/ruff 清零、复杂度审视、重复代码消除、行数统计、对账/压测脚本、验证记录。
- 验收：`pylint app` ≥ 9.0、`ruff check app tests` 0、`python scripts/count_lines.py` ≥ 3000。

依赖图：T1 → T2 → T3 → T5 → T6；T4 在 T3 契约确定后并行，T6 最后。

## 3. 子 Agent 协作方式

### 3.1 为什么不是“一句话让大模型写完整系统”
一次性生成 3000+ 行会出现：接口漂移、重复实现、上下文截断、无法定位错误。采用“需求 → 存根 + 规约 → 代码”的分解：

1. 人类把需求转成可执行的 SPEC（数据模型、签名、API、错误码、验收）。
2. 每个 Ticket 只给子 Agent 必要的上下文包（SPEC 相关章节 + 相邻文件 + 验收命令），降低漂移。
3. 子 Agent 先输出实现计划与文件清单，再写代码；每完成一个模块自测。
4. 人类逐 Ticket 评审：读 diff、跑测试、跑 lint、做接口冒烟；不通过则带着具体失败信息返工。

### 3.2 Prompt 结构模板（每个 Ticket 复用）

```
[角色] 你是 Python 后端工程师，在既有仓库中实现 Ticket Tn。
[硬约束] 只能修改以下文件：...；不得改 SPEC；不得引入新依赖（除 requirements.txt 已列）。
[上下文] 粘贴 SPEC 第 X 节 + 现有接口签名 + 数据表 DDL。
[任务] 逐文件说明要实现的行为；给出必须覆盖的边界条件。
[完成定义] 运行命令 <...> 必须通过；输出变更文件清单、测试结果、未决问题。
[禁止] 不要写 TODO/pass 占位；不要吞异常；不要用 print；不要改测试来迁就实现。
```

### 3.3 反漂移手段
- 接口签名先由人类写进 SPEC，子 Agent 不得改名。
- 每个 Ticket 附“验收命令”，以测试结果为准，不以自我描述为准。
- 错误码、状态枚举、表名集中定义，禁止各自发明。
- 子 Agent 返回后人类跑 `git diff --stat` 与 `ruff`，发现越界立即回退。

### 3.4 人工评审清单
- 分层：API 是否直接写 SQL；service 是否依赖 Flask。
- 事务：写操作是否在 `transaction()` 内；是否先查后改。
- 权限：每个端点是否有角色/属主校验；越权是否 403。
- 一致性：`reserved` 增减是否成对；终态是否可再流转。
- 错误：异常是否转成统一错误码；是否泄露堆栈。
- SQL：是否参数化；是否有 N+1；索引是否覆盖查询。
- 风格：命名、docstring、行宽、复杂度、重复代码。
- 测试：是否只测 happy path；断言是否具体。

## 4. 里程碑与产出

| 阶段 | 产出 | 检查点 |
|---|---|---|
| M0 | SPEC、PLAN、Prompt 记录 | 本篇 + `PROMPTS.md` |
| M1 | T1 完成 | 单测 + 编译 |
| M2 | T2 完成 | 领域测试 |
| M3 | T3 完成 | API 测试 + 启动 |
| M4 | T4 完成 | 截图 + 流程走查 |
| M5 | T5 完成 | 全量测试 + 覆盖率 + 并发证据 |
| M6 | T6 完成 | lint、行数、报告 |

## 5. 风险与应对

| 风险 | 影响 | 应对 |
|---|---|---|
| SQLite 并发写锁导致 500 | 并发验收失败 | BEGIN IMMEDIATE + busy_timeout + 重试；压测固定线程数 |
| 子 Agent 接口漂移 | 集成失败 | SPEC 锁定签名；每层先跑契约测试 |
| 前端与 API 字段不一致 | 页面空白 | 先定 JSON 示例；E2E 冒烟 |
| 需求歧义导致返工 | 进度 | 复核表 A-01~A-10 已澄清 |
| 生成代码风格差 | 扣分 | T6 专项：ruff --fix + pylint 人工修 |
| 行数不足 1500 | 硬性不达标 | 目标 3000+，按实际统计（排除模板/生成代码） |
