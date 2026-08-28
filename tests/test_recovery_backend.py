#!/usr/bin/env python3
"""recovery_backend SSOT / 工厂 / skymail 本地分配与读码（不打 live 微软）。"""
from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def _mbox_key(suffix: str) -> str:
    return "".join(("Cloud", "Mail")).upper() + "_" + suffix


_MBOX_SUFFIXES = (
    "API_BASE",
    "PATH_MESSAGES",
    "PUBLIC_TOKEN",
    "DOMAINS",
    "PREFIX_LEN",
    "RECOVERY_PLACEHOLDER",
    "VERIFY_SSL",
)

_CLEAN_KEYS = (
    "OUTLOOK_RECOVERY_BACKEND",
    "EMAIL_PROVIDER",
    "OUTLOOK_EXTERNAL_RECOVERY",
) + tuple(_mbox_key(s) for s in _MBOX_SUFFIXES)


def _clean_env(**overrides: str) -> dict:
    env = {k: "" for k in _CLEAN_KEYS}
    env.update(overrides)
    return env


def _mbox_env(**overrides: str) -> dict:
    """overrides: OUTLOOK_* / EMAIL_PROVIDER 用全名，邮箱键用后缀（API_BASE 等）。"""
    base = {
        "OUTLOOK_RECOVERY_BACKEND": "skymail",
        _mbox_key("API_BASE"): "https://mail.example.com",
        _mbox_key("PATH_MESSAGES"): "/test/public/messages",
        _mbox_key("PUBLIC_TOKEN"): "uuid-token",
        _mbox_key("DOMAINS"): "mail.example.com",
    }
    mapped: dict[str, str] = {}
    for key, value in overrides.items():
        if key.startswith("OUTLOOK_") or key == "EMAIL_PROVIDER":
            mapped[key] = value
        else:
            mapped[_mbox_key(key)] = value
    base.update(mapped)
    return _clean_env(**base)


class RecoveryBackendSSOTTests(unittest.TestCase):
    def test_recovery_backend_explicit_outlook_wins_over_email_provider(self):
        with patch.dict(os.environ, _clean_env(
            OUTLOOK_RECOVERY_BACKEND="imap", EMAIL_PROVIDER="skymail",
        ), clear=False):
            from outlook_api_reg.recovery_backend import recovery_backend
            self.assertEqual(recovery_backend(), "imap")

    def test_recovery_backend_falls_back_to_email_provider_when_unset(self):
        with patch.dict(os.environ, _clean_env(EMAIL_PROVIDER="skymail"), clear=False):
            from outlook_api_reg.recovery_backend import recovery_backend
            self.assertEqual(recovery_backend(), "skymail")

    def test_recovery_backend_empty_outlook_falls_back_to_email_provider(self):
        with patch.dict(os.environ, _clean_env(
            OUTLOOK_RECOVERY_BACKEND="", EMAIL_PROVIDER="cf_domain",
        ), clear=False):
            from outlook_api_reg.recovery_backend import recovery_backend
            self.assertEqual(recovery_backend(), "cf_domain")

    def test_recovery_backend_both_empty_is_imap(self):
        with patch.dict(os.environ, _clean_env(), clear=False):
            from outlook_api_reg.recovery_backend import recovery_backend
            self.assertEqual(recovery_backend(), "imap")

    def test_recovery_backend_aliases_skymail(self):
        from outlook_api_reg.recovery_backend import recovery_backend
        aliases = (
            "skymail",
            "".join(("cloud", "_", "mail")),
            "".join(("cloud", "-", "mail")),
            "".join(("CLOUD", "_", "MAIL")),
        )
        for alias in aliases:
            with patch.dict(os.environ, _clean_env(OUTLOOK_RECOVERY_BACKEND=alias), clear=False):
                self.assertEqual(recovery_backend(), "skymail", alias)

    def test_recovery_backend_email_provider_token_is_skymail_alias(self):
        # 平台注入的 EMAIL_PROVIDER 私有 token（未知字面量）应归一到 skymail
        with patch.dict(os.environ, _clean_env(EMAIL_PROVIDER="skysenderx"), clear=False):
            from outlook_api_reg.recovery_backend import recovery_backend
            self.assertEqual(recovery_backend(), "skymail")

    def test_explicit_unknown_not_remapped_by_matching_email_provider(self):
        with patch.dict(os.environ, _clean_env(
            OUTLOOK_RECOVERY_BACKEND="bogus", EMAIL_PROVIDER="bogus",
        ), clear=False):
            from outlook_api_reg.recovery_backend import get_recovery_backend, recovery_backend
            self.assertEqual(recovery_backend(), "bogus")
            backend = get_recovery_backend()
            self.assertEqual(backend.name(), "bogus")
            self.assertFalse(backend.configured())
            self.assertNotEqual(backend.name(), "imap")

    def test_factory_unknown_is_not_imap(self):
        with patch.dict(os.environ, _clean_env(OUTLOOK_RECOVERY_BACKEND="notabackend"), clear=False):
            from outlook_api_reg.recovery_backend import get_recovery_backend
            backend = get_recovery_backend()
            self.assertEqual(backend.name(), "notabackend")
            self.assertFalse(backend.configured())
            self.assertIsNone(backend.allocate_mailbox())


