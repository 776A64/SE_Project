# 实验三 LLM 协作 Prompt 工程记录

角色设定：我是“人类工程师”，子 Agent 是“实现者”。我不写业务代码，只负责：拆解任务、写规格与存根、给验收标准、审核产物、跑验证、打回重做。

## 0. 总流程：需求 → 存根+规约 → 代码

```
requirements.md + UML + UI 稿
        │  (P1 规格注入)
        ▼
docs/lab3/SPEC.md        技术规格：DDL、状态机、服务签名、API 契约、验收映射
        │  (P2 存根+规约先行)
        ▼
app/**/__init__.py 存根 + docstring + 异常契约 + tests 空壳
        │  (P4 可执行验收)
        ▼
T1 基础设施 → T2 核心服务 → T3 API+前端 → T4 测试/风格 → T5 验证 → T6 报告
        │  (P6 对抗式评审 + P7 反例驱动)
        ▼
REVIEW.md 问题单 → 修复 → 回归 → VERIFY.md 证据
```

## 1. 使用的 Prompt 模式

| 编号 | 模式 | 做法 | 解决的失败模式 |
|---|---|---|---|
| P1 | 规格注入（Context Pack） | 每次派工只给“与本次相关的”需求条款、DDL 片段、接口签名、验收命令，并声明“规格未写到的行为先问，不要自行发明” | 模型自由发挥、命名漂移、接口对不上 |
| P2 | 存根 + 规约先行 | 先产出签名、docstring（前置/后置/异常）、空实现与测试名；我审核后再让填实现 | 一次性生成 3000 行难以评审 |
| P3 | 不变量清单 | 把并发/权限/边界写成 I-01…I-12 编号断言，要求代码注释与测试名引用编号 | “看起来对”但漏掉最后一张票、重复核验等 |
| P4 | 可执行验收 | 派工单直接给命令与阈值（pytest、ruff、pylint、行数），要求自检后附原始输出 | 模型自称“已完成”但跑不起来 |
| P5 | 垂直切片 | 按“基础设施→领域服务→接口/页面→测试→验证”切片，每片可独立运行 | 大爆炸集成，错误定位困难 |
| P6 | 对抗式评审 | 另派子 Agent 以“找 P0/P1 缺陷”为目标审代码，只报可复现问题 | 生成者偏见、自我肯定 |
| P7 | 反例驱动 | 先写失败场景（并发抢最后一张、越权、过期、重复审核），再要求实现通过 | 只覆盖 happy path |
| P8 | 否定式约束 | 明确禁止：拼 SQL、`except: pass`、改测试绕过、引入未批准依赖、`# type: ignore` 掩盖 | 走捷径、掩盖问题 |

## 2. 关键 Prompt 片段（实际使用）

### 2.1 派工单模板

```
角色：你是实现子 Agent，只负责按规格写代码，不修改需求/规格。
输入：docs/lab3/SPEC.md 第 X 节（已给定，不得偏离签名）。
约束：
- 只允许使用 requirements.txt 中的依赖；新增依赖需先申请。
- 分层：api/web 不得写 SQL；services 不得依赖 flask.request。
- 每个写操作必须在 db.transaction() 内并写审计日志。
- 不变量 I-01…I-12 必须在代码注释中标注编号，并有对应测试。
自检（必须附原始输出）：
  python -m pytest -q
  python -m ruff check app tests
  python -m pylint app --rcfile=pylintrc
交付：文件清单 + 自检输出 + 未决问题（如有）。
禁止：修改 tests 断言以通过；使用 except: pass；拼接 SQL 字符串。
```

### 2.2 T1 基础设施派工（摘要）

- 范围：`schema.sql`、`app/{__init__,config,clock,db,errors,security,validators,models}.py`、`repositories/*`、`scripts/init_db.py`、`tests/conftest.py`。
- 验收：空库可初始化；外键/WAL 生效；事务回滚测试通过。
- 结果：见 VERIFY.md T1 小节。

### 2.3 T2 核心服务派工（摘要）

- 范围：`auth/event/query/registration/waitlist/checkin` 六个 service + 单测。
- 必测反例：最后一张票并发、重复确认、过期释放、越权审核、驳回无理由、未授权场次检票、重复核验。
- 验收：`pytest tests/test_*_service.py` 全绿；并发用例 20 线程仅 1 成功。

### 2.4 T3 API + 前端派工（摘要）

- 范围：`app/api/*`、`app/web/*`、`templates/*`、`static/*`。
- 约束：页面数据一律来自 `/api`；CSS 变量对齐 UI 稿色值；无 JS 框架。
- 验收：9 个页面可打开无 console error；关键流程可点通。

### 2.5 T4 测试与风格（摘要）

- 范围：补齐 API 契约测试、端到端冒烟、覆盖率、ruff/pylint 清零。
- 验收：覆盖率 ≥70%；ruff 0；pylint ≥9.0。

### 2.6 T5 独立评审（摘要）

- 提示词：“你是挑剔的评审者，只报能复现的缺陷，按 P0/P1/P2 分级，给出复现步骤与期望行为；不要重写代码。”
- 产物：`docs/lab3/REVIEW_FINDINGS.md`，我逐条裁决后转 issue。

## 3. 踩坑与修正（真实记录）

1. 首次派工只给了“实现整个系统”，子 Agent 长时间不落盘 → 改为“先骨架、每文件即写盘、5 分钟检查点”，并要求进度回报。
2. 规格里 `remaining` 未定义并发口径 → 补 I-03“余票查询与扣减在同一事务内以聚合值为准”，避免把“缓存余票”写进实现。
3. 子 Agent 倾向用 `try/except Exception` 包住业务 → P8 明令禁止，改为 `DomainError` 显式抛出。
4. PlantUML 渲染工具下载被环境策略拦截 → 不阻塞主线：保留 `.puml` 源文件，报告用文字描述图，渲染作为可选步骤。
