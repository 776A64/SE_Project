"""重建演示数据库:14 个活动、报名与票券、核验记录、检票授权与审计日志。

用法::

    python -m scripts.seed_demo --reset
    python -m scripts.seed_demo --reset --db instance/app.db

数据规格见 ``docs/lab3/DEMO_DATA.md``。所有时间以运行时刻的 UTC 分钟为基准
(下文记作 T0),场次按 ``Asia/Shanghai`` 本地时刻换算,因此任何日期运行都成立。

业务数据一律通过 ``app.services`` 写入;只有 service 层没有入口的内容
(票号改写、活动结束置位、把取消时间对齐到演示时间线)才用直接 SQL 补齐。
"""

from __future__ import annotations

# pylint: disable=wrong-import-position
import argparse
import logging
import secrets
import sqlite3
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import clock, create_app  # noqa: E402
from app.db import get_db  # noqa: E402
from app.models import CurrentUser  # noqa: E402
from app.repositories import checkin_assignments as assignment_repo  # noqa: E402
from app.repositories import logs as log_repo  # noqa: E402
from app.repositories import tickets as ticket_repo  # noqa: E402
from app.repositories import users as user_repo  # noqa: E402
from app.security import hash_password  # noqa: E402
from app.services.checkin_service import CheckinService  # noqa: E402
from app.services.event_service import EventService  # noqa: E402
from app.services.registration_service import RegistrationService  # noqa: E402
from app.services.waitlist_service import WaitlistService  # noqa: E402

LOGGER = logging.getLogger("scripts.seed_demo")

DEFAULT_DB = ROOT / "instance" / "app.db"
LOCAL_TZ = timezone(timedelta(hours=8))
# 待支付占位时长:让 alice 的 PENDING 报名在页面上显示 12 分钟倒计时。
HOLD_SECONDS = 720
# 票号口径:T-1001 起连续编号,与 DEMO_DATA 的表格一致。
TICKET_BASE = 1000
DEMO_COUNT = 6
REJECT_REASON = "场地资质未上传"
CANCEL_REASON = "场地临时检修,活动整体取消"
LOCAL_IPS = ("10.20.31.14", "10.20.31.88", "172.18.4.23", "192.168.7.101")
# demo01…demo06 的密码只在进程内随机生成一次,不对外展示、不可登录。
_DEMO_PASSWORD = f"demo-{secrets.token_hex(17)}"
_HASH_CACHE: dict[str, str] = {}

RECONCILE_SQL = """
SELECT tt.id,
       tt.name,
       tt.quota,
       tt.reserved,
       (
           SELECT COUNT(*) FROM registrations r
           WHERE r.ticket_type_id = tt.id
             AND r.status IN ('PENDING', 'CONFIRMED', 'CHECKED_IN', 'NO_SHOW')
       ) AS active_count
FROM ticket_types tt
ORDER BY tt.id
"""


class SeedRefusedError(RuntimeError):
    """数据库非空且未指定 ``--reset``,或种子数据自检失败时抛出。"""


# --------------------------------------------------------------------------- #
# 静态规格
# --------------------------------------------------------------------------- #
ACCOUNTS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("admin", "Admin12345", "平台管理员", ("ADMIN",)),
    ("org", "Org123456", "拾光文化", ("ORGANIZER", "PARTICIPANT")),
    ("org2", "Org123456", "城市之声", ("ORGANIZER",)),
    ("alice", "Alice12345", "林小满", ("PARTICIPANT",)),
    ("bob", "Bob12345", "陈默", ("PARTICIPANT",)),
    ("carol", "Carol12345", "周雨", ("PARTICIPANT",)),
    ("staff01", "Staff12345", "检票员小赵", ("INSPECTOR",)),
    ("staff02", "Staff12345", "检票员小钱", ("INSPECTOR",)),
)

# 检票员 → 授权的活动编号(该活动所有场次)。
ASSIGNMENTS: dict[str, tuple[int, ...]] = {
    "staff01": (1, 5, 7, 14),
    "staff02": (1, 8, 14),
}

# 票号顺序:决定 T-1001… 的落点,前 17 张必须与 DEMO_DATA §3 的表格一致。
TICKET_ORDER: tuple[str, ...] = (
    "alice1",
    "alice7",
    "bob1",
    "bob14",
    "carol2",
    "org3",
    "ev14_1",
    "ev14_2",
    "ev14_3",
    "ev14_4",
    "ev14_5",
    "ev8bar1",
    "ev8bar2",
    "ev8bar3",
    "ev8bar4",
    "ev8ks2",
    "ev8ks1b",
    "ev8ks1",
    "alice13",
    "demo02_13",
)


@dataclass(frozen=True, slots=True)
class TicketSpec:
    """一个票种:名称、单价(分)与配额。"""

    name: str
    price_cents: int
    quota: int


@dataclass(frozen=True, slots=True)
class SessionSpec:
    """一个场次:相对 T0 的本地天数/时刻、时长、名称与票种。"""

    days: int
    hour: int
    minute: int
    duration: int
    label: str
    tickets: tuple[TicketSpec, ...]


@dataclass(frozen=True, slots=True)
class EventSpec:
    """一个活动的静态描述,时间字段由 T0 在运行时算出。"""

    key: int
    title: str
    kind: str
    city: str
    venue: str
    status: str
    owner: str
    cover_color: str
    promo: int
    tags: tuple[str, ...]
    body: str
    sessions: tuple[SessionSpec, ...]

    @property
    def description(self) -> str:
        """描述末尾追加标签:业务表里没有独立的 tags 列。"""
        return f"{self.body} 标签:{'·'.join(self.tags)}。"


