# 实验三验证记录

本文件汇总各质量门禁的**最终可复现结果**。命令均在仓库根目录、`C:\anaconda3\envs\py313` 下执行；日期 2026-12-05。

## G1 构建与启动

```text
$ python -m compileall -q app scripts run.py
(无输出，退出码 0)

$ python -m scripts.init_db
schema 初始化完成
```

## G2 自动化测试

```text
$ python -m pytest tests -q
190 passed in 76.21s
```

- 15 个测试文件，覆盖持久化、仓储、安全、服务、API、页面路由、演示数据、并发。
- 未安装覆盖率插件（课程环境不允许额外下载），以 `docs/lab3/TESTPLAN.md` 的 E2E-01~27 需求映射和用例清单替代覆盖率数字。

## G3 风格与静态检查

```text
$ python -m ruff check app tests scripts
All checks passed!

$ python -m pylint app --rcfile=pylintrc --score=y
Your code has been rated at 10.00/10
```

- ruff：`line-length = 100`，规则集 `E,F,W,I,N,UP,B,C4,SIM,RUF`，忽略 `E501` 与 `RUF001~003`（中文全角标点）。
- pylint：10.00/10，0 条消息。

## G4 并发验收（REQ-014）

```text
$ python -m pytest tests/test_concurrency.py -q
...
100 线程 × 3 轮争 1 张票：每轮成功数 = 1，reserved = 1，报名记录数 = 1
```

## G5 接口烟测

```text
$ python tools/smoke_api.py
通过 22 项，失败 0 项
```

覆盖未登录列表、价格降序、CSRF 403、登录、报名幂等（201→200）、确认出票、二维码 PNG、越权取消、未授权检票不泄露场次、403、重复核验、统计、CSV BOM、日志与待审队列。

## G6 浏览器功能验证

```text
$ cd tools/e2e && node smoke.mjs
通过 11/11
```

- 真实 Chrome（Playwright）走完：列表 → 详情 → 报名 → 我的报名 → 电子票 → 组织者管理 → 统计 → 管理员审核 → 操作日志 → 检票。
- 1440px 与 375px 均无横向滚动；控制台无 500/JS 异常。
- 截图：`docs/lab3/shots/`。

## G7 演示数据与对账

```text
$ python -m scripts.seed_demo --reset
对账结果：reconcile=0（全部票种 reserved 与有效报名数一致）
```

- 演示数据：14 个账号、14 个活动、16 个场次、23 个票种、22 条报名、20 张票、6 条核验、3 条候补、8 条检票授权、131 条操作日志。

## G8 代码规模

```text
$ python -m scripts.count_lines
+----------+--------+----------+----------+
| 目录     | 文件数 | 原始行数 | 有效行数 |
+----------+--------+----------+----------+
| app/     |     40 |     6227 |     5325 |
| tests/   |     17 |     4562 |     3928 |
| scripts/ |      5 |     1172 |     1009 |
| 合计     |     62 |    11961 |    10262 |
+----------+--------+----------+----------+
```

手写 Python 业务代码（`app/` + `scripts/`）= **6,334 行**，全部手写，无 GUI 生成代码；Jinja2、CSS、JavaScript 未计入 Python 行数。

## 结论

八项门禁全部通过，无未关闭的阻塞缺陷。遗留限制：未接入覆盖率插件；性能仅在单机 100 线程下验证；扫码输入降级为手工输入票号/粘贴二维码内容（A-07）。
