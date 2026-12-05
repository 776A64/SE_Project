"""页面蓝图:模板渲染、公共上下文与页面级守卫。"""

# routes 反向引用本模块的 web_bp,注册函数里用延迟导入打破循环依赖,
# pylint 仍会把它判为循环依赖,这里显式放行。
# pylint: disable=cyclic-import

from __future__ import annotations

from typing import Any

from flask import Blueprint, Flask, render_template

from app.models import CurrentUser
from app.security import current_user

web_bp = Blueprint("web", __name__)


def page_context(**extra: Any) -> dict[str, Any]:
    """构造页面共用的模板上下文:me(可空)与 roles(始终是列表)。"""
    actor = current_user()
    context: dict[str, Any] = {"me": actor, "roles": roles_of(actor)}
    context.update(extra)
    return context


def roles_of(actor: CurrentUser | None) -> list[str]:
    """当前用户的角色编码列表。"""
    return list(actor.roles) if actor is not None else []


def render_error_page(code: int, message: str) -> str:
    """渲染 error.html;未登录时 me 为空,base.html 会隐藏账号菜单。"""
    return render_template("error.html", **page_context(code=code, message=message))


def register_web(app: Flask) -> None:
    """注册页面蓝图与路由(重复调用安全)。"""
    if "web" in app.blueprints:
        return
    # pylint: disable=import-outside-toplevel,unused-import
    # 延迟导入:routes 需要引用 web_bp,放顶层会形成循环导入。
    from app.web import routes  # noqa: F401  # 导入即注册路由

    app.register_blueprint(web_bp)