def tk(name: str, price_cents: int, quota: int) -> TicketSpec:
    """票种的简写构造器。"""
    return TicketSpec(name, price_cents, quota)


def sn(  # pylint: disable=too-many-arguments
    days: int,
    hour: int,
    minute: int,
    label: str,
    *tickets: TicketSpec,
    duration: int = 120,
) -> SessionSpec:
    """场次的简写构造器,默认时长 120 分钟。"""
    return SessionSpec(days, hour, minute, duration, label, tickets)


EVENTS: tuple[EventSpec, ...] = (
    EventSpec(1, "城市漫游音乐节", "音乐", "上海", "梅赛德斯-奔驰文化中心", "PUBLISHED", "org",
              "#ff8a3d", 1, ("音乐", "户外", "周末"),
              "江边双舞台,十二组乐队连唱两晚。场内设黑胶市集与咖啡区,建议自带野餐垫提前入场。",
              (sn(7, 19, 0, "主舞台", tk("早鸟", 18000, 200), tk("现场", 28000, 300),
                 tk("VIP", 48000, 50), duration=210),)),
    EventSpec(2, "落日之前·海边放映", "电影", "厦门", "环岛路·沙滩放映场", "PUBLISHED", "org",
              "#f2653f", 1, ("电影", "海边", "夜场"),
              "在环岛路的沙滩上支起三百寸幕布,日落之后开始放映。座椅有限,请自备薄毯与外套。",
              (sn(3, 18, 30, "海边放映", tk("单人", 4500, 120), tk("双人", 8000, 60),
                 duration=150),)),
    EventSpec(3, "夜航书店·作者对谈", "讲座", "北京", "夜航书店·二层活动区", "PUBLISHED",
              "org2", "#3a5ba0", 0, ("讲座", "阅读", "免费"),
              "两位长期书写城市与夜行的作者聊聊新书与写作现场。对谈后有自由问答,座位先到先得。",
              (sn(5, 19, 30, "对谈现场", tk("免费", 0, 80)),)),
    EventSpec(4, "春日市集·手作工作坊", "市集", "杭州", "运河文化广场", "PUBLISHED", "org2",
              "#5aa469", 0, ("市集", "手作", "亲子"),
              "四十个独立手作品牌聚集运河边,工作坊上下两场内容相同。材料包含全部耗材,成品可带走。",
              (sn(2, 10, 0, "上午场", tk("普通", 3000, 100), tk("材料包", 6800, 40),
                 duration=240),
               sn(2, 14, 0, "下午场", tk("普通", 3000, 100), tk("材料包", 6800, 40),
                 duration=240))),
    EventSpec(5, "即兴喜剧开放麦", "戏剧", "上海", "静安戏剧谷·黑匣子", "PUBLISHED", "org",
              "#8e5bd2", 0, ("戏剧", "即兴", "夜场"),
              "没有剧本的开放麦,演员按观众给的关键词现场创作。演出分上下半场,前三排最容易被点名。",
              (sn(1, 20, 0, "开放麦", tk("早鸟", 6000, 50), tk("现场", 8000, 50)),)),
    EventSpec(6, "城市骑行·滨江线", "运动", "上海", "滨江绿道·一号驿站", "PUBLISHED", "org",
              "#2b8a3e", 0, ("运动", "骑行", "户外"),
              "沿滨江绿道骑行二十八公里,途经三处观景平台。请自备头盔饮水,全程有领骑与收队。",
              (sn(10, 8, 0, "滨江线", tk("免费", 0, 60), duration=240),)),
    EventSpec(7, "独立动画短片展", "电影", "成都", "东郊记忆·星影厅", "PUBLISHED", "org",
              "#2f7d6e", 0, ("电影", "动画", "展映"),
              "精选十四部国内外独立动画,两场片单不同。映后有导演连线,影厅内禁止饮食。",
              (sn(14, 14, 0, "首场", tk("单场", 5000, 80)),
               sn(14, 19, 0, "次场", tk("单场", 5000, 80)))),
    EventSpec(8, "午夜爵士小酒馆", "音乐", "广州", "沙面·旧礼堂", "PUBLISHED", "org",
              "#c1443f", 1, ("音乐", "爵士", "夜场"),
              "整场不设大屏,只留现场灯光与三重奏。吧台票含一杯饮品,卡座可坐四人并含果盘。",
              (sn(6, 21, 0, "小酒馆", tk("吧台", 12000, 4), tk("卡座", 36000, 2),
                 duration=150),)),
    EventSpec(9, "秋日读书会", "讲座", "南京", "先锋书店·五台山店", "PENDING_REVIEW", "org2",
              "#7a6a4f", 0, ("讲座", "阅读", "免费"),
              "本期共读一本关于城市变迁的非虚构作品,两位领读人带读。现场提供纸质书借阅。",
              (sn(9, 15, 0, "读书会", tk("免费", 0, 50)),)),
    EventSpec(10, "城市摄影漫步", "运动", "苏州", "平江路·北口集合", "PENDING_REVIEW", "org2",
              "#d97b29", 0, ("运动", "摄影", "城市"),
              "从老城巷口走到旧厂房改造的园区,带队老师讲解构图与光线。全程步行约五公里。",
              (sn(12, 9, 0, "漫步", tk("免费", 0, 40), duration=180),)),
    EventSpec(11, "午夜电台·现场播客", "讲座", "北京", "鼓楼西·小剧场", "DRAFT", "org2",
              "#434c5e", 0, ("讲座", "播客", "夜场"),
              "一档深夜电台的线下录制,主播与两位嘉宾聊城市里的失眠故事。录制期间观众席需保持安静。",
              (sn(20, 21, 0, "录制现场", tk("预售", 5000, 100)),)),
    EventSpec(12, "夏日动漫交响", "音乐", "上海", "上海交响乐团音乐厅", "REJECTED", "org",
              "#b03a2e", 0, ("音乐", "动漫", "剧场"),
              "乐团演奏十余首经典动画配乐,配合大屏影像。分上下半场,场内禁止摄影。",
              (sn(25, 19, 0, "交响夜", tk("预售", 12000, 500), duration=150),)),
    EventSpec(13, "旧城徒步", "运动", "西安", "城墙根·永宁门", "CANCELLED", "org",
              "#1f7a8c", 0, ("运动", "徒步", "城市"),
              "从城墙根穿过三条老街与一座旧工厂,全程约六公里。领队讲解沿途建筑,途中安排茶歇。",
              (sn(4, 9, 0, "徒步", tk("免费", 0, 30), duration=180),)),
    EventSpec(14, "冬日民谣夜", "音乐", "北京", "保利剧院", "FINISHED", "org",
              "#6b5bd2", 0, ("音乐", "民谣", "剧场"),
              "四位民谣歌手在环形舞台轮流演出,曲目以原创为主。散场后前厅有签售,请按指引排队。",
              (sn(-6, 20, 0, "民谣夜", tk("预售", 10000, 100)),)),
)


