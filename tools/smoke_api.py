"""端到端 API 冒烟:按需求主路径逐条打真实 HTTP 接口。

用法::

    python tools/smoke_api.py [base_url]
"""

from __future__ import annotations

import csv
import io
import sys
import uuid

import requests

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5001"
XHR = {"X-Requested-With": "XMLHttpRequest"}


class Check:
    """极简断言收集器,失败继续跑完并汇总。"""

    def __init__(self) -> None:
        self.passed = 0
        self.failed: list[str] = []

    def that(self, name: str, condition: bool, detail: str = "") -> None:
        if condition:
            self.passed += 1
            print(f"  ok  {name}")
        else:
            self.failed.append(f"{name} {detail}")
            print(f" FAIL {name} {detail}")


def api(session: requests.Session, method: str, path: str, **kwargs):
    headers = dict(kwargs.pop("headers", {}))
    headers.update(XHR)
    response = session.request(method, BASE + path, headers=headers, timeout=15, **kwargs)
    try:
        payload = response.json()
    except ValueError:
        payload = None
    return response, payload


def login(username: str, password: str) -> requests.Session:
    session = requests.Session()
    response, payload = api(
        session, "POST", "/api/auth/login",
        json={"username": username, "password": password},
    )
    assert response.status_code == 200, (username, response.status_code, payload)
    return session


def main() -> int:
    check = Check()
    print("== 未登录可浏览 ==")
    anonymous = requests.Session()
    response, payload = api(anonymous, "GET", "/api/events?page_size=5&sort=price_desc")
    items = payload["data"]["items"]
    prices = [item.get("min_price_cents") for item in items]
    check.that("列表 200", response.status_code == 200)
    check.that("价格降序", prices == sorted(prices, reverse=True), str(prices))
    check.that("价格字段存在", all(price is not None for price in prices))

    print("== CSRF ==")
    bare = requests.Session()
    response = bare.post(BASE + "/api/auth/login", json={"username": "alice", "password": "Alice12345"})
    check.that("无 XHR 头被拒", response.status_code == 403, str(response.status_code))

    print("== 参与者报名 ==")
    alice = login("alice", "Alice12345")
    _, me = api(alice, "GET", "/api/auth/me")
    check.that("登录身份", me["data"]["user"]["username"] == "alice")
    key = f"smoke-{uuid.uuid4()}"
    _, detail = api(alice, "GET", "/api/events/3")
    session_id = detail["data"]["sessions"][0]["id"]
    ticket_type_id = detail["data"]["sessions"][0]["ticket_types"][0]["id"]
    _, mine = api(alice, "GET", "/api/registrations/mine")
    for item in mine["data"]["items"]:
        if item["session_id"] == session_id and item["status"] in ("PENDING", "CONFIRMED"):
            api(alice, "POST", f"/api/registrations/{item['id']}/cancel")
    body = {"session_id": session_id, "ticket_type_id": ticket_type_id, "idempotency_key": key}
    first, created = api(alice, "POST", "/api/registrations", json=body)
    second, replayed = api(alice, "POST", "/api/registrations", json=body)
    check.that("首次报名 201", first.status_code == 201, str(first.status_code))
    check.that("幂等重放 200", second.status_code == 200, str(second.status_code))
    reg_id = created["data"]["registration"]["id"]
    check.that("幂等同 id", replayed["data"]["registration"]["id"] == reg_id)

    _, confirmed = api(alice, "POST", f"/api/registrations/{reg_id}/confirm")
    ticket = confirmed["data"]["ticket"]
    check.that("确认出票", bool(ticket["ticket_no"]), str(ticket))
    qr = alice.get(BASE + f"/api/tickets/{ticket['id']}/qrcode", headers=XHR)
    check.that("二维码 PNG", qr.headers["Content-Type"] == "image/png" and qr.content[:4] == b"\x89PNG")

    print("== 越权与检票 ==")
    bob = login("bob", "Bob12345")
    denied, _ = api(bob, "POST", f"/api/registrations/{reg_id}/cancel")
    check.that("他人报名不可取消", denied.status_code in (403, 404), str(denied.status_code))

    staff = login("staff01", "Staff12345")
    _, lookup = api(staff, "GET", f"/api/checkin/lookup?ticket_no={ticket['ticket_no']}")
    check.that("未分配场次不泄露详情", lookup["data"]["result"] == "NOT_AUTHORIZED"
               and "session" not in lookup["data"], str(lookup["data"]))
    verify, _ = api(staff, "POST", "/api/checkin/verify", json={"ticket_no": ticket["ticket_no"]})
    check.that("未分配场次核验 403", verify.status_code == 403, str(verify.status_code))

    _, assigned = api(staff, "GET", "/api/checkin/lookup?ticket_no=T-1002")
    check.that(
        "已分配场次可查看",
        assigned["data"]["result"] not in ("NOT_AUTHORIZED", "NOT_FOUND"),
        str(assigned["data"].get("result")),
    )
    _, duplicate = api(staff, "POST", "/api/checkin/verify", json={"ticket_no": "T-1002"})
    check.that(
        "重复核验幂等",
        duplicate.get("data", {}).get("result") == "ALREADY_CHECKED_IN",
        str(duplicate),
    )

    print("== 组织者统计/导出 ==")
    org = login("org", "Org123456")
    _, stats = api(org, "GET", "/api/events/1/stats")
    check.that("统计 200", stats["data"]["summary"]["confirmed"] >= 1, str(stats["data"]["summary"]))
    export = org.get(BASE + "/api/events/1/export.csv", headers=XHR)
    text = export.content.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    check.that("CSV 带 BOM", export.content.startswith(b"\xef\xbb\xbf"))
    check.that("CSV 表头与行", len(rows) >= 2 and "票号" in rows[0], str(rows[:2]))

    stranger = login("org2", "Org123456")
    forbidden, _ = api(stranger, "GET", "/api/events/1/stats")
    check.that("他人活动统计 403", forbidden.status_code == 403, str(forbidden.status_code))

    print("== 管理员 ==")
    admin = login("admin", "Admin12345")
    _, logs = api(admin, "GET", "/api/logs?page_size=5")
    check.that("日志 200", logs["data"]["total"] > 0)
    forbidden, _ = api(alice, "GET", "/api/logs")
    check.that("参与者看日志 403", forbidden.status_code == 403, str(forbidden.status_code))
    _, pending = api(admin, "GET", "/api/admin/events?status=PENDING_REVIEW")
    check.that("待审列表", pending["data"]["total"] >= 2, str(pending["data"]["total"]))

    print(f"\n通过 {check.passed} 项,失败 {len(check.failed)} 项")
    for failure in check.failed:
        print(" -", failure)
    return 0 if not check.failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
