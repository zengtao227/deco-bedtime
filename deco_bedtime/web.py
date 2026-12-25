"""手机网页。所有地址都在 url_prefix 下，方便反向代理只转发这一段。"""

import hashlib
import hmac
import logging
import secrets
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from flask import (
    Blueprint,
    Flask,
    Response,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)

from deco_bedtime.access import AccessControl
from deco_bedtime.i18n import LANGUAGES, translate
from deco_bedtime.storage import get_setting, set_setting

DAY_NAMES = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
MAX_LOGIN_DELAY_SECONDS = 30.0

logger = logging.getLogger("deco_bedtime")


class LoginThrottle:
    """连续输错就拉长等待，最多 30 秒。

    全局计数，不按来源 IP：Docker 和反向代理会让来源地址不可靠。只延迟、不锁死，
    免得孩子故意输错把家长关在门外；已登录的手机不受影响。
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._failures = 0
        self._next_allowed = 0.0

    def attempt(self, supplied: str, expected: str) -> bool | None:
        """True 通过，False 密码错，None 表示还在等待期、没有检查密码。"""
        with self._lock:
            now = time.monotonic()
            if now < self._next_allowed:
                return None
            if hmac.compare_digest(supplied.encode(), expected.encode()):
                self._failures = 0
                return True
            self._failures += 1
            self._next_allowed = now + min(
                2.0 ** min(self._failures, 10), MAX_LOGIN_DELAY_SECONDS
            )
            return False


def _secret_key(db_path: str) -> str:
    # 存进数据库，重建容器后手机不用重新登录。
    key = get_setting(db_path, "web_secret_key")
    if key is None:
        key = secrets.token_hex(32)
        set_setting(db_path, "web_secret_key", key)
    return key


def _describe(timestamp: float | None, zone: ZoneInfo, _: Callable[..., str]) -> str:
    if timestamp is None:
        return ""
    moment = datetime.fromtimestamp(timestamp, zone)
    today = datetime.now(zone).date()
    names = {today: "今天", today + timedelta(days=1): "明天"}
    day = names.get(moment.date(), DAY_NAMES[moment.weekday()])
    return f"{_(day)} {moment:%H:%M}"


def _upcoming(holiday: dict, today: str) -> list[dict]:
    """正在放和以后的假期；已经过完的不再显示。"""
    return [
        item | {"year": item["first"][:4]}
        for item in holiday["periods"]
        if item["last"] >= today
    ]


def create_app(
    control: AccessControl,
    online_devices: Callable[[], list[dict]],
    password: str,
    url_prefix: str = "",
) -> Flask:
    app = Flask(__name__)
    # 首页带不带结尾斜杠都直接响应，不跳转：反向代理后面跳转地址会变错。
    app.url_map.strict_slashes = False
    pages = Blueprint("pages", __name__, url_prefix=url_prefix or None)
    app.secret_key = _secret_key(control.db_path)
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(days=365),
    )
    # 登录状态绑定当前密码：换密码后，所有旧登录立即失效。
    login_mark = hmac.new(
        app.secret_key.encode(), password.encode(), hashlib.sha256
    ).hexdigest()
    throttle = LoginThrottle()

    def language() -> str:
        """手动选过的优先，否则跟浏览器走。"""
        return session.get("language") or request.accept_languages.best_match(
            LANGUAGES, control.language
        )

    def _(text: str, **values: object) -> str:
        return translate(language(), text, **values)

    @app.context_processor
    def language_values() -> dict:
        return {"_": _, "language": language()}

    def logged_in() -> bool:
        return hmac.compare_digest(str(session.get("login", "")), login_mark)

    def require_login_and_token() -> None:
        token = str(session.get("csrf", ""))
        if not logged_in() or not token:
            abort(403)
        if not hmac.compare_digest(request.form.get("csrf", "").encode(), token.encode()):
            abort(403)

    def today() -> str:
        return datetime.now(control.zone).date().isoformat()

    def find(mac: str) -> dict:
        device = control.device(mac)
        if device is None:
            abort(404)
        return device

    def render(template: str, message: str = "", **values) -> tuple[str, int]:
        html = render_template(
            template,
            csrf=session["csrf"],
            message=message,
            describe=lambda moment: _describe(moment, control.zone, _),
            **values,
        )
        return html, 400 if message else 200

    def list_page(message: str = "") -> tuple[str, int]:
        devices = control.devices()
        groups: dict[str, list[dict]] = {}
        for device in sorted(devices, key=lambda item: item["person"] == ""):
            groups.setdefault(device["person"], []).append(device)
        who = request.args.get("who", session.get("who"))
        if who not in groups:
            who = next(iter(groups), "")
        session["who"] = who
        return render(
            "list.html",
            message,
            devices=devices,
            groups=groups,
            who=who,
            holiday=control.holiday(who),
            next_holiday=next(iter(_upcoming(control.holiday(who), today())), None),
            today=today(),
            has_holiday_page=who in people(),
        )

    def holiday_page(person: str, message: str = "") -> tuple[str, int]:
        if person not in people():
            abort(404)
        return render(
            "holiday.html",
            message,
            person=person,
            holiday=control.holiday(person),
            periods=_upcoming(control.holiday(person), today()),
        )

    def people() -> list[str]:
        return sorted({item["person"] for item in control.devices()} - {""})

    def device_page(mac: str, message: str = "") -> tuple[str, int]:
        return render(
            "device.html",
            message,
            device=find(mac),
            day_names=DAY_NAMES,
            people=people(),
        )

    def add_page(message: str = "") -> tuple[str, int]:
        try:
            candidates = control.candidates(online_devices())
        except Exception as error:
            # 异常消息可能带有登录令牌，只记类型。
            logger.error("Could not read online devices exception_type=%s", type(error).__name__)
            candidates = []
            message = message or _("没连上 Deco，稍等几秒再打开这一页")
        return render(
            "add.html",
            message,
            candidates=candidates,
            people=people(),
            who=session.get("who", ""),
        )

    @pages.after_request
    def security_headers(response: Response) -> Response:
        response.headers["X-Frame-Options"] = "DENY"
        if request.endpoint != "pages.icon":
            response.headers["Cache-Control"] = "no-store"
        return response

    @pages.get("/")
    def home():
        if not logged_in():
            return render_template("login.html", message="")
        return list_page()

    @pages.post("/login")
    def login():
        result = throttle.attempt(request.form.get("password", ""), password)
        if result:
            chosen = session.get("language")
            session.clear()
            if chosen:
                session["language"] = chosen
            session.permanent = True
            session["login"] = login_mark
            session["csrf"] = secrets.token_hex(16)
            return redirect(url_for("pages.home"), 303)
        message = _("输错次数较多，请等半分钟再试") if result is None else _("密码不对")
        return render_template("login.html", message=message), (
            429 if result is None else 401
        )

    @pages.get("/language/<any(en, zh):code>")
    def language_choice(code: str):
        session.permanent = True
        session["language"] = code
        return redirect(url_for("pages.home"), 303)

    @pages.get("/status")
    def status():
        if not logged_in():
            abort(403)
        return jsonify(
            {
                device["mac"]: {
                    key: device["status"][key] for key in ("blocked", "pending", "failed")
                }
                for device in control.devices()
            }
        )

    @pages.get("/add")
    def add_form():
        return add_page() if logged_in() else redirect(url_for("pages.home"), 303)

    @pages.post("/add")
    def add():
        require_login_and_token()
        mac = request.form.get("mac", "")
        try:
            control.add(
                mac, request.form.get("name", ""), request.form.get("person", "")
            )
        except ValueError as error:
            return add_page(_(str(error)))
        return redirect(url_for("pages.device", mac=mac), 303)

    @pages.get("/holiday/<person>")
    def holiday(person: str):
        return holiday_page(person) if logged_in() else redirect(url_for("pages.home"), 303)

    @pages.post("/holiday/<person>")
    def save_holiday(person: str):
        require_login_and_token()
        if person not in people():
            abort(404)
        form = request.form
        try:
            if form.get("action") == "times":
                control.save_holiday_times(
                    person, form.get("stop", ""), form.get("resume", "")
                )
            elif form.get("action") == "remove":
                control.remove_holiday(person, form.get("first", ""))
            else:
                control.add_holiday(
                    person,
                    form.get("first", ""),
                    form.get("last", ""),
                    form.get("name", ""),
                )
        except ValueError as error:
            return holiday_page(person, _("没有保存：{reason}", reason=_(str(error))))
        return redirect(url_for("pages.holiday", person=person), 303)

    @pages.get("/device/<mac>")
    def device(mac: str):
        return device_page(mac) if logged_in() else redirect(url_for("pages.home"), 303)

    @pages.post("/device/<mac>/action")
    def action(mac: str):
        require_login_and_token()
        actions = {
            "block": control.block_now,
            "allow": control.allow_now,
            "extend": control.extend,
        }
        action = actions.get(request.form.get("action", ""))
        if action is None:
            abort(400)
        try:
            action(find(mac))
        except ValueError as error:
            return list_page(_(str(error)))
        return redirect(url_for("pages.home"), 303)

    @pages.post("/device/<mac>/save")
    def save(mac: str):
        require_login_and_token()
        find(mac)
        form = request.form
        schedule = {
            "enabled": "enabled" in form,
            "days": [
                {
                    "on": f"on{day}" in form,
                    "stop": form.get(f"stop{day}", ""),
                    "resume": form.get(f"resume{day}", ""),
                }
                for day in range(7)
            ],
        }
        try:
            control.save(
                mac, form.get("name", ""), schedule, form.get("person", "")
            )
        except ValueError as error:
            return device_page(mac, _("没有保存：{reason}", reason=_(str(error))))
        return redirect(url_for("pages.home"), 303)

    @pages.post("/device/<mac>/remove")
    def remove(mac: str):
        require_login_and_token()
        find(mac)
        control.remove(mac)
        return redirect(url_for("pages.home"), 303)

    @pages.get("/manifest.json")
    def manifest():
        return jsonify(
            {
                "name": _("上网时间"),
                "short_name": _("上网时间"),
                "start_url": url_for("pages.home"),
                "scope": url_for("pages.home"),
                "display": "standalone",
                "background_color": "#1b1f3b",
                "theme_color": "#1b1f3b",
                "icons": [
                    {"src": url_for("pages.icon", size=size), "sizes": f"{size}x{size}",
                     "type": "image/png", "purpose": "any maskable"}
                    for size in (192, 512)
                ],
            }
        )

    @pages.get("/icon-<int:size>.png")
    def icon(size: int):
        return send_from_directory(app.static_folder, f"icon-{size}.png")

    app.register_blueprint(pages)
    return app