@dataclass(frozen=True, slots=True)
class LogRecord:
    """一条待写入的演示日志。"""

    hours_ago: float
    actor: str
    action: str
    object_type: str
    object_key: str
    detail: str
    before: str | None = None
    after: str | None = None
    result: str = "SUCCESS"


LOG_RECORDS: tuple[LogRecord, ...] = (
    LogRecord(0.4, "alice", "LOGIN_SUCCESS", "USER", "user:alice", "密码登录成功"),
    LogRecord(0.5, "alice", "LOGIN_FAILURE", "USER", "user:alice", "密码错误(第 2 次)",
              result="FAILURE"),
    LogRecord(1.1, "admin", "LOGIN_SUCCESS", "USER", "user:admin", "管理员登录成功"),
    LogRecord(2.2, "staff01", "LOGIN_SUCCESS", "USER", "user:staff01", "检票员登录成功"),
    LogRecord(3.4, "org", "LOGIN_SUCCESS", "USER", "user:org", "组织者登录成功"),
    LogRecord(5.0, "carol", "LOGIN_SUCCESS", "USER", "user:carol", "密码登录成功"),
    LogRecord(156.0, "org", "EVENT_CREATE", "EVENT", "event:1", "创建活动", None, "DRAFT"),
    LogRecord(155.5, "org", "EVENT_SUBMIT", "EVENT", "event:1", "提交审核",
              "DRAFT", "PENDING_REVIEW"),
    LogRecord(155.0, "admin", "EVENT_APPROVE", "EVENT", "event:1", "审核通过",
              "PENDING_REVIEW", "PUBLISHED"),
    LogRecord(154.6, "admin", "EVENT_APPROVE", "EVENT", "event:1", "重复审核同一活动",
              "PUBLISHED", "PUBLISHED", "FAILURE"),
    LogRecord(120.0, "org2", "EVENT_CREATE", "EVENT", "event:9", "创建活动", None, "DRAFT"),
    LogRecord(119.4, "org2", "EVENT_SUBMIT", "EVENT", "event:9", "提交审核",
              "DRAFT", "PENDING_REVIEW"),
    LogRecord(74.0, "org", "EVENT_CREATE", "EVENT", "event:12", "创建活动", None, "DRAFT"),
    LogRecord(73.6, "org", "EVENT_SUBMIT", "EVENT", "event:12", "提交审核",
              "DRAFT", "PENDING_REVIEW"),
    LogRecord(72.0, "admin", "EVENT_REJECT", "EVENT", "event:12", REJECT_REASON,
              "PENDING_REVIEW", "REJECTED"),
    LogRecord(96.0, "alice", "REGISTRATION_CREATE", "REGISTRATION", "reg:alice1", "下单早鸟票",
              None, "PENDING"),
    LogRecord(95.9, "alice", "REGISTRATION_CONFIRM", "REGISTRATION", "reg:alice1",
              "确认支付 T-1001", "PENDING", "CONFIRMED"),
    LogRecord(72.4, "bob", "REGISTRATION_CREATE", "REGISTRATION", "reg:bob1", "下单现场票",
              None, "PENDING"),
    LogRecord(72.2, "bob", "REGISTRATION_CONFIRM", "REGISTRATION", "reg:bob1",
              "确认支付 T-1003", "PENDING", "CONFIRMED"),
    LogRecord(48.3, "carol", "REGISTRATION_CREATE", "REGISTRATION", "reg:carol2", "下单双人票",
              None, "PENDING"),
    LogRecord(48.1, "carol", "REGISTRATION_CONFIRM", "REGISTRATION", "reg:carol2",
              "确认支付 T-1005", "PENDING", "CONFIRMED"),
    LogRecord(36.0, "org", "REGISTRATION_CREATE", "REGISTRATION", "reg:org3", "报名友商活动",
              None, "PENDING"),
    LogRecord(35.9, "org", "REGISTRATION_CONFIRM", "REGISTRATION", "reg:org3",
              "确认支付 T-1006", "PENDING", "CONFIRMED"),
    LogRecord(67.2, "alice", "WAITLIST_JOIN", "WAITLIST", "wait:alice", "卡座 2/2 已满,进入候补"),
    LogRecord(62.4, "alice", "WAITLIST_PROMOTE", "WAITLIST", "wait:alice", "前序报名取消,自动递补",
              "WAITING", "PROMOTED"),
    LogRecord(60.0, "alice", "REGISTRATION_CANCEL", "REGISTRATION", "reg:alice8",
              "行程冲突,放弃递补名额", "PENDING", "CANCELLED"),
    LogRecord(48.0, "bob", "WAITLIST_JOIN", "WAITLIST", "wait:bob", "卡座已满,进入候补第 1 位"),
    LogRecord(36.0, "carol", "WAITLIST_JOIN", "WAITLIST", "wait:carol", "卡座已满,候补第 2 位"),
    LogRecord(140.0, "staff01", "CHECKIN_OK", "TICKET", "ticket:T-1007", "扫码核验通过 A-12",
              "VALID", "USED"),
    LogRecord(139.6, "staff01", "CHECKIN_OK", "TICKET", "ticket:T-1008", "扫码核验通过 A-13",
              "VALID", "USED"),
    LogRecord(139.2, "staff01", "CHECKIN_OK", "TICKET", "ticket:T-1009", "扫码核验通过 A-14",
              "VALID", "USED"),
    LogRecord(138.8, "staff01", "CHECKIN_OK", "TICKET", "ticket:T-1010", "扫码核验通过 B-01",
              "VALID", "USED"),
    LogRecord(138.4, "staff01", "CHECKIN_OK", "TICKET", "ticket:T-1011", "扫码核验通过 B-02",
              "VALID", "USED"),
    LogRecord(26.5, "staff02", "CHECKIN_FAIL", "TICKET", "ticket:T-1002", "核验被拒:未授权该场次",
              result="FAILURE"),
    LogRecord(21.6, "admin", "EXPORT_CSV", "EVENT", "event:1", "导出报名明细 12 行"),
    LogRecord(19.2, "org", "EXPORT_CSV", "EVENT", "event:2", "非本人活动,导出被拒",
              result="FAILURE"),
    LogRecord(47.9, "org", "EVENT_CANCEL", "EVENT", "event:13", CANCEL_REASON,
              "PUBLISHED", "CANCELLED"),
    LogRecord(47.8, "alice", "REGISTRATION_CANCEL", "REGISTRATION", "reg:alice13",
              "活动取消,系统自动退款", "CONFIRMED", "CANCELLED"),
)


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #
def _hash(password: str) -> str:
    """带进程内缓存的 pbkdf2 摘要,避免重复迭代拖慢测试。"""
    cached = _HASH_CACHE.get(password)
    if cached is None:
        cached = hash_password(password)
        _HASH_CACHE[password] = cached
    return cached


