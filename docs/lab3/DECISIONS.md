# 实验三 关键决策记录（ADR）

记录“为什么这样做”，供实验报告引用。日期：2026-12-05。

## ADR-01 用 Flask + SQLite 实现，而不是桌面 GUI 或前后端分离双工程

- 背景：实验二 UI 稿为 Web 风格（9 个页面），REQ-025 明确要求前后端分离；课程后续实验还要做测试与分析。
- 决策：单仓库 Flask 应用，服务端 Jinja2 只负责首屏骨架，页面数据全部走 `/api/*` JSON；SQLite 单文件数据库。
- 理由：①与 UI 稿一致，浏览器即可运行，不依赖额外桌面运行时；②“接口 + 页面”分层使并发、权限、CSRF 等需求可被自动化测试直接验证；③单进程可复现，适合课程环境；④`sqlite3` 为标准库，零外部服务依赖。
- 代价：SQLite 写并发有限，故选 WAL + `BEGIN IMMEDIATE` 短事务（见 ADR-04），并在报告中如实说明容量边界（对应 A-08）。

## ADR-02 用“预留（HOLD）+ 待确认”建模 15 分钟倒计时

- 背景：REQ-010/016/017 要求提交报名后 15 分钟内确认，超时释放名额；REQ-011 余票必须扣除“预留占用”。
- 决策：`registrations` 单表状态机 `PENDING / CONFIRMED / CANCELLED / EXPIRED / CHECKED_IN / NO_SHOW`，`expires_at` 仅在 PENDING 期间有效；`ticket_types.reserved` 作为**原子计数器**（条件 `UPDATE ... WHERE reserved < quota`），余票 = `quota - reserved`。
- 理由：计数器把“检查+占用”压成一条原子 UPDATE，最后一张票的并发判定不依赖读后写；比每次聚合 `count(*)` 更易加索引，也便于 `scripts/reconcile.py` 对账。
- 代价：计数器与明细可能漂移，故提供对账脚本并在测试中校验 `reserved == 明细数`；任何释放路径都必须同事务递减。

## ADR-03 并发正确性靠数据库条件更新，而不是应用层锁

- 背景：REQ-013“最后一张票并发报名只能一人成功”、REQ-005“取消与核验并发只能一方成功”、REQ-003“重复审核仅首次有效”。
- 决策：所有状态迁移用 `UPDATE ... WHERE id=? AND status=?`，以 `rowcount==1` 判定成功；名额占用用 `UPDATE ticket_types SET reserved=reserved+1 WHERE id=? AND reserved<quota`；释放用 `reserved=reserved-1 WHERE reserved>0`；SQLite 部分唯一索引兜底“同一用户同一场次仅一条有效报名”。
- 理由：不用进程内 `threading.Lock`，因为多进程/多连接下无效；条件更新在任何隔离级别下都成立，且失败路径可测试。
- 代价：冲突时返回 409，前端需提示刷新；测试需并发用例覆盖（见 `tests/test_concurrency.py`）。

## ADR-04 SQLite 采用 WAL + busy_timeout + 短事务

- 决策：连接建立即 `PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON; PRAGMA busy_timeout=5000`；写事务统一 `BEGIN IMMEDIATE`；事务内不做网络/文件 IO。
- 理由：WAL 允许读写并行，`BEGIN IMMEDIATE` 避免升级锁死锁；5s 超时覆盖课程压测的最坏排队。
- 代价：`instance/app.db` 会伴随 `-wal/-shm` 文件；备份需 `sqlite3 .backup`。

## ADR-05 鉴权用签名 Cookie 会话 + 角色守卫，CSRF 用同源校验

- 决策：Flask `session`（`SECRET_KEY` 来自环境变量，缺省为开发值并在启动日志警告）；密码 PBKDF2-SHA256（`werkzeug.security`，迭代 60 万）；写接口要求 `Origin` 同源或 `X-Requested-With`；`login_required` / `roles_required` 装饰器统一 401/403。
- 理由：课程环境无 HTTPS，避免自造 token 协议；同源校验足以防浏览器跨站表单（SameSite=Lax 兜底）。
- 代价：非浏览器客户端需带 `X-Requested-With`；报告中说明生产应使用 HTTPS + 独立 CSRF token。

## ADR-06 审计日志与业务写入同事务，失败日志单独事务

- 决策：`audit_service.log(conn, ...)` 接收调用方连接，成功操作与业务变更同事务提交；失败操作回滚后用新连接补写 `result=FAILURE`。
- 理由：REQ-022 要求可追溯且不得因日志失败丢业务；同事务保证“有变更必有日志”。
- 代价：失败日志可能因进程崩溃丢失，报告列为已知限制。

## ADR-07 检票以“票号 + 场次授权 + 时间窗”三重校验

- 决策：票号 `EVT-{event_id}-{seq}` 全局唯一；核验时校验票存在、所属场次、状态 CONFIRMED、当前时间在检票窗、检票人被 `checkin_assignments` 授权；核验幂等（重复核验返回首次时间，不重复计数）。
- 理由：A-03/A-07 澄清了授权模型和无摄像头环境的实现方式；幂等避免网络重试造成重复入场。
- 代价：跨场次通用票不支持（需求未要求）。

## ADR-08 前端不引入框架，按 UI 稿手写设计系统

- 决策：原生 ES Modules + `fetch`，CSS 变量复刻 UI 稿的深蓝侧栏/暖橙主色/卡片圆角；每个页面一个 JS 模块。
- 理由：避免构建链（Node/npm）成为课程环境负担；代码量可计入统计且便于逐行审阅。
- 代价：组件复用靠函数模板，复杂交互需手写；报告“代码异味”章节以此为例说明取舍。

## ADR-09 测试分层：服务层单元 + API 契约 + 并发 + 端到端冒烟

- 决策：pytest；`tests/conftest.py` 提供临时库与 `client`；并发用例用多线程 + 独立连接；端到端用 `requests` 对真实启动的进程做冒烟（不默认跑 Selenium，避免浏览器驱动不稳定，Selenium 作为可选标记）。
- 理由：课程验收要可复现；Selenium 在 CI/无头环境易碎，故降级为可选。
- 代价：前端交互正确性主要靠手工核对截图与 JS 单测（如有）。

## ADR-10 需求/UML 的合理修订

- 修订 1：`requirements.md` 增加附录 A（A-01~A-08），把“默认排序、重新审核范围、检票授权、预留时长、导出上限、可见性、无摄像头验票、性能口径”写成可测试条款。
- 修订 2：UML 类图新增 `CheckinAssignment`（检票员-场次授权）及 `AccessMode`、`ReviewStatus`、`RegistrationStatus` 枚举，修正“检票权限”无处落表的问题。
- 理由：实现时发现原图缺少授权实体，若不补则 REQ-013 无法落地；修订保持原意图，仅补实现细节。
