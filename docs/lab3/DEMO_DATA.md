# 演示数据规格（seed_demo.py）

> 目标：一键重置后，九张界面都有“看起来真实”的内容；所有时间相对 **运行时 now** 生成，任何日期运行都不会过期。
> 命令：`python seed_demo.py --reset`（幂等；`--reset` 删除并重建 `instance/app.db`）。

## 1. 账号

| 用户名 | 密码 | 角色 | 显示名 |
|--------|------|------|--------|
| admin | Admin12345 | ADMIN | 平台管理员 |
| org | Org123456 | ORGANIZER | 拾光文化 |
| org2 | Org123456 | ORGANIZER | 城市之声 |
| alice | Alice12345 | PARTICIPANT | 林小满 |
| bob | Bob12345 | PARTICIPANT | 陈默 |
| carol | Carol12345 | PARTICIPANT | 周雨 |
| staff01 | Staff12345 | INSPECTOR | 检票员小赵 |
| staff02 | Staff12345 | INSPECTOR | 检票员小钱 |

> 同一用户可多角色：`admin` 仅 ADMIN；`org` 同时有 ORGANIZER+PARTICIPANT（能报名自己活动之外的活动，但不能报自己的）。
> 另有 6 个仅用于填满数据的 `demo01…demo06`（密码随机、不可登录展示），显示名为“观众 01…06”。

## 2. 活动（14 个）

时间基准：`T0 = now` 取整到分钟；所有 `start_at` 用相对天数。

| # | 标题 | 类型 | 城市 | 状态 | 场次（相对 T0） | 票种（价格/配额） | 备注 |
|---|------|------|------|------|------------------|--------------------|------|
| 1 | 城市漫游音乐节 | 音乐 | 上海 | PUBLISHED | +7d 19:00 | 早鸟 180/200；现场 280/300；VIP 480/50 | 主推，封面暖橙 |
| 2 | 落日之前·海边放映 | 电影 | 厦门 | PUBLISHED | +3d 18:30 | 单人 45/120；双人 80/60 | 免费？否 |
| 3 | 夜航书店·作者对谈 | 讲座 | 北京 | PUBLISHED | +5d 19:30 | 免费 0/80 | 免费票 |
| 4 | 春日市集·手作工作坊 | 市集 | 杭州 | PUBLISHED | +2d 10:00 / +2d 14:00 | 普通 30/100；材料包 68/40 | 两场次 |
| 5 | 即兴喜剧开放麦 | 戏剧 | 上海 | PUBLISHED | +1d 20:00 | 早鸟 60/50；现场 80/50 | 明日 |
| 6 | 城市骑行·滨江线 | 运动 | 上海 | PUBLISHED | +10d 08:00 | 免费 0/60 | |
| 7 | 独立动画短片展 | 电影 | 成都 | PUBLISHED | +14d 14:00 / +14d 19:00 | 单场 50/80 | 两场次 |
| 8 | 午夜爵士小酒馆 | 音乐 | 广州 | PUBLISHED | +6d 21:00 | 吧台 120/4；卡座 360/2 | **售罄**（6 条有效报名占满） |
| 9 | 秋日读书会 | 讲座 | 南京 | PENDING_REVIEW | +9d 15:00 | 免费 0/50 | 待审核 |
| 10 | 城市摄影漫步 | 运动 | 苏州 | PENDING_REVIEW | +12d 09:00 | 免费 0/40 | 待审核 |
| 11 | 午夜电台·现场播客 | 讲座 | 北京 | DRAFT | +20d 21:00 | 预售 50/100 | 草稿 |
| 12 | 夏日动漫交响 | 音乐 | 上海 | REJECTED | +25d 19:00 | 预售 120/500 | 驳回理由“场地资质未上传” |
| 13 | 旧城徒步 | 运动 | 西安 | CANCELLED | +4d 09:00 | 免费 0/30 | 已取消，2 条报名 CANCELLED |
| 14 | 冬日民谣夜 | 音乐 | 北京 | FINISHED | -6d 20:00 | 预售 100/100 | 已结束，含 5 条 CHECKED_IN / 1 NO_SHOW |

活动描述 2–4 句，标签 2–4 个；封面用渐变色块（`cover` 存 `linear-gradient(...)` 或色号），不依赖外部图片。

## 3. 报名 / 票 / 核验

| 用户 | 活动 | 状态 | 票 | 说明 |
|------|------|------|----|------|
| alice | 1 城市漫游音乐节 | CONFIRMED | T-1001 | 早鸟票 |
| alice | 5 即兴喜剧 | PENDING | — | `expires_at = T0 + 12min`（页面有倒计时） |
| alice | 7 动画短片展 | CHECKED_IN | T-1002 | 首场，已核验 |
| alice | 13 旧城徒步 | CANCELLED | VOID | 活动取消 |
| bob | 1 城市漫游音乐节 | CONFIRMED | T-1003 | 现场票 |
| bob | 8 午夜爵士 | WAITING（候补） | — | 售罄场次候补第 1 位 |
| bob | 14 冬日民谣夜 | NO_SHOW | T-1004 | 已结束未核验 |
| carol | 2 海边放映 | CONFIRMED | T-1005 | 双人票 |
| carol | 8 午夜爵士 | WAITING | — | 候补第 2 位 |
| org | 3 夜航书店 | CONFIRMED | T-1006 | 组织者也可报名他人活动 |
| （匿名演示） | 14 冬日民谣夜 | CHECKED_IN ×5 | T-1007..1011 | 用于统计/核验率 |

- `reserved` 必须等于各票种有效报名数（PENDING/CONFIRMED/CHECKED_IN/NO_SHOW）；seed 结束调用 `reconcile` 校验。
- 活动 8：用 6 个“演示观众”账号（demo01…demo06，仅 PARTICIPANT，密码随机）各报名 1 张，正好占满 4+2，保证 `reserved == 有效报名数` 且 reconcile 为 0；bob/carol 的候补因此成立。
- 核验记录：活动 14 的 5 条 `checkins.result='OK'`，时间在场次检票窗内；活动 7 alice 1 条。

## 4. 检票授权

- staff01：活动 1、5、7、14 的所有场次。
- staff02：活动 1、8、14 的所有场次。
- 未授权示例：staff02 对活动 5 → E2E-19/检票异常用例。

## 5. 操作日志（≥40 条）

覆盖：LOGIN_SUCCESS、LOGIN_FAILURE、EVENT_CREATE、EVENT_SUBMIT、EVENT_APPROVE、EVENT_REJECT、REGISTRATION_CREATE、REGISTRATION_CONFIRM、REGISTRATION_CANCEL、WAITLIST_JOIN、WAITLIST_PROMOTE、CHECKIN_OK、CHECKIN_FAIL、EVENT_CANCEL、EXPORT_CSV。时间分布在最近 7 天；`result` 含少量 FAILURE（重复审核、检票失败），用于审计页演示。

## 6. 重置与校验

```bash
python seed_demo.py --reset
python scripts/reconcile.py     # 必须 0 差异
python - <<'PY'
# 打印统计摘要，便于截图核对
from app import create_app
from app.db import get_db
from app.services.stats_service import StatsService
...
PY
```