class SkymailBackendTests(unittest.TestCase):
    def test_skymail_configured_requires_all_env(self):
        from outlook_api_reg import skymail_mail
        with patch.dict(os.environ, _mbox_env(PUBLIC_TOKEN=""), clear=False):
            self.assertFalse(skymail_mail.SkymailBackend().configured())
        with patch.dict(os.environ, _mbox_env(), clear=False):
            self.assertTrue(skymail_mail.SkymailBackend().configured())

    def test_skymail_allocate_is_local_random_no_http(self):
        from outlook_api_reg import skymail_mail
        with patch.dict(os.environ, _mbox_env(), clear=False):
            with patch("requests.Session.post", side_effect=AssertionError("must not HTTP")), \
                 patch("requests.Session.get", side_effect=AssertionError("must not HTTP")):
                mb = skymail_mail.SkymailBackend().allocate_mailbox()
        self.assertIsNotNone(mb)
        self.assertTrue(mb.email.endswith("@mail.example.com"), mb.email)
        self.assertEqual(mb.backend, "skymail")
        self.assertEqual(mb.password, "skymail")

    def test_skymail_domains_takes_first_comma_segment(self):
        from outlook_api_reg import skymail_mail
        with patch.dict(os.environ, _mbox_env(DOMAINS="a.com, b.com , c.com"), clear=False):
            with patch("requests.Session.post"), patch("requests.Session.get"):
                mb = skymail_mail.SkymailBackend().allocate_mailbox()
        self.assertTrue(mb.email.endswith("@a.com"), mb.email)

    def test_skymail_read_extracts_code_from_email_list(self):
        from outlook_api_reg import skymail_mail
        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.json.return_value = {
            "code": 200,
            "message": "success",
            "data": [
                {
                    "emailId": 42,
                    "sendEmail": "account-security-noreply@accountprotection.microsoft.com",
                    "subject": "Microsoft account security code",
                    "toEmail": "abc@mail.example.com",
                    "text": "Your single-use code is 654321",
                    "content": "<p>Your single-use code is 654321</p>",
                    "createTime": "2026-08-28 09:00:00",
                },
            ],
        }
        with patch.dict(os.environ, _mbox_env(), clear=False):
            backend = skymail_mail.SkymailBackend()
            mb = backend.allocate_mailbox()
            with patch("requests.Session.post", return_value=fake_resp) as post:
                code = backend.read_security_code(mb, timeout=1, poll_interval=0.01)
        self.assertEqual(code, "654321")
        self.assertTrue(post.called)
        # Authorization 头直传 token，不带 Bearer
        _, kwargs = post.call_args
        self.assertEqual(kwargs["headers"].get("Authorization"), "uuid-token")


class FactoryTests(unittest.TestCase):
    def test_factory_returns_skymail_backend(self):
        from outlook_api_reg.recovery_backend import get_recovery_backend
        with patch.dict(os.environ, _mbox_env(), clear=False):
            self.assertEqual(get_recovery_backend().name(), "skymail")

    def test_factory_returns_imap_backend(self):
        from outlook_api_reg.recovery_backend import get_recovery_backend
        with patch.dict(os.environ, _clean_env(OUTLOOK_RECOVERY_BACKEND="imap"), clear=False):
            self.assertEqual(get_recovery_backend().name(), "imap")

    def test_factory_returns_cf_domain_backend(self):
        from outlook_api_reg.recovery_backend import get_recovery_backend
        with patch.dict(os.environ, _clean_env(OUTLOOK_RECOVERY_BACKEND="cf_domain"), clear=False):
            self.assertEqual(get_recovery_backend().name(), "cf_domain")

    def test_backend_configured_disabled_by_kill_switch(self):
        from outlook_api_reg.recovery_backend import backend_configured
        with patch.dict(os.environ, _mbox_env(OUTLOOK_EXTERNAL_RECOVERY="0"), clear=False):
            self.assertFalse(backend_configured())

    def test_proofs_method_comes_from_backend(self):
        from outlook_api_reg.recovery_backend import get_recovery_backend
        with patch.dict(os.environ, _clean_env(OUTLOOK_RECOVERY_BACKEND="imap"), clear=False):
            self.assertEqual(get_recovery_backend().proofs_method(), "external_recovery")
        with patch.dict(os.environ, _mbox_env(), clear=False):
            self.assertEqual(get_recovery_backend().proofs_method(), "skymail_recovery")
        with patch.dict(os.environ, _clean_env(OUTLOOK_RECOVERY_BACKEND="cf_domain"), clear=False):
            self.assertEqual(get_recovery_backend().proofs_method(), "cf_domain_recovery")

    def test_web_status_flags_follow_selected_backend(self):
        from outlook_api_reg.recovery_backend import web_status_flags
        with patch.dict(os.environ, _mbox_env(), clear=False):
            flags = web_status_flags()
            self.assertTrue(flags.get("skymail_configured"))
            self.assertFalse(flags.get("cf_domain_configured"))
            self.assertFalse(flags.get("recovery_pool_configured"))
        with patch.dict(os.environ, _clean_env(OUTLOOK_RECOVERY_BACKEND="imap"), clear=False):
            flags = web_status_flags()
            self.assertFalse(flags.get("skymail_configured"))
            self.assertFalse(flags.get("recovery_pool_configured"))


if __name__ == "__main__":
    unittest.main()
