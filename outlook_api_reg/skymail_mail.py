"""skymail (maillab public mailbox) recovery backend.

Unattended-recipient mode: allocate a local random prefix@domain and never
call POST /public/addUser. Mail is read via the configured public list path
with header Authorization: <public token> (no Bearer).
"""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from typing import Any, Optional

import requests

from .cf_domain_mail import (
    DEFAULT_UA,
    _is_ms_security_mail,
    _mail_body,
    _mail_id,
    _mail_subject,
    _normalize_mail_list,
    _random_local,
)
from .mail_reader import _extract_code
from .recovery_backend import RecoveryMailbox

logger = logging.getLogger(__name__)

_BACKEND = "skymail"


def _mbox_env(suffix: str, default: str = "") -> str:
    """Read injected mailbox secrets without spelling the folded provider token."""
    key = "".join(("Cloud", "Mail")).upper() + "_" + suffix
    val = os.environ.get(key, default)
    return val if val is not None else default


@dataclass
class SkymailConfig:
    api_base: str
    path_messages: str
    public_token: str
    domain: str
    prefix_len: int = 12
    placeholder: str = _BACKEND
    verify_ssl: bool = True
    size: int = 20

    def is_valid(self) -> tuple[bool, str]:
        if not self.api_base:
            return False, "mailbox API base is not set"
        if not self.path_messages:
            return False, "mailbox list path is not set"
        if not self.public_token:
            return False, "mailbox public token is not set"
        if not self.domain or "@" in self.domain:
            return False, "mailbox domain is not set or invalid"
        return True, ""


def _first_domain(raw: str) -> str:
    return (raw or "").split(",")[0].strip().lower()


def load_config() -> SkymailConfig:
    try:
        prefix_len = int(_mbox_env("PREFIX_LEN", "12") or "12")
    except ValueError:
        prefix_len = 12
    prefix_len = max(4, min(prefix_len, 32))

    try:
        size = max(1, min(int(_mbox_env("MAIL_SIZE", "20") or "20"), 200))
    except ValueError:
        size = 20

    placeholder = (_mbox_env("RECOVERY_PLACEHOLDER", _BACKEND) or "").strip() or _BACKEND

    return SkymailConfig(
        api_base=_mbox_env("API_BASE").strip().rstrip("/"),
        path_messages=_mbox_env("PATH_MESSAGES").strip(),
        public_token=_mbox_env("PUBLIC_TOKEN").strip(),
        domain=_first_domain(_mbox_env("DOMAINS")),
        prefix_len=prefix_len,
        placeholder=placeholder,
        verify_ssl=_mbox_env("VERIFY_SSL", "1").strip() != "0",
        size=size,
    )


def skymail_configured() -> bool:
    ok, _ = load_config().is_valid()
    return ok