def _minute_now() -> datetime:
    """运行时刻 T0:UTC,秒与微秒清零。"""
    return clock.utc_now().replace(second=0, microsecond=0)


def _session_payload(t0: datetime, spec: SessionSpec) -> dict[str, Any]:
    """把一个 SessionSpec 展开成 EventService 需要的 ISO 时间字典。"""
    day: date = t0.astimezone(LOCAL_TZ).date() + timedelta(days=spec.days)
    start = datetime.combine(day, time(spec.hour, spec.minute), tzinfo=LOCAL_TZ)
    end = start + timedelta(minutes=spec.duration)
    return {
        "name": spec.label,
        "start_time": clock.to_iso(start),
        "end_time": clock.to_iso(end),
        "checkin_start": clock.to_iso(start - timedelta(minutes=60)),
        "checkin_end": clock.to_iso(end + timedelta(minutes=30)),
        "signup_deadline": clock.to_iso(start - timedelta(hours=6)),
        "ticket_types": [
            {"name": item.name, "price_cents": item.price_cents, "quota": item.quota}
            for item in spec.tickets
        ],
    }


def _event_payload(spec: EventSpec, t0: datetime) -> dict[str, Any]:
    """组装 EventService.create 的 payload。"""
    return {
        "title": spec.title,
        "type": spec.kind,
        "city": spec.city,
        "venue": spec.venue,
        "description": spec.description,
        "cover_color": spec.cover_color,
        "promo_paid": spec.promo,
        "sessions": [_session_payload(t0, item) for item in spec.sessions],
    }


def _promoted_registration(conn: sqlite3.Connection, entry_id: int) -> int:
    """读回候补条目递补后生成的报名 id。"""
    row = conn.execute(
        "SELECT promoted_registration_id FROM waitlist WHERE id = ?", (entry_id,)
    ).fetchone()
    if row is None or row["promoted_registration_id"] is None:
        raise SeedRefusedError(f"候补 {entry_id} 未产生递补报名")
    return int(row["promoted_registration_id"])


# --------------------------------------------------------------------------- #
# 账号与活动
# --------------------------------------------------------------------------- #
def _create_accounts(conn: sqlite3.Connection) -> dict[str, CurrentUser]:
    """写入 8 个固定账号与 6 个演示观众,返回 username → CurrentUser。"""
    actors: dict[str, CurrentUser] = {}
    created_at = clock.to_iso(_minute_now() - timedelta(days=30))
    for username, password, display, roles in ACCOUNTS:
        row = user_repo.create(
            conn, username, _hash(password), display, created_at=created_at
        )
        for code in roles:
            user_repo.add_role(conn, int(row["id"]), code)
        actors[username] = CurrentUser(
            id=int(row["id"]), display_name=display, roles=list(roles)
        )
    for index in range(1, DEMO_COUNT + 1):
        username = f"demo{index:02d}"
        display = f"观众 {index:02d}"
        row = user_repo.create(
            conn, username, _hash(_DEMO_PASSWORD), display, created_at=created_at
        )
        user_repo.add_role(conn, int(row["id"]), "PARTICIPANT")
        actors[username] = CurrentUser(
            id=int(row["id"]), display_name=display, roles=["PARTICIPANT"]
        )
    LOGGER.info("账号写入完成:%d 个", len(actors))
    return actors


