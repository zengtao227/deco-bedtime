import logging
import threading
import time

from flask import jsonify
from waitress import serve

from deco_bedtime.access import ALERT_AFTER_FAILURES, AccessControl
from deco_bedtime.alerting import send_telegram_message
from deco_bedtime.config import Config, load_config
from deco_bedtime.deco_app import DecoApp
from deco_bedtime.router import DecoRouter
from deco_bedtime.storage import init_db
from deco_bedtime.web import create_app

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("deco_bedtime")

CHECK_SECONDS = 30.0
# 不和 30 秒取整：若另有程序每 30 秒登录一次 Deco，重试不会每次都撞上它。
RETRY_SECONDS = 7.0
# 一直失败多半是密码错或路由器卡住，放慢，免得反复登录触发锁定。
SLOW_RETRY_SECONDS = 120.0
STALE_SECONDS = 300.0


class Worker:
    def __init__(self, control: AccessControl) -> None:
        self._control = control
        self.last_check = time.monotonic()

    def run(self) -> None:
        while True:
            self.run_once()
            self._control.wake.wait(self.wait_seconds)
            self._control.wake.clear()

    @property
    def wait_seconds(self) -> float:
        failures = self._control.worst_failures
        if failures == 0:
            return CHECK_SECONDS
        return RETRY_SECONDS if failures < ALERT_AFTER_FAILURES else SLOW_RETRY_SECONDS

    def run_once(self) -> None:
        try:
            self._control.tick()
            self.last_check = time.monotonic()
        except Exception:
            logger.exception("Schedule check failed, will retry")

    @property
    def healthy(self) -> bool:
        return time.monotonic() - self.last_check < STALE_SECONDS


def _alert(config: Config, text: str) -> None:
    if not (config.telegram_bot_token and config.telegram_chat_id):
        return
    try:
        send_telegram_message(config.telegram_bot_token, config.telegram_chat_id, text)
    except Exception as error:
        # 请求地址里带有 bot token，只记类型。
        logger.error("Telegram message failed exception_type=%s", type(error).__name__)


def main() -> None:
    config = load_config()
    init_db(config.db_path)
    router = DecoRouter(config.deco_host, config.deco_username, config.deco_password)
    app_channel = DecoApp(
        config.deco_host,
        config.tplink_email,
        config.tplink_password,
        config.deco_ssh_fingerprint,
    )
    control = AccessControl(
        config.db_path,
        set_blocked=app_channel.set_blocked,
        alert=lambda text: _alert(config, text),
        zone=config.timezone,
        protected_macs=config.protected_macs,
        language=config.default_language,
    )
    worker = Worker(control)
    threading.Thread(target=worker.run, daemon=True, name="bedtime").start()

    app = create_app(
        control, router.online_devices, config.admin_password, config.url_prefix
    )

    @app.get("/health")
    def health():
        return jsonify({"healthy": worker.healthy}), 200 if worker.healthy else 503

    serve(app, host="0.0.0.0", port=8092, threads=4)


if __name__ == "__main__":
    main()
