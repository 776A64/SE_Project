# 代码评审与质量门禁

原则：大模型生成的代码按“草稿”对待，必须经过人工评审和可执行命令验收；未过门禁不进入下一阶段。最终结果记录在 [`VERIFY.md`](VERIFY.md)。

## 1. 代码评审清单

| 维度 | 检查点 |
|---|---|
| 分层 | `api/`、`web/` 不写 SQL；`services/` 不 import `flask.request/session`；仓储只做数据访问 |
| 事务 | 写操作在 `db.transaction()` 内；先查后改的并发路径改为条件 `UPDATE`；嵌套调用走 SAVEPOINT |
| 权限 | 每个端点有角色或属主校验；四角色 × 允许/拒绝矩阵逐项核对；越权返回 403 |
| 一致性 | `reserved` 增减成对；报名/票/核验状态迁移只用条件更新；终态不可再流转 |
| 错误 | 业务异常统一 `AppError`；HTTP 状态与错误码符合 SPEC；不向前端泄露堆栈 |
| SQL | 全部参数化；排序字段用白名单；检查 N+1 与缺失索引 |
| 风格 | 行宽 100；模块/函数 docstring；类型标注；导入顺序；圈复杂度 |
| 测试 | 不只覆盖正常路径；并发、幂等、越权、截止、时间窗均有反例 |

## 2. 质量门禁

### G1 构建与启动

```bash
python -m compileall -q app scripts run.py
python -m scripts.init_db
```

判定：编译无错误；空库可初始化；`python run.py` 后 `/api/health` 返回 200。

### G2 自动化测试

```bash
python -m pytest -q
```

判定：0 failed，当前 191 passed。课程环境未安装覆盖率插件，不强制覆盖率数字，改用 [`TESTPLAN.md`](TESTPLAN.md) 的需求到用例映射逐条核对。

### G3 风格与静态检查

```bash
python -m ruff check app tests scripts
python -m pylint app --rcfile=pylintrc --score=y
```

判定：ruff 0 条；pylint ≥ 9.0/10 且无 `E` 级告警。行宽、命名、导入顺序由 `pyproject.toml` / `pylintrc` 固定。

### G4 并发验收

```bash
python -m pytest tests/test_concurrency.py -q
```

判定：100 线程 × 3 轮争 1 个名额，每轮成功数恰为 1，`reserved == 1`，报名记录数为 1。

### G5 接口烟测

```bash
python tools/smoke_api.py
```

判定：22 项断言全部通过；覆盖未登录、CSRF、幂等、越权、检票、统计与导出。

### G6 浏览器功能验证

```bash
cd tools/e2e && node smoke.mjs
```

判定：11 项检查通过；1440px 与 375px 无横向滚动；控制台无 500/JS 异常；截图保存在 [`shots/`](shots)。

### G7 演示数据与对账

```bash
python -m scripts.seed_demo --reset
python -m scripts.reconcile
```

判定：种子生成 14 个账号、14 个活动、22 条报名；`reconcile=0`。

### G8 代码规模

```bash
python -m scripts.count_lines
```

判定：Python 有效行 ≥ 1500（实测约 1 万行）；不含 GUI 设计器生成代码。

## 3. 评审发现（摘录）

| 严重级别 | 位置 | 问题 | 处理 |
|---|---|---|---|
| P1 | `db.transaction()` | 服务互调时重复 BEGIN，抛 “cannot start a transaction within a transaction” | 内层改 SAVEPOINT，补 3 个测试 |
| P1 | `registration_service.create` | 唯一索引冲突后未归还名额，`reserved` 泄漏 | 捕获 `IntegrityError` 先 `release` 再返回 |
| P1 | `checkin_service.lookup` | 未授权时仍返回场次与报名信息 | 授权判断前移，未授权只返回 `NOT_AUTHORIZED` |
| P2 | `events._search_clauses` | LIKE 未转义 `%` / `_`，搜索会匹配全部 | 转义并加 `ESCAPE '\'` |
| P2 | `stats_repo.sessions_detail` | 票种缺少 `confirmed/checked_in`，统计页显示 0 | SQL 按场次、票种聚合后注入 |
| P2 | `my.js` | 已取消/过期报名仍显示二维码 | 仅 `CONFIRMED/CHECKED_IN` 且票有效时渲染 |

结论：P1 问题全部修复并有回归测试；P2 已修复或在 `API_NOTES.md` 中说明取舍。没有为了指标而拆分函数或改写历史记录。