def _advance(service: EventService, spec: EventSpec, event_id: int,
             owner: CurrentUser, admin: CurrentUser) -> None:
    """把新建活动推进到目标状态(submit / approve / reject)。"""
    if spec.status == "DRAFT":
        return
    service.submit(owner, event_id)
    if spec.status == "PENDING_REVIEW":
        return
    if spec.status == "REJECTED":
        service.reject(admin, event_id, REJECT_REASON)
        return
    service.approve(admin, event_id)


def _load_event(conn: sqlite3.Connection, event_id: int) -> dict[str, Any]:
    """读取活动的场次与票种,供后续报名/核验定位 id。"""
    rows = conn.execute(
        "SELECT id, name, start_time, end_time, checkin_start, checkin_end "
        "FROM sessions WHERE event_id = ? ORDER BY start_time, id",
        (event_id,),
    ).fetchall()
    sessions: list[dict[str, Any]] = []
    for row in rows:
        types = conn.execute(
            "SELECT id, name, quota FROM ticket_types WHERE session_id = ? ORDER BY id",
            (int(row["id"]),),
        ).fetchall()
        sessions.append(
            {
                "id": int(row["id"]),
                "name": str(row["name"]),
                "checkin_start": str(row["checkin_start"]),
                "checkin_end": str(row["checkin_end"]),
                "ticket_types": [
                    {"id": int(item["id"]), "name": str(item["name"]),
                     "quota": int(item["quota"])}
                    for item in types
                ],
            }
        )
    return {"id": event_id, "sessions": sessions}


def _create_events(conn: sqlite3.Connection, t0: datetime,
                   actors: Mapping[str, CurrentUser]) -> dict[int, dict[str, Any]]:
    """创建 14 个活动并推进状态,返回 编号 → 场次/票种索引。"""
    service = EventService()
    index: dict[int, dict[str, Any]] = {}
    for spec in EVENTS:
        owner = actors[spec.owner]
        detail = service.create(owner, _event_payload(spec, t0))
        event_id = int(detail.summary.id)
        _advance(service, spec, event_id, owner, actors["admin"])
        index[spec.key] = _load_event(conn, event_id)
    LOGGER.info("活动写入完成:%d 个", len(index))
    return index


# --------------------------------------------------------------------------- #
# 报名与票券
# --------------------------------------------------------------------------- #
def _ticket_type(session: Mapping[str, Any], name: str) -> dict[str, Any]:
    """按名称取票种。"""
    for item in session["ticket_types"]:
        if item["name"] == name:
            return item
    raise SeedRefusedError(f"场次 {session['name']} 缺少票种 {name}")


def _register(service: RegistrationService, actors: Mapping[str, CurrentUser],
              index: Mapping[int, dict[str, Any]], username: str, event_key: int,
              position: int, ticket_name: str, days_ago: float, t0: datetime,
              *, confirm: bool = True, tag: str = "") -> int:
    """报名(可含确认),返回报名 id。"""
    session = index[event_key]["sessions"][position]
    ticket_type = _ticket_type(session, ticket_name)
    moment = t0 - timedelta(days=days_ago)
    actor = actors[username]
    label = f"seed-{username}-{event_key}-{position}-{ticket_name}{tag}"
    row, _ = service.create(actor, int(session["id"]), int(ticket_type["id"]),
                            label, now=moment)
    registration_id = int(row["id"])
    if confirm:
        service.confirm(actor, registration_id, now=moment + timedelta(minutes=5))
    return registration_id


def _backdate_cancelled(conn: sqlite3.Connection, event_id: int, t0: datetime) -> None:
    """把级联取消的时间与票状态对齐到演示时间线(service 不开放时间注入)。"""
    moment = clock.to_iso(t0 - timedelta(hours=47, minutes=55))
    conn.execute(
        "UPDATE registrations SET cancelled_at = ? "
        "WHERE event_id = ? AND status = 'CANCELLED'",
        (moment, event_id),
    )
    conn.execute(
        "UPDATE tickets SET status = 'VOID' WHERE registration_id IN "
        "(SELECT id FROM registrations WHERE event_id = ?)",
        (event_id,),
    )


def _seed_plan(conn: sqlite3.Connection, service: RegistrationService,
               actors: Mapping[str, CurrentUser], index: Mapping[int, dict[str, Any]],
               t0: datetime) -> dict[str, int]:
    """DEMO_DATA §3 列出的固定报名(活动 1/2/3/5/7/13)。"""
    regs: dict[str, int] = {}
    plan = (
        ("alice1", "alice", 1, 0, "早鸟", 4.0),
        ("alice7", "alice", 7, 0, "单场", 8.0),
        ("bob1", "bob", 1, 0, "现场", 3.0),
        ("carol2", "carol", 2, 0, "双人", 2.0),
        ("org3", "org", 3, 0, "免费", 1.5),
        ("alice13", "alice", 13, 0, "免费", 1.5),
        ("demo02_13", "demo02", 13, 0, "免费", 1.4),
    )
    for label, username, key, position, ticket_name, days_ago in plan:
        regs[label] = _register(service, actors, index, username, key, position,
                                ticket_name, days_ago, t0)
    # alice 的 PENDING:不确认,占位时长 = HOLD_SECONDS,页面显示 12 分钟倒计时。
    session = index[5]["sessions"][0]
    row, _ = service.create(actors["alice"], int(session["id"]),
                            int(_ticket_type(session, "早鸟")["id"]),
                            "seed-alice-5-0-早鸟", now=t0)
    regs["alice5"] = int(row["id"])
    # 活动 13 整体取消:两条已确认报名被级联取消,票置 VOID。
    EventService().cancel(actors["org"], int(index[13]["id"]), CANCEL_REASON)
    _backdate_cancelled(conn, int(index[13]["id"]), t0)
    return regs


