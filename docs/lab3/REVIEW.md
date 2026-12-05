# 实验三 审核与验证方案（Review Gate）

原则：子 Agent 的产出默认不可信，必须由“我”（人类工程师角色）按门禁逐项验收；未过门禁不进下一阶段。每条门禁给出可执行命令与判定标准，结果记入 `docs/lab3/VERIFY.md`。

## 门禁 G1：规格符合性（代码评审）

- 方法：逐文件对照 `docs/lab3/SPEC.md` 第 3、7、8、12 节人工评审；`docs/lab3/REVIEW.md` 记录问题编号、严重级别、修复提交。
- 判定：无 P0/P1 缺陷；P2 缺陷进入待办并在报告中说明。
- 重点：
  1. `api/`、`web/` 不出现 SQL；`services/` 不 import `flask.request/session`。
  2. 所有写操作在 `db.transaction()` 内且写审计日志。
  3. 状态迁移只用条件 `UPDATE ... WHERE status=?`，`rowcount` 判定。
  4. 错误统一 `DomainError`，HTTP 状态与错误码符合契约。
  5. 权限：四角色 × 允许/拒绝矩阵逐项核对（含对象级属主校验）。

## 门禁 G2：自动化测试

```bash
python -m pytest -q                     # 全绿
python -m pytest --cov=app --cov-report=term-missing  # 行覆盖 ≥ 70%
```
- 判定：0 failed；核心服务（auth/event/registration/checkin）覆盖 ≥ 80%。
- 并发用例必须真实多线程、独立连接，不允许串行化伪装。

## 门禁 G3：代码风格

```bash
python -m ruff check app tests scripts
python -m pylint app --rcfile=pylintrc --score=y
```
- 判定：ruff 0 error；pylint ≥ 9.0/10 且无 `E` 级告警；命名/行宽/导入顺序符合 `pyproject.toml`。
- 记录：命令原始输出尾部 + 分数写入 VERIFY.md。

## 门禁 G4：代码异味（人工 + 工具）

- 工具：`ruff` 的 `C4/SIM/B` 规则、`pylint` 的 `duplicate-code`、`vulture`（可选）。
- 人工检查清单：重复的权限判断、过长函数（>60 行）、魔法数、布尔参数、可变默认值、异常吞噬 `except: pass`、N+1 查询、字符串拼 SQL、时区混用。
- 判定：每个异味给出“保留/重构”结论与理由，禁止“为了指标而拆函数”。

## 门禁 G5：功能验证（黑盒）

1. 启动：`python run.py`（或 `flask --app app run`），确认 `http://127.0.0.1:5001` 可访问。
2. 种子：`python scripts/seed_demo.py` 生成四角色账号与演示活动。
3. 逐条走查 `docs/lab3/SPEC.md` 第 11 节映射表，用浏览器（desktop-control 截图）或 `scripts/smoke_api.py` 验证：
   - 游客浏览/搜索/排序；未登录报名被拒（401）。
   - 参与者报名→待确认倒计时→确认→电子票；取消；超时释放（`HOLD_SECONDS=2` 复现）。
   - 满员→候补→有人取消自动递补（通知可见）。
   - 组织者创建→提交→管理员通过/驳回（理由必填）→发布可见；关键字段修改→重新审核。
   - 检票员未授权场次被拒；时间窗外被拒；重复核验幂等；已取消票核验失败。
   - 统计数字与数据库聚合一致；CSV 导出可打开且行数一致；操作日志可筛选。
4. 判定：全部通过；失败项开 issue 并回归。

## 门禁 G6：规模与可运行性

```bash
python scripts/count_lines.py           # 统计 app/ + tests/ 的 Python 有效行（去空行/注释）
```
- 判定：非生成代码 ≥ 1500 行（目标 3500–5000），且 `python -m compileall app` 通过。
- 记录：分目录行数表写入 VERIFY.md。

## 门禁 G7：可复现性

- 全新克隆路径下按 README 步骤安装依赖、初始化、启动、跑测试，一次通过。
- `requirements.txt` 锁定版本；`instance/` 不入库；`.env.example` 提供配置样例。
