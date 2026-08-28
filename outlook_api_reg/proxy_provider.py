"""住宅代理厂商适配：凭证 → 标准四段模板，供现有代理池 / register 消费。

调用点面向 :class:`ProxyProvider`，禁止在 register / captcha / 池里写
``if bright`` / ``if dataimpulse``。本模块只拼字符串，不发网、不写
``HTTP_PROXY``。
"""
from __future__ import annotations

import os
from typing import Optional, Protocol, runtime_checkable

_BRIGHT_ALIASES = {"bright", "brightdata", "bright_data", "bright-data", "brd"}
_DI_ALIASES = {"dataimpulse", "data_impulse", "data-impulse", "di"}
_RAW_ALIASES = {"raw", "http", "manual", "none", "off"}

_BRIGHT_CUSTOMER_PREFIX = "brd-customer-"
_DEFAULT_BRIGHT_HOST = "brd.superproxy.io"
_DEFAULT_BRIGHT_PORT = "44445"
_DEFAULT_DI_HOST = "gw.dataimpulse.com"
_DEFAULT_DI_PORT = "823"


def _db_setting(key: str) -> str:
    try:
        from .database import get_setting

        return get_setting(key, "")
    except Exception:  # noqa: BLE001 — 单测 / 未初始化库时回落空
        return ""


def _env(key: str, default: str = "") -> str:
    val = os.environ.get(key, "")
    if val and val.strip():
        return val.strip()
    db_val = _db_setting(key)
    if db_val and str(db_val).strip():
        return str(db_val).strip()
    return default


def _country_iso(country: str) -> str:
    raw = (country or "US").strip().upper()
    if len(raw) >= 2 and raw[:2].isalpha():
        return raw[:2]
    return "US"


def _normalize(name: Optional[str]) -> str:
    raw = (name or "").strip().lower()
    if not raw:
        return "raw"
    if raw in _BRIGHT_ALIASES:
        return "bright"
    if raw in _DI_ALIASES:
        return "dataimpulse"
    if raw in _RAW_ALIASES:
        return "raw"
    return raw


@runtime_checkable
class ProxyProvider(Protocol):
    def name(self) -> str: ...
    def configured(self) -> bool: ...
    def missing_config_note(self) -> str: ...
    def build_template(self, country: str = "US", *, sticky: bool = True) -> str: ...


def proxy_provider() -> str:
    """厂商规范名（唯一 SSOT）。

    1. ``PROXY_PROVIDER`` 显式且 strip 非空 → 权威。
    2. 否则 Bright 凭证齐 → ``bright``。
    3. 否则 DataImpulse 凭证齐 → ``dataimpulse``。
    4. 否则 ``raw``。
    """
    raw = os.environ.get("PROXY_PROVIDER")
    if raw is None or not raw.strip():
        raw = _db_setting("PROXY_PROVIDER")
    if raw is not None and str(raw).strip():
        return _normalize(str(raw))
    if BrightProvider().configured():
        return "bright"
    if DataImpulseProvider().configured():
        return "dataimpulse"
    return "raw"


def _four_part(host: str, port: str, username: str, password: str) -> str:
    if "{sid}" in (password or ""):
        raise RuntimeError("代理密码不能包含 {sid}（会破坏会话展开）")
    if ":" in (username or ""):
        raise RuntimeError("代理用户名不能包含冒号（四段模板会拆错）")
    return f"{host}:{port}:{username}:{password}"


class BrightProvider:
    """Bright Data Residential native proxy（brd.superproxy.io:44445）。"""

    def name(self) -> str:
        return "bright"

    def _customer(self) -> str:
        raw = _env("BRIGHT_CUSTOMER_ID")
        if raw.lower().startswith(_BRIGHT_CUSTOMER_PREFIX):
            return raw[len(_BRIGHT_CUSTOMER_PREFIX) :]
        return raw

    def _zone(self) -> str:
        raw = _env("BRIGHT_ZONE")
        if raw.lower().startswith("zone-"):
            return raw[5:]
        return raw

    def _password(self) -> str:
        return _env("BRIGHT_ZONE_PASSWORD")

    def configured(self) -> bool:
        return bool(self._customer() and self._zone() and self._password())

    def missing_config_note(self) -> str:
        missing = [
            key
            for key, ok in (
                ("BRIGHT_CUSTOMER_ID", self._customer()),
                ("BRIGHT_ZONE", self._zone()),
                ("BRIGHT_ZONE_PASSWORD", self._password()),
            )
            if not ok
        ]
        if not missing:
            return ""
        return "Bright Data 凭证不齐：" + "、".join(missing)

    def build_template(self, country: str = "US", *, sticky: bool = True) -> str:
        if not self.configured():
            raise RuntimeError(self.missing_config_note())
        cc = _country_iso(country).lower()
        user = f"{_BRIGHT_CUSTOMER_PREFIX}{self._customer()}-zone-{self._zone()}-country-{cc}"
        if sticky:
            user += "-session-{sid}"
        host = _env("BRIGHT_HOST", _DEFAULT_BRIGHT_HOST)
        port = _env("BRIGHT_PORT", _DEFAULT_BRIGHT_PORT)
        return _four_part(host, port, user, self._password())