def _seed_sold_out(conn: sqlite3.Connection, service: RegistrationService,
                   actors: Mapping[str, CurrentUser], index: Mapping[int, dict[str, Any]],
                   t0: datetime, regs: dict[str, int]) -> None:
    """活动 8:6 个演示账号占满 4+2,并由一次真实递补生成候补记录。"""
    session = index[8]["sessions"][0]
    for position in range(1, 5):
        regs[f"ev8bar{position}"] = _register(
            service, actors, index, f"demo0{position}", 8, 0, "吧台",
            5.0 - position * 0.3, t0,
        )
    regs["ev8ks1"] = _register(service, actors, index, "demo05", 8, 0, "卡座", 3.2, t0)
    regs["ev8ks2"] = _register(service, actors, index, "demo06", 8, 0, "卡座", 3.0, t0)
    booth = _ticket_type(session, "卡座")
    waitlist = WaitlistService()
    entry = waitlist.join(actors["alice"], int(session["id"]), int(booth["id"]),
                          now=t0 - timedelta(days=2.8))
    service.cancel(actors["demo05"], regs["ev8ks1"], "临时出差",
                   now=t0 - timedelta(days=2.6))
    regs["alice8"] = _promoted_registration(conn, int(entry["id"]))
    service.cancel(actors["alice"], regs["alice8"], "行程冲突,放弃递补名额",
                   now=t0 - timedelta(days=2.5))
    regs["ev8ks1b"] = _register(
        service, actors, index, "demo05", 8, 0, "卡座", 2.4, t0, tag="-reissue"
    )
    waitlist.join(actors["bob"], int(session["id"]), int(booth["id"]),
                  now=t0 - timedelta(days=2.0))
    waitlist.join(actors["carol"], int(session["id"]), int(booth["id"]),
                  now=t0 - timedelta(days=1.5))


def _seed_finished(service: RegistrationService, actors: Mapping[str, CurrentUser],
                   index: Mapping[int, dict[str, Any]], t0: datetime,
                   regs: dict[str, int]) -> None:
    """活动 14:6 条确认报名,其中 5 条稍后核验、1 条最终爽约。"""
    regs["bob14"] = _register(service, actors, index, "bob", 14, 0, "预售", 9.0, t0)
    for position in range(1, 6):
        regs[f"ev14_{position}"] = _register(
            service, actors, index, f"demo0{position}", 14, 0, "预售",
            9.0 - position * 0.1, t0,
        )


def _renumber_tickets(conn: sqlite3.Connection, regs: Mapping[str, int]) -> None:
    """把 service 生成的 EVT-… 票号按顺序改写为 T-1001 起连续编号。"""
    issued = {
        int(row["registration_id"])
        for row in conn.execute("SELECT registration_id FROM tickets")
    }
    sequence = [regs[label] for label in TICKET_ORDER if regs.get(label) in issued]
    sequence.extend(sorted(issued - set(sequence)))
    for offset, registration_id in enumerate(sequence, start=1):
        conn.execute(
            "UPDATE tickets SET ticket_no = ? WHERE registration_id = ?",
            (f"T-{TICKET_BASE + offset}", registration_id),
        )
    LOGGER.info("票号改写完成:%d 张", len(sequence))


def _ticket_no(conn: sqlite3.Connection, registration_id: int) -> str:
    """取报名对应的票号。"""
    row = ticket_repo.get_by_registration(conn, registration_id)
    if row is None:
        raise SeedRefusedError(f"报名 {registration_id} 没有票券")
    return str(row["ticket_no"])


def _checkin(service: CheckinService, actor: CurrentUser, ticket_no: str,
             session: Mapping[str, Any], offset: int) -> None:
    """在检票窗内的第 offset 分钟核验一张票。"""
    moment = clock.parse_iso(str(session["checkin_start"])) + timedelta(minutes=offset)
    result = service.verify(actor, ticket_no, int(session["id"]), now=moment)
    if result.get("result") != "OK":
        raise SeedRefusedError(f"核验失败:{ticket_no} → {result.get('result')}")


def _seed_checkins(conn: sqlite3.Connection, actors: Mapping[str, CurrentUser],
                   index: Mapping[int, dict[str, Any]], regs: Mapping[str, int]) -> None:
    """活动 7 与活动 14 的核验记录,时间落在各场次的检票窗内。"""
    service = CheckinService()
    staff = actors["staff01"]
    _checkin(service, staff, _ticket_no(conn, regs["alice7"]),
             index[7]["sessions"][0], 45)
    session = index[14]["sessions"][0]
    for offset, position in enumerate(range(1, 6), start=18):
        _checkin(service, staff, _ticket_no(conn, regs[f"ev14_{position}"]),
                 session, offset)


def _close_event14(conn: sqlite3.Connection,
                   index: Mapping[int, dict[str, Any]]) -> None:
    """活动 14 已结束:标记爽约并置 FINISHED(service 没有结束入口)。"""
    event = index[14]
    session = event["sessions"][0]
    close_at = clock.parse_iso(str(session["checkin_end"])) + timedelta(minutes=2)
    marked = CheckinService().mark_no_show(now=close_at)
    conn.execute(
        "UPDATE events SET status = 'FINISHED', updated_at = ? WHERE id = ?",
        (clock.iso_now(), event["id"]),
    )
    LOGGER.info("活动 14 收尾:爽约 %d 条,状态 FINISHED", marked)


