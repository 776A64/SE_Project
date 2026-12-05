# 实验三文档索引

代码在仓库根目录；本目录保存设计契约、开发计划、AI 协作记录与验证证据，便于复现和答辩时追溯。

## 交付与验证

| 文件 | 内容 |
| --- | --- |
| [`241220064-吴嘉聪-实验三.pdf`](241220064-吴嘉聪-实验三.pdf) | 实验报告；属于本地产物，不纳入 Git |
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

## 过程记录

| 文件 | 内容 |
| --- | --- |
| [`PLAN.md`](PLAN.md) | 设计复核结论、开发阶段、完成标准与风险 |
| [`REVIEW.md`](REVIEW.md) | 代码评审清单、G1~G8 门禁与评审发现 |
| [`AI_LOG.md`](AI_LOG.md) | 大模型辅助开发记录：提示词策略、偏差修正与效果 |

## 重新生成

```bash
# 报告 PDF（依赖 wkhtmltopdf；生成物不入库）
python "C:/Users/THEWJ/.dsh/skills/coursework-writer/scripts/build.py"   docs/lab3/241220064-吴嘉聪-实验三.md -o docs/lab3/241220064-吴嘉聪-实验三.pdf --style lab

# UML PNG（依赖 Java 与 tools/plantuml.jar）
java -jar tools/plantuml.jar -tpng -o UML/export UML/UML类图.puml
```