class DataImpulseProvider:
    """DataImpulse rotating HTTP（gw.dataimpulse.com:823 + sessid）。"""

    def name(self) -> str:
        return "dataimpulse"

    def _login(self) -> str:
        return _env("DATAIMPULSE_LOGIN")

    def _password(self) -> str:
        return _env("DATAIMPULSE_PASSWORD")

    def configured(self) -> bool:
        return bool(self._login() and self._password())

    def missing_config_note(self) -> str:
        missing = [
            key
            for key, ok in (
                ("DATAIMPULSE_LOGIN", self._login()),
                ("DATAIMPULSE_PASSWORD", self._password()),
            )
            if not ok
        ]
        if not missing:
            return ""
        return "DataImpulse 凭证不齐：" + "、".join(missing)

    def build_template(self, country: str = "US", *, sticky: bool = True) -> str:
        if not self.configured():
            raise RuntimeError(self.missing_config_note())
        cc = _country_iso(country).lower()
        user = f"{self._login()}__cr.{cc}"
        if sticky:
            user += ";sessid.{sid}"
        host = _env("DATAIMPULSE_HOST", _DEFAULT_DI_HOST)
        port = _env("DATAIMPULSE_PORT", _DEFAULT_DI_PORT)
        return _four_part(host, port, user, self._password())


class RawProvider:
    """手搓 HTTP_PROXY / 池明文模板；本类不改写。"""

    def name(self) -> str:
        return "raw"

    def configured(self) -> bool:
        return bool((_env("HTTP_PROXY") or _env("HTTP_PROXY_POOL")))

    def missing_config_note(self) -> str:
        if self.configured():
            return ""
        return "未配置代理商凭证，也没有 HTTP_PROXY。请填 Bright / DataImpulse 或手搓代理。"

    def build_template(self, country: str = "US", *, sticky: bool = True) -> str:
        return _env("HTTP_PROXY") or _env("HTTP_PROXY_POOL")


class UnknownProvider:
    def __init__(self, name: str) -> None:
        self._name = name

    def name(self) -> str:
        return self._name

    def configured(self) -> bool:
        return False

    def missing_config_note(self) -> str:
        return f"未知代理商 {self._name}。请设 PROXY_PROVIDER=bright / dataimpulse / raw。"

    def build_template(self, country: str = "US", *, sticky: bool = True) -> str:
        raise RuntimeError(self.missing_config_note())


def _registered_providers() -> dict[str, type]:
    return {
        "bright": BrightProvider,
        "dataimpulse": DataImpulseProvider,
        "raw": RawProvider,
    }


def get_proxy_provider(name: Optional[str] = None) -> ProxyProvider:
    provider_name = _normalize(name) if name else proxy_provider()
    ctor = _registered_providers().get(provider_name)
    if ctor is None:
        return UnknownProvider(provider_name)
    return ctor()


def vacant_session_template(
    *,
    country: str = "US",
    explicit: Optional[str] = None,
) -> Optional[str]:
    """仅当没有手搓源时返回厂商 sticky 模板。绝不写 HTTP_PROXY。"""
    if (explicit or "").strip():
        return None
    if (os.environ.get("HTTP_PROXY") or "").strip():
        return None
    if (os.environ.get("HTTP_PROXY_POOL") or "").strip():
        return None
    provider = get_proxy_provider()
    if provider.name() == "raw" or not provider.configured():
        return None
    return provider.build_template(country, sticky=True)


def web_status() -> dict[str, object]:
    """给 /api/config 与面板的无密钥状态。"""
    explicit = ""
    env_p = os.environ.get("PROXY_PROVIDER")
    if env_p is not None and env_p.strip():
        explicit = _normalize(env_p)
    else:
        db_p = _db_setting("PROXY_PROVIDER")
        if db_p and str(db_p).strip():
            explicit = _normalize(str(db_p))
    provider = get_proxy_provider()
    return {
        "name": provider.name(),
        "configured": bool(provider.configured()) if provider.name() != "raw" else False,
        "missing": provider.missing_config_note(),
        "explicit": bool(explicit),
        "explicit_name": explicit,
    }