def _seed_registrations(conn: sqlite3.Connection, actors: Mapping[str, CurrentUser],
                        index: Mapping[int, dict[str, Any]]) -> dict[str, int]:
    """写入全部报名、票券、候补与核验记录,返回 标签 → 报名 id。"""
    t0 = _minute_now()
    service = RegistrationService(hold_seconds=HOLD_SECONDS)
    regs = _seed_plan(conn, service, actors, index, t0)
    _seed_sold_out(conn, service, actors, index, t0, regs)
    _seed_finished(service, actors, index, t0, regs)
    _renumber_tickets(conn, regs)
    _seed_checkins(conn, actors, index, regs)
    _close_event14(conn, index)
    LOGGER.info("报名写入完成:%d 条", len(regs))
    return regs


# --------------------------------------------------------------------------- #
# 检票授权与日志
# --------------------------------------------------------------------------- #
def _seed_assignments(conn: sqlite3.Connection, actors: Mapping[str, CurrentUser],
                      index: Mapping[int, dict[str, Any]]) -> int:
    """按 DEMO_DATA §4 给两个检票员分配场次。"""
    count = 0
    for username, keys in ASSIGNMENTS.items():
        for key in keys:
            for session in index[key]["sessions"]:
                if assignment_repo.assign(conn, actors[username].id, int(session["id"])):
                    count += 1
    LOGGER.info("检票授权写入完成:%d 条", count)
    return count


def _log_objects(conn: sqlite3.Connection, actors: Mapping[str, CurrentUser],
                 index: Mapping[int, dict[str, Any]],
                 regs: Mapping[str, int]) -> dict[str, int]:
    """把日志里的对象键解析成真实主键。"""
    objects = {f"event:{key}": int(item["id"]) for key, item in index.items()}
    objects.update({f"user:{name}": actor.id for name, actor in actors.items()})
    objects.update(
        {f"reg:{label}": reg_id for label, reg_id in regs.items() if reg_id}
    )
    for row in conn.execute("SELECT id, ticket_no FROM tickets"):
        objects[f"ticket:{row['ticket_no']}"] = int(row["id"])
    names = {actor.id: name for name, actor in actors.items()}
    for row in conn.execute("SELECT id, user_id FROM waitlist"):
        owner = names.get(int(row["user_id"]))
        if owner is not None:
            objects[f"wait:{owner}"] = int(row["id"])
    return objects


def _seed_logs(conn: sqlite3.Connection, actors: Mapping[str, CurrentUser],
               index: Mapping[int, dict[str, Any]], regs: Mapping[str, int]) -> int:
    """写入覆盖 15 种动作的演示日志,时间散布在最近 7 天内。"""
    objects = _log_objects(conn, actors, index, regs)
    t0 = _minute_now()
    for record in LOG_RECORDS:
        actor = actors.get(record.actor)
        log_repo.insert(
            conn,
            {
                "actor_id": actor.id if actor else None,
                "actor_role": actor.roles[0] if actor else "SYSTEM",
                "action": record.action,
                "object_type": record.object_type,
                "object_id": objects.get(record.object_key),
                "before_status": record.before,
                "after_status": record.after,
                "result": record.result,
                "detail": record.detail,
                "ip": LOCAL_IPS[sum(map(ord, record.actor)) % len(LOCAL_IPS)],
                "created_at": clock.to_iso(t0 - timedelta(hours=record.hours_ago)),
            },
        )
    conn.execute(
        "UPDATE operation_logs SET actor_id = ?, actor_role = 'ADMIN', "
        "detail = '定时任务 · ' || detail WHERE actor_id IS NULL",
        (actors["admin"].id,),
    )
    total = int(
        conn.execute("SELECT COUNT(*) AS total FROM operation_logs").fetchone()["total"]
    )
    LOGGER.info("操作日志写入完成:共 %d 条", total)
    return total


# --------------------------------------------------------------------------- #
# 自检与摘要
# --------------------------------------------------------------------------- #
def _reconcile(conn: sqlite3.Connection) -> list[tuple[int, str, int, int]]:
    """逐票种比对 reserved 与有效报名数,返回不一致项。"""
    mismatches: list[tuple[int, str, int, int]] = []
    for row in conn.execute(RECONCILE_SQL):
        reserved = int(row["reserved"])
        active = int(row["active_count"])
        if reserved != active:
            mismatches.append((int(row["id"]), str(row["name"]), reserved, active))
    return mismatches


def _collect(conn: sqlite3.Connection) -> dict[str, Any]:
    """统计各表行数与状态分布。"""
    tables = (
        "users", "events", "sessions", "ticket_types", "registrations",
        "tickets", "waitlist", "checkins", "checkin_assignments", "operation_logs",
    )
    counts = {
        table: int(conn.execute(f"SELECT COUNT(*) AS total FROM {table}").fetchone()["total"])
        for table in tables
    }
    event_status = {
        str(row["status"]): int(row["total"])
        for row in conn.execute("SELECT status, COUNT(*) AS total FROM events GROUP BY status")
    }
    reg_status = {
        str(row["status"]): int(row["total"])
        for row in conn.execute(
            "SELECT status, COUNT(*) AS total FROM registrations GROUP BY status"
        )
    }
    return {"counts": counts, "event_status": event_status, "reg_status": reg_status}


