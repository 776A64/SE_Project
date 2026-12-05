"""页面路由:活动浏览、我的报名/票券、主办方与后台页面。"""

from __future__ import annotations

from typing import Any

from flask import redirect, render_template, request, url_for

from app.errors import ForbiddenError
from app.models import CurrentUser
from app.security import current_user
from app.services.query_service import QueryService
from app.web import page_context, web_bp


def _render(template: str, **extra: Any) -> str:
    """渲染模板并注入 me/roles 等公共上下文。"""
    return render_template(template, **page_context(**extra))


def _login_redirect() -> Any:
    """未登录:302 到登录页,并带上 next 回跳地址。"""
    target = request.path
    if request.query_string:
        target = f"{target}?{request.query_string.decode('utf-8', 'replace')}"
    return redirect(url_for("web.login", next=target), 302)


def _actor_or_redirect() -> CurrentUser | None:
    """取当前用户;未登录时返回 None,由调用方决定跳转。"""
    return current_user()


def _require_role(actor: CurrentUser, *codes: str) -> None:
    """角色不足时抛 ForbiddenError,由全局处理器渲染 403 页面。"""
    if not any(actor.has_role(code) for code in codes):
        raise ForbiddenError("无权访问该页面")


def _require_owner(actor: CurrentUser, organizer_id: int) -> None:
    """非属主且非管理员时拒绝访问。"""
    if organizer_id != actor.id and not actor.has_role("ADMIN"):
        raise ForbiddenError("只能访问自己的活动")


@web_bp.get("/")
def home() -> str:
    """首页即活动列表。"""
    return _render("events/list.html")


@web_bp.get("/events")
def event_list() -> str:
    """活动列表页。"""
    return _render("events/list.html")


@web_bp.get("/events/<int:event_id>")
def event_detail(event_id: int) -> str:
    """活动详情页:未发布活动对非属主抛 404,由全局处理器渲染错误页。"""
    QueryService().detail(event_id, current_user())
    return _render("events/detail.html")


@web_bp.get("/login")
def login() -> str:
    """登录/注册切换页(?mode=register)。"""
    return _render("login.html")


@web_bp.get("/me/registrations")
def my_registrations() -> Any:
    """我的报名页,需要登录。"""
    actor = _actor_or_redirect()
    if actor is None:
        return _login_redirect()
    return _render("me/registrations.html")


@web_bp.get("/me/tickets")
def my_tickets() -> Any:
    """我的票券页,需要登录。"""
    actor = _actor_or_redirect()
    if actor is None:
        return _login_redirect()
    return _render("me/tickets.html")


@web_bp.get("/organizer/events")
def organizer_events() -> Any:
    """主办方活动管理页,需要 ORGANIZER。"""
    actor = _actor_or_redirect()
    if actor is None:
        return _login_redirect()
    _require_role(actor, "ORGANIZER")
    return _render("organizer/events.html")


@web_bp.get("/organizer/events/new")
def organizer_event_new() -> Any:
    """新建活动页(空表单)。"""
    actor = _actor_or_redirect()
    if actor is None:
        return _login_redirect()
    _require_role(actor, "ORGANIZER")
    return _render("organizer/edit_event.html", event=None)


@web_bp.get("/organizer/events/<int:event_id>/edit")
def organizer_event_edit(event_id: int) -> Any:
    """编辑活动页:属主或管理员可进入,页面数据由前端按 id 拉取。"""
    actor = _actor_or_redirect()
    if actor is None:
        return _login_redirect()
    _require_role(actor, "ORGANIZER")
    detail = QueryService().detail(event_id, actor)
    _require_owner(actor, detail.summary.organizer_id)
    return _render("organizer/edit_event.html", event=None)


@web_bp.get("/organizer/events/<int:event_id>/stats")
def organizer_event_stats(event_id: int) -> Any:
    """活动统计页:属主或管理员。"""
    actor = _actor_or_redirect()
    if actor is None:
        return _login_redirect()
    _require_role(actor, "ORGANIZER", "ADMIN")
    detail = QueryService().detail(event_id, actor)
    _require_owner(actor, detail.summary.organizer_id)
    return _render("organizer/stats.html")


@web_bp.get("/admin/reviews")
def admin_reviews() -> Any:
    """活动审核页,需要 ADMIN。"""
    actor = _actor_or_redirect()
    if actor is None:
        return _login_redirect()
    _require_role(actor, "ADMIN")
    return _render("admin/reviews.html")


@web_bp.get("/admin/logs")
def admin_logs() -> Any:
    """操作日志页,需要 ADMIN。"""
    actor = _actor_or_redirect()
    if actor is None:
        return _login_redirect()
    _require_role(actor, "ADMIN")
    return _render("admin/logs.html")


@web_bp.get("/checkin")
def checkin_index() -> Any:
    """检票工作台,需要 INSPECTOR 或 ADMIN。"""
    actor = _actor_or_redirect()
    if actor is None:
        return _login_redirect()
    _require_role(actor, "INSPECTOR", "ADMIN")
    return _render("checkin/index.html")