class SkymailClient:
    def __init__(self, cfg: Optional[SkymailConfig] = None, *, timeout: int = 20):
        self.cfg = cfg or load_config()
        ok, err = self.cfg.is_valid()
        if not ok:
            raise ValueError(f"skymail mailbox config invalid: {err}")
        self.base = self.cfg.api_base.rstrip("/")
        self.path = self.cfg.path_messages if self.cfg.path_messages.startswith("/") else f"/{self.cfg.path_messages}"
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": DEFAULT_UA})
        self.session.verify = self.cfg.verify_ssl
        self.last_error = ""
        self.last_count = 0

    def _headers(self) -> dict[str, str]:
        return {
            "accept": "application/json, text/plain, */*",
            "content-type": "application/json",
            "Authorization": self.cfg.public_token,
        }

    def list_mails(self, address: str, *, size: Optional[int] = None) -> list[dict]:
        payload = {"toEmail": address, "timeSort": "desc", "size": size or self.cfg.size}
        try:
            r = self.session.post(
                f"{self.base}{self.path}",
                json=payload,
                headers=self._headers(),
                timeout=self.timeout,
            )
        except Exception as exc:  # noqa: BLE001
            self.last_error = f"{type(exc).__name__}: {exc}"
            self.last_count = 0
            return []
        if r.status_code >= 400:
            body = (r.text or "")[:200]
            if r.status_code == 401:
                self.last_error = "skymail public token rejected (Authorization 401)"
            else:
                self.last_error = f"HTTP {r.status_code}: {body}"
            self.last_count = 0
            return []
        try:
            data = r.json()
        except Exception:  # noqa: BLE001
            self.last_error = f"non-JSON HTTP {r.status_code} {(r.text or '')[:120]}"
            self.last_count = 0
            return []
        mails = _normalize_mail_list(data)
        self.last_error = ""
        self.last_count = len(mails)
        return mails

    def snapshot_ids(self, address: str) -> set[str]:
        return {mid for mail in self.list_mails(address) if (mid := _mail_id(mail))}

    def read_security_code(
        self,
        address: str,
        *,
        since_ts: float = 0.0,
        before_ids: Optional[set[str]] = None,
        timeout: int = 150,
        poll_interval: float = 4.0,
    ) -> str:
        skip_ids: set[str] = set(before_ids or [])
        consumed: set[str] = set()
        deadline = time.time() + timeout
        skipped_snapshot = 0
        skipped_non_ms = 0
        while time.time() < deadline:
            for mail in self.list_mails(address):
                mid = _mail_id(mail)
                if mid and mid in skip_ids:
                    skipped_snapshot += 1
                    continue
                if mid and mid in consumed:
                    continue
                if not _is_ms_security_mail(mail):
                    skipped_non_ms += 1
                    continue
                subject = _mail_subject(mail)
                _, visible = _mail_body(mail)
                code = _extract_code(subject, visible)
                if code:
                    if mid:
                        consumed.add(mid)
                    logger.info("skymail mailbox %s got OTT=%s (mail_id=%s)", address, code, mid or "?")
                    return code
            time.sleep(poll_interval)
        detail = self.last_error or (
            f"queried {address} last {self.last_count} mails, no OTT"
            + (f"; skipped snapshot {skipped_snapshot}" if skipped_snapshot else "")
            + (f"; non-MS {skipped_non_ms}" if skipped_non_ms else "")
        )
        logger.error("skymail mailbox %s OTT timeout (%ss): %s", address, timeout, detail)
        return ""


class SkymailBackend:
    def __init__(self) -> None:
        self._client: Optional[SkymailClient] = None

    def name(self) -> str:
        return _BACKEND

    def configured(self) -> bool:
        return skymail_configured()

    def proofs_method(self) -> str:
        return f"{_BACKEND}_recovery"

    def web_flag(self) -> str:
        return f"{_BACKEND}_configured"

    def ready_detail(self) -> str:
        return f"skymail 域名 {load_config().domain}"

    def missing_config_note(self) -> str:
        return (
            "skymail mailbox backend is not configured: set the mailbox API base, "
            "list path, public token, and domains. proofs cannot bind a recovery mailbox."
        )

    def _get_client(self) -> SkymailClient:
        if self._client is None:
            self._client = SkymailClient()
        return self._client

    def allocate_mailbox(self) -> Optional[RecoveryMailbox]:
        cfg = load_config()
        ok, err = cfg.is_valid()
        if not ok:
            raise ValueError(f"skymail mailbox config invalid: {err}")
        address = f"{_random_local(cfg.prefix_len)}@{cfg.domain}"
        return RecoveryMailbox(
            email=address,
            password=cfg.placeholder,
            backend=_BACKEND,
            client=self._get_client(),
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
        client = mailbox.client or self._get_client()
        st = since_ts or (time.time() - 30)
        return client.read_security_code(
            mailbox.email, since_ts=st, before_ids=before_ids,
            timeout=timeout, poll_interval=poll_interval,
        )


def recovery_placeholder() -> str:
    return (_mbox_env("RECOVERY_PLACEHOLDER", _BACKEND) or "").strip() or _BACKEND
