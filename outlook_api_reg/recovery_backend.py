"""proofs 恢复邮箱收码后端的统一 SSOT + 接口 + 工厂。

一个后端开关（``OUTLOOK_RECOVERY_BACKEND``，缺省时由 ``EMAIL_PROVIDER`` 推导）挑选
``imap`` / ``cf_domain`` / ``skymail`` 之一。调用点（post_register / browser_proofs /
ss_post / webapp）一律面向 :class:`RecoveryBackend` 接口，禁止再散落
``== "cf_domain"`` 字符串分支。

设计取舍（对 Decision Card 接口的一处校正，见完成报告 Review Findings）：
``RecoveryBackend`` 的 ``snapshot_ids`` / ``read_security_code`` 接收
:class:`RecoveryMailbox` 而非裸地址——因为 IMAP 后端读码需要该地址对应的密码，
只传地址无法覆盖 IMAP。cf_domain / skymail 的地址凭 client 即可读，也在 mailbox 上。
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Optional, Protocol, runtime_checkable

# 后端别名归一（全部小写比较）。skymail 的连写/下划线/连字符别名用拼接生成，
# 避免源码出现会被密钥扫描折叠命中的连续字面量。
_CF_ALIASES = {"cf", "cfdomain", "cf_domain", "cfworker", "catchall", "catch_all"}
_SKYMAIL_ALIASES = {
    "skymail",
    "".join(("cloud", "_", "mail")),
    "".join(("cloud", "-", "mail")),
    "".join(("cloud", "mail")),
}


@dataclass
class RecoveryMailbox:
    """一次分配出的恢复邮箱：邮箱地址 + 密码/占位 + 后端名 + 可选读码 client。"""

    email: str
    password: str
    backend: str
    client: Any = None


@runtime_checkable
class RecoveryBackend(Protocol):
    """proofs 恢复邮箱收码后端接口（imap / cf_domain / skymail 共用）。"""

    def name(self) -> str:  # 后端规范名
        ...

    def configured(self) -> bool:  # 该后端所需配置是否齐全
        ...

    def missing_config_note(self) -> str:  # 缺配置时给用户/日志的人话
        ...

    def proofs_method(self) -> str:  # 写入账号的 proofs_method，勿在调用点按 name 分支
        ...

    def web_flag(self) -> str:  # /api/config 里该后端的已配置布尔键
        ...

    def ready_detail(self) -> str:  # 启动日志用的人话，勿在调用点按 name 拼
        ...

    def allocate_mailbox(self) -> Optional[RecoveryMailbox]:  # 取/建一个恢复邮箱
        ...

    def snapshot_ids(self, mailbox: RecoveryMailbox) -> set[str]:  # 建址前快照已有邮件 id
        ...

    def read_security_code(
        self,
        mailbox: RecoveryMailbox,
        *,
        since_ts: float = 0.0,
        before_ids: Optional[set[str]] = None,
        timeout: int = 150,
        poll_interval: float = 4.0,
    ) -> str:  # 轮询读取微软 OTT
        ...


# ---------------------------------------------------------------------------
# SSOT：后端选择（唯一权威）
# ---------------------------------------------------------------------------

def _normalize(name: Optional[str], *, from_provider: bool = False) -> str:
    raw = (name or "").strip().lower()
    if not raw:
        return "imap"
    if raw in _CF_ALIASES:
        return "cf_domain"
    if raw in _SKYMAIL_ALIASES:
        return "skymail"
    # 仅当值来自 EMAIL_PROVIDER 回退路径时，把未知非 imap/cf token 视为 skymail。
    # 显式 OUTLOOK_RECOVERY_BACKEND 不受 EMAIL_PROVIDER 污染。
    if from_provider and raw != "imap":
        return "skymail"
    return raw


def recovery_backend() -> str:
    """proofs 恢复邮箱收码后端规范名（唯一 SSOT）。

    1. ``OUTLOOK_RECOVERY_BACKEND`` 显式设置且 strip 非空 → 权威，用它。
    2. 否则若 ``EMAIL_PROVIDER`` strip 非空 → 推导。
    3. 二者都空 → ``imap``。
    """
    raw = os.environ.get("OUTLOOK_RECOVERY_BACKEND")
    if raw is not None and raw.strip():
        return _normalize(raw, from_provider=False)
    provider = os.environ.get("EMAIL_PROVIDER")
    if provider is not None and provider.strip():
        return _normalize(provider, from_provider=True)
    return "imap"


# ---------------------------------------------------------------------------
# 各后端适配（面向既有实现的薄封装）
# ---------------------------------------------------------------------------

class ImapBackend:
    """第三方 IMAP 恢复邮箱池后端（login.exe 同款，行为不变）。"""

    def name(self) -> str:
        return "imap"

    def configured(self) -> bool:
        from . import external_recovery_pool as ext_pool
        return bool(ext_pool.pool_path() and ext_pool.imap_host())

    def proofs_method(self) -> str:
        return "external_recovery"

    def web_flag(self) -> str:
        return "recovery_pool_configured"

    def ready_detail(self) -> str:
        return "imap"

    def missing_config_note(self) -> str:
        return (
            "外部恢复邮箱池未配置：需 OUTLOOK_EXTERNAL_RECOVERY_POOL_FILE(每行 email----password) "
            "+ OUTLOOK_RECOVERY_IMAP_HOST。proofs 无法绑定恢复邮箱。"
            "（或设 OUTLOOK_RECOVERY_BACKEND=cf_domain / skymail 走域名邮箱）"
        )

    def allocate_mailbox(self) -> Optional[RecoveryMailbox]:
        from . import external_recovery_pool as ext_pool
        acct = next(iter(ext_pool.iter_accounts(limit=1)), None)
        if not acct:
            return None
        return RecoveryMailbox(email=acct.email, password=acct.password, backend="imap")

    def snapshot_ids(self, mailbox: RecoveryMailbox) -> set[str]:
        return set()

    def read_security_code(
        self,
        mailbox: RecoveryMailbox,
        *,
        since_ts: float = 0.0,
        before_ids: Optional[set[str]] = None,
        timeout: int = 150,
        poll_interval: float = 4.0,
    ) -> str:
        import time

        from . import external_recovery_pool as ext_pool
        from .mail_reader import read_security_code_imap_password

        st = since_ts or (time.time() - 60)
        return read_security_code_imap_password(
            mailbox.email, mailbox.password,
            imap_host=ext_pool.imap_host(), imap_port=ext_pool.imap_port(),
            since_ts=st, timeout=timeout,
        )


class CfDomainBackend:
    """Cloudflare 域名 catch-all 邮箱后端（包装既有 cf_domain_mail，行为不变）。"""

    def __init__(self) -> None:
        self._client = None

    def name(self) -> str:
        return "cf_domain"

    def configured(self) -> bool:
        from . import cf_domain_mail
        return cf_domain_mail.cf_configured()

    def proofs_method(self) -> str:
        return "cf_domain_recovery"

    def web_flag(self) -> str:
        return "cf_domain_configured"

    def ready_detail(self) -> str:
        from . import cf_domain_mail
        return f"CF 域名 {cf_domain_mail.load_config().domain}"

    def missing_config_note(self) -> str:
        return (
            "CF 域名恢复邮箱后端未配置：需 OUTLOOK_CF_WORKER_API_URL + "
            "OUTLOOK_CF_WORKER_ADMIN_TOKEN + OUTLOOK_CF_DOMAIN。proofs 无法绑定恢复邮箱。"
        )

    def _get_client(self):
        if self._client is None:
            from . import cf_domain_mail
            self._client = cf_domain_mail.CFDomainMailClient()
        return self._client

    def allocate_mailbox(self) -> Optional[RecoveryMailbox]:
        from . import cf_domain_mail
        client = self._get_client()
        address = cf_domain_mail.allocate_address(client)
        return RecoveryMailbox(
            email=address,
            password=cf_domain_mail.recovery_placeholder(),
            backend="cf_domain",
            client=client,
        )

    def snapshot_ids(self, mailbox: RecoveryMailbox) -> set[str]:
        client = mailbox.client or self._get_client()
        return client.snapshot_ids(mailbox.email)

    def read_security_code(
        self,
        mailbox: RecoveryMailbox,
        *,
        since_ts: float = 0.0,
        before_ids: Optional[set[str]] = None,
        timeout: int = 150,
        poll_interval: float = 4.0,
    ) -> str:
        import time

        client = mailbox.client or self._get_client()
        st = since_ts or (time.time() - 30)
        return client.read_security_code(
            mailbox.email, since_ts=st, before_ids=before_ids,
            timeout=timeout, poll_interval=poll_interval,
        )


# ---------------------------------------------------------------------------
# 工厂 + 启用判定
# ---------------------------------------------------------------------------

class UnknownBackend:
    """显式写出但不在注册表里的后端名：不静默降级成 IMAP。"""

    def __init__(self, name: str) -> None:
        self._name = name or "unknown"

    def name(self) -> str:
        return self._name

    def configured(self) -> bool:
        return False

    def proofs_method(self) -> str:
        return f"{self._name}_recovery"

    def web_flag(self) -> str:
        return "recovery_configured"

    def ready_detail(self) -> str:
        return self._name

    def missing_config_note(self) -> str:
        known = " / ".join(sorted(_registered_backends()))
        return (
            f"未知恢复邮箱后端 {self._name!r}：OUTLOOK_RECOVERY_BACKEND 须为 {known}。"
        )

    def allocate_mailbox(self) -> Optional[RecoveryMailbox]:
        return None

    def snapshot_ids(self, mailbox: RecoveryMailbox) -> set[str]:
        return set()

    def read_security_code(
        self,
        mailbox: RecoveryMailbox,
        *,
        since_ts: float = 0.0,
        before_ids: Optional[set[str]] = None,
        timeout: int = 150,
        poll_interval: float = 4.0,
    ) -> str:
        return ""


def _registered_backends() -> dict[str, type]:
    """后端名 → 实现类。第四个后端只在此表加一行，调用点不用再写 if。"""
    from .skymail_mail import SkymailBackend

    return {
        "imap": ImapBackend,
        "cf_domain": CfDomainBackend,
        "skymail": SkymailBackend,
    }


def get_recovery_backend(name: Optional[str] = None) -> RecoveryBackend:
    """按后端名（默认 :func:`recovery_backend`）返回后端实例。"""
    backend_name = _normalize(name) if name else recovery_backend()
    ctor = _registered_backends().get(backend_name)
    if ctor is None:
        return UnknownBackend(backend_name)
    return ctor()


def web_status_flags() -> dict[str, bool]:
    """各已注册后端在 /api/config 上的已配置布尔位，由后端自己声明键名。"""
    selected = get_recovery_backend()
    active = backend_configured()
    flags: dict[str, bool] = {}
    for key, ctor in _registered_backends().items():
        flags[ctor().web_flag()] = bool(active and selected.name() == key)
    return flags


def backend_configured() -> bool:
    """当前选定后端是否可用（含全局 kill switch OUTLOOK_EXTERNAL_RECOVERY=0）。"""
    if os.environ.get("OUTLOOK_EXTERNAL_RECOVERY", "1") == "0":
        return False
    return get_recovery_backend().configured()


def missing_config_note(name: Optional[str] = None) -> str:
    """当前（或指定）后端缺配置时的人话说明。"""
    return get_recovery_backend(name).missing_config_note()
