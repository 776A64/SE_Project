# 大模型辅助开发记录

本文件记录实验三中使用大模型辅助开发的过程、提示词策略、实际偏差与修正，作为报告第 4 节的补充材料。

使用方式：对话式 AI 编程助手（DeepSeek / Claude 等通用模型），我负责设计、评审与验收，模型负责按模块起草代码和测试。所有代码最终都在本地运行过测试与静态检查。

## 1. 工作方式

```text
需求 / UI / UML 复核
   ↓ 写 SPEC.md（数据字典、DDL、状态机、服务签名、错误码、安全契约）
按模块与 AI 对话：一次只做一个模块或一组文件
   ↓ 每轮给：目标 + 必读章节 + 现有签名 + 验收命令 + 禁止事项
AI 产出实现与测试 → 本地跑 pytest / ruff / pylint / compileall
   ↓ 我读 diff、补反例、修边界 → 偏差写回 SPEC
集成 → 接口烟测 / 浏览器 E2E → 报告
```

模块顺序：持久化与模型 → 服务层 → API 与页面路由 → 前端 → 测试与演示数据 → 质量收尾。

## 2. 提示词策略

1. **契约先行**：先写 `SPEC.md` 的服务签名、异常类型、HTTP 状态和字段名，再让模型实现。多轮对话之间不共享上下文，全靠契约对齐。
2. **给必读清单，不粘贴全文**：提示词里只写“读 `SPEC.md` §5/§7 和 `app/repositories/events.py` 的现有签名”，要求先读再写。整篇需求贴进 prompt 会稀释注意力，模型容易编造字段。
3. **限定改动范围**：每轮明确“只允许修改 `app/services/*.py`”或“只允许修改模板与静态资源”，避免模型跨层顺手改，集成时难以定位问题。
4. **可执行验收**：每轮结尾给 `pytest / ruff / pylint / compileall` 命令，要求模型先自检；我再复跑。首版曾有 28 个测试通过但 pylint 仍报 3 处 `R0902`，说明“自检通过”不等于“验收通过”。
5. **反例驱动**：测试不写“能创建活动”，而写“100 个线程争最后 1 个名额只成功 1 个”“重复审核返回 409”“时间窗外检票不改状态”“越权导出 403”。
6. **让模型列出不确定项**：要求“偏离 SPEC 或无法确定的地方单独列出”，把隐性决策暴露出来再裁决，例如登录失败计数放进程内、未新增失败记录表。
7. **小步生成**：先完成持久化与 28 个测试，再写服务层，最后接 API；每步都能运行和回归，避免一次生成六千行后无法定位是契约错还是实现错。

## 3. 示例提示词（报名服务）

```text
你是一名 Python 后端工程师，请在这个仓库中实现报名服务。

## 必读
1. docs/lab3/SPEC.md 的 §5（状态机）、§7（服务签名）、§12（错误码）
2. app/repositories/registrations.py、app/repositories/tickets.py 的现有函数签名
3. app/services/common.py 的 Service 基类与事务写法

## 任务
实现 app/services/registration_service.py：
- create(actor, session_id, ticket_type_id, idempotency_key, now=None)
- confirm(actor, registration_id)、cancel(actor, registration_id, reason)

## 约束
- 不新增依赖；SQL 只出现在 repositories；不吞异常；错误消息用中文；行宽 ≤100
- 写操作必须在 db.transaction() 内，并与审计日志同事务
- 先写失败用例，再补实现

## 自检
python -m pytest tests/test_services_business.py -q
python -m ruff check app/services tests
python -m pylint app/services --rcfile=pylintrc --score=y

## 输出
文件清单、公开函数签名、测试结果、偏离 SPEC 的地方、未决问题
```

更多轮次的提示词要点记录在第 5 节的“主要修改”列。

## 4. 实际偏差与修正

| # | 现象 | 根因 | 修正 |
|---|------|------|------|
| 1 | 首版没有登录、口令散列和权限工具 | SPEC 只把安全写在 API 层，服务层也需要 actor 校验 | 补 SPEC §7.1 的函数级安全契约，再补一轮实现 `app/security.py` 与测试 |
| 2 | 服务组合调用时 `db.transaction()` 抛 “cannot start a transaction within a transaction” | 事务实现假设每次新建连接 | 外层 `BEGIN IMMEDIATE`，内层 `SAVEPOINT sp_N`，补 3 个嵌套事务测试 |
| 3 | 搜索 `%` 会匹配全部活动 | LIKE 未转义通配符 | 仓储层转义 `\ % _` 并加 `ESCAPE '\'`，补测试 |
| 4 | 并发下 `reserved` 可能多占 | 唯一索引兜底失败后未归还名额 | 捕获 `IntegrityError` 先 `release` 再返回或抛错 |
| 5 | 前端注册密码规则 6 位，服务端要求 8 位 | 两侧校验规则各写各的 | 统一为“≥8 位且含字母数字”，登录页同步提示 |
| 6 | 审计动作名有 `CREATE_EVENT` 与 `EVENT_CREATE` 两套 | 不同模块各自命名，没有统一词表 | 在 `audit_service.canonical_action()` 单点归一，种子与筛选项统一 |
| 7 | 统计页场次分布与票种“已确认/已核验”恒为 0 | 统计接口只返回 `quota/reserved`，前端读 `confirmed/checked_in` | 仓储 `_SESSIONS_SQL` 按 `(session_id, ticket_type_id)` 聚合，服务层再汇总 |
| 8 | 已取消/过期报名仍显示二维码与票号 | 前端只判断票对象是否存在，未看报名与票状态 | `my.js` 仅在 `CONFIRMED/CHECKED_IN` 且票非 `CANCELLED` 时渲染二维码 |
| 9 | 审核详情“提交/更新时间”显示 `—` | 详情模型缺少时间字段 | `EventSummary` 增 `submitted_at/approved_at/updated_at` 并序列化 |

这些问题的共同点不是“模型能力不够”，而是契约没写清或验收没覆盖。把修正写回 SPEC 和测试后，同类问题没有再出现。

## 5. 效果与人工修改

| 模块 | 对话轮次 | 首版情况 | 主要人工修改 |
|---|---:|---|---|
| 持久化与模型 | 3 | 28 个测试通过，pylint 仍报 3 处 `R0902` | 事务改 SAVEPOINT、LIKE 转义、`reserved` 条件更新、补边界测试 |
| 服务层 | 3 | 服务测试基本通过 | 分页默认值、拒审状态码 422→400、检票结果枚举与越权顺序 |
| API 与页面路由 | 2 | 85 个 API/页面测试通过 | 检票鉴权前置、错误信封统一、URL 前缀与页面守卫 |
| 前端 | 3 | 13 个模板、13 个 JS 模块可运行 | `nav_active` 裸文本、移动端断点、二维码失败回退、失效票处理 |
| 测试与演示数据 | 2 | 12 个种子测试通过 | 统计口径统一、登录页演示密码回归测试 |

## 6. 局限

- 没有安装覆盖率插件（课程环境不额外下载），以 `TESTPLAN.md` 的需求到用例映射代替覆盖数字。
- 登录失败计数放在进程内（5 次 / 300 秒），因为 schema 没有登录失败表；重启即清零，报告中已标注。
- 大模型写的测试偏爱正常路径，并发、幂等、越权等反例需要我逐条补。
- 性能只在单机 SQLite 上做了 100 线程验证，不代表生产环境结论。
