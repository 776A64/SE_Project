# 实验三文档索引

交付物是根目录的代码与 [`实验三报告.pdf`](实验三报告.pdf)；本目录保存设计契约、协作过程与验证证据，便于复现和答辩时追溯。

## 交付与验证

| 文件 | 内容 |
| --- | --- |
| [`实验三报告.md`](实验三报告.md) / [`实验三报告.pdf`](实验三报告.pdf) | 实验报告（PDF 为提交版，6 页） |
| [`VERIFY.md`](VERIFY.md) | G1~G8 质量门禁的最终命令与原始结果 |
| [`TESTPLAN.md`](TESTPLAN.md) | 需求 → 用例映射，E2E-01~27 手工/自动验证清单 |
| [`shots/`](shots) | 浏览器功能验证截图（列表、详情、报名、票、统计、审核、日志、检票） |

## 设计与契约

| 文件 | 内容 |
| --- | --- |
| [`SPEC.md`](SPEC.md) | 实现契约：分层、DDL、状态机、并发策略、服务签名、HTTP API、页面路由 |
| [`DECISIONS.md`](DECISIONS.md) | 关键技术决策与取舍（AD-01~） |
| [`API_NOTES.md`](API_NOTES.md) | 接口实现与规格的差异、序列化字段说明 |
| [`DEMO_DATA.md`](DEMO_DATA.md) | 演示账号、活动与报名数据规格 |

## 过程与协作

| 文件 | 内容 |
| --- | --- |
| [`PLAN.md`](PLAN.md) | 任务分解、文件所有权、里程碑与风险 |
| [`PROMPTS.md`](PROMPTS.md) | 指挥子 Agent 的提示词模板与反漂移手段 |
| [`T2.md`](T2.md) / [`T3.md`](T3.md) / [`T4.md`](T4.md) | 服务层、前端、API 三个切片的派工单与验收标准 |
| [`REVIEW.md`](REVIEW.md) | 评审门禁与检查清单 |
| [`AI_LOG.md`](AI_LOG.md) | 大模型协作记录：任务、偏差、人工修正与效果 |

## 重新生成

```bash
# 报告 PDF（依赖 markdown、wkhtmltopdf）
python docs/lab3/build_report.py docs/lab3/实验三报告.md --pdf

# UML PNG（依赖 Java 与 tools/plantuml.jar）
java -jar tools/plantuml.jar -tpng -o UML/export UML/UML类图.puml
```