def _checkin_rate(conn: sqlite3.Connection, event_id: int) -> tuple[int, int]:
    """活动 14 的核销率:已核验 / 有效报名。"""
    row = conn.execute(
        "SELECT SUM(CASE WHEN status = 'CHECKED_IN' THEN 1 ELSE 0 END) AS checked, "
        "SUM(CASE WHEN status IN ('CONFIRMED', 'CHECKED_IN', 'NO_SHOW') "
        "THEN 1 ELSE 0 END) AS total FROM registrations WHERE event_id = ?",
        (event_id,),
    ).fetchone()
    return int(row["checked"] or 0), int(row["total"] or 0)


def _prepare_database(path: Path) -> None:
    """删除数据库及其 WAL/SHM 旁文件。"""
    for candidate in (path, Path(f"{path}-wal"), Path(f"{path}-shm")):
        try:
            candidate.unlink()
        except FileNotFoundError:
            continue
        LOGGER.info("已删除旧数据库文件 %s", candidate)


def _is_empty(path: Path) -> bool:
    """数据库不存在,或三张核心表都没有数据时视为空库。"""
    if not path.exists():
        return True
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error:
        return True
    try:
        row = conn.execute(
            "SELECT (SELECT COUNT(*) FROM users) + (SELECT COUNT(*) FROM events) "
            "+ (SELECT COUNT(*) FROM registrations)"
        ).fetchone()
    except sqlite3.Error:
        return True
    else:
        return int(row[0]) == 0
    finally:
        conn.close()


def seed(reset: bool, db_path: Path) -> dict[str, Any]:
    """重置(可选)并灌入整套演示数据,返回统计与主键索引。

    ``reset=False`` 且库非空时抛 :class:`SeedRefusedError`,由调用方决定退出码。
    """
    path = Path(db_path)
    if reset:
        _prepare_database(path)
    elif not _is_empty(path):
        raise SeedRefusedError(f"数据库已有数据:{path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    app = create_app(
        {"DB_PATH": str(path), "HOLD_SECONDS": HOLD_SECONDS, "SCHEDULER_ENABLED": False}
    )
    with app.app_context():
        conn = get_db()
        actors = _create_accounts(conn)
        index = _create_events(conn, _minute_now(), actors)
        assignments = _seed_assignments(conn, actors, index)
        regs = _seed_registrations(conn, actors, index)
        logs = _seed_logs(conn, actors, index, regs)
        stats = _collect(conn)
        checked, total = _checkin_rate(conn, int(index[14]["id"]))
        mismatches = _reconcile(conn)
    return {
        "db_path": str(path),
        "counts": stats["counts"],
        "event_status": stats["event_status"],
        "reg_status": stats["reg_status"],
        "accounts": [
            (username, ",".join(roles), display)
            for username, _pwd, display, roles in ACCOUNTS
        ],
        "event_ids": {key: int(item["id"]) for key, item in index.items()},
        "registration_ids": dict(regs),
        "assignments": assignments,
        "logs": logs,
        "checkin": (checked, total),
        "mismatches": mismatches,
    }


def _print_summary(result: Mapping[str, Any]) -> None:
    """输出账号表与各类数据量。"""
    counts = result["counts"]
    status = result["event_status"]
    reg_status = result["reg_status"]
    checked, total = result["checkin"]
    rate = round(100.0 * checked / total, 1) if total else 0.0
    print("=" * 62)
    print("演示数据种子完成")
    print("=" * 62)
    print(f"数据库    : {result['db_path']}")
    print(f"活动      : {counts['events']} 个 · " + " / ".join(
        f"{key} {value}" for key, value in sorted(status.items())))
    print(f"场次/票种 : {counts['sessions']} / {counts['ticket_types']}")
    print(f"报名      : {counts['registrations']} 条 · " + " / ".join(
        f"{key} {value}" for key, value in sorted(reg_status.items())))
    print(f"票券      : {counts['tickets']} 张(T-1001 … T-{TICKET_BASE + counts['tickets']})")
    print(f"核验      : {counts['checkins']} 条")
    print(f"候补      : {counts['waitlist']} 条")
    print(f"检票授权  : {counts['checkin_assignments']} 条")
    print(f"操作日志  : {counts['operation_logs']} 条")
    print(f"活动 14   : 核销率 {checked}/{total} = {rate}%")
    print()
    print("账号列表:")
    print(f"  {'用户名':<10}{'角色':<26}显示名")
    for username, roles, display in result["accounts"]:
        print(f"  {username:<12}{roles:<26}{display}")
    print(f"  {'demo01…06':<12}{'PARTICIPANT':<26}观众 01…06(密码随机)")
    print()
    mismatches = result["mismatches"]
    if mismatches:
        print(f"对账结果:发现 {len(mismatches)} 处不一致")
        for ticket_type_id, name, reserved, active in mismatches:
            print(f"  · 票种 {ticket_type_id} {name}:reserved={reserved} 明细={active}")
    else:
        print("对账结果:reconcile=0(全部票种 reserved 与有效报名数一致)")


def main(argv: Sequence[str] | None = None) -> int:
    """命令行入口:重建数据库、打印摘要并返回退出码。"""
    parser = argparse.ArgumentParser(description="重建并灌入演示数据")
    parser.add_argument("--reset", action="store_true", help="删除现有数据库后重建")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="数据库文件路径")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        result = seed(args.reset, Path(args.db))
    except SeedRefusedError as exc:
        print(f"拒绝执行:{exc}")
        print("如需重建请使用: python -m scripts.seed_demo --reset")
        return 2
    _print_summary(result)
    if result["mismatches"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
