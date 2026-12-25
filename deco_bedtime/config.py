import os
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from deco_bedtime.i18n import LANGUAGES

MIN_PASSWORD_LENGTH = 6


@dataclass(frozen=True)
class Config:
    deco_host: str
    deco_username: str
    deco_password: str
    admin_password: str
    tplink_email: str
    tplink_password: str = field(repr=False)
    deco_ssh_fingerprint: str
    timezone: ZoneInfo
    default_language: str
    db_path: str
    url_prefix: str
    protected_macs: frozenset[str]
    telegram_bot_token: str
    telegram_chat_id: str


def normalize_mac(mac: str) -> str:
    return mac.strip().upper().replace(":", "-")


def load_config() -> Config:
    env = os.environ
    missing = [
        name
        for name in ("DECO_HOST", "DECO_PASSWORD", "TPLINK_EMAIL", "ADMIN_PASSWORD")
        if not env.get(name)
    ]
    if missing:
        raise RuntimeError(f"Missing required settings: {', '.join(missing)}")
    if len(env["ADMIN_PASSWORD"]) < MIN_PASSWORD_LENGTH:
        raise RuntimeError(f"ADMIN_PASSWORD needs at least {MIN_PASSWORD_LENGTH} characters")
    default_language = env.get("DEFAULT_LANGUAGE") or "en"
    if default_language not in LANGUAGES:
        raise RuntimeError(f"DEFAULT_LANGUAGE must be one of: {', '.join(LANGUAGES)}")
    prefix = env.get("URL_PREFIX", "").strip("/")
    return Config(
        deco_host=env["DECO_HOST"],
        deco_username=env.get("DECO_USERNAME") or "admin",
        deco_password=env["DECO_PASSWORD"],
        admin_password=env["ADMIN_PASSWORD"],
        tplink_email=env["TPLINK_EMAIL"],
        tplink_password=env.get("TPLINK_PASSWORD") or env["DECO_PASSWORD"],
        deco_ssh_fingerprint=env.get("DECO_SSH_FINGERPRINT", ""),
        timezone=ZoneInfo(env.get("TIMEZONE") or "UTC"),
        default_language=default_language,
        db_path=env.get("DB_PATH") or "/data/deco_bedtime.sqlite3",
        url_prefix=f"/{prefix}" if prefix else "",
        protected_macs=frozenset(
            normalize_mac(mac)
            for mac in env.get("PROTECTED_MACS", "").split(",")
            if mac.strip()
        ),
        telegram_bot_token=env.get("TELEGRAM_BOT_TOKEN", ""),
        telegram_chat_id=env.get("TELEGRAM_CHAT_ID", ""),
    )
