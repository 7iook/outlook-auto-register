#!/usr/bin/env python3
"""proxy_provider SSOT / 厂商模板 / 空位注入（不打 live 网关）。"""
from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

_CLEAN_KEYS = (
    "PROXY_PROVIDER",
    "HTTP_PROXY",
    "HTTP_PROXY_POOL",
    "BRIGHT_CUSTOMER_ID",
    "BRIGHT_ZONE",
    "BRIGHT_ZONE_PASSWORD",
    "BRIGHT_HOST",
    "BRIGHT_PORT",
    "DATAIMPULSE_LOGIN",
    "DATAIMPULSE_PASSWORD",
    "DATAIMPULSE_HOST",
    "DATAIMPULSE_PORT",
)


def _clean_env(**overrides: str) -> dict[str, str]:
    env = {k: "" for k in _CLEAN_KEYS}
    env.update(overrides)
    return env


def _bright_env(**overrides: str) -> dict[str, str]:
    base = {
        "BRIGHT_CUSTOMER_ID": "cust1",
        "BRIGHT_ZONE": "resi",
        "BRIGHT_ZONE_PASSWORD": "pw1",
    }
    base.update(overrides)
    return _clean_env(**base)


def _di_env(**overrides: str) -> dict[str, str]:
    base = {
        "DATAIMPULSE_LOGIN": "diuser",
        "DATAIMPULSE_PASSWORD": "dipass",
    }
    base.update(overrides)
    return _clean_env(**base)


class _NoDb(unittest.TestCase):
    def setUp(self) -> None:
        self._db_patch = patch("outlook_api_reg.proxy_provider._db_setting", return_value="")
        self._db_patch.start()

    def tearDown(self) -> None:
        self._db_patch.stop()


class ProxyProviderSSOTTests(_NoDb):
    def test_explicit_provider_wins_over_derived_credentials(self):
        with patch.dict(os.environ, _bright_env(PROXY_PROVIDER="dataimpulse"), clear=False):
            from outlook_api_reg.proxy_provider import proxy_provider

            self.assertEqual(proxy_provider(), "dataimpulse")

    def test_explicit_empty_falls_through_to_bright_creds(self):
        with patch.dict(os.environ, _bright_env(PROXY_PROVIDER=""), clear=False):
            from outlook_api_reg.proxy_provider import proxy_provider

            self.assertEqual(proxy_provider(), "bright")

    def test_unset_derives_bright_then_dataimpulse_then_raw(self):
        with patch.dict(os.environ, _bright_env(), clear=False):
            from outlook_api_reg.proxy_provider import proxy_provider

            self.assertEqual(proxy_provider(), "bright")
        with patch.dict(os.environ, _di_env(), clear=False):
            from outlook_api_reg.proxy_provider import proxy_provider

            self.assertEqual(proxy_provider(), "dataimpulse")
        with patch.dict(os.environ, _clean_env(), clear=False):
            from outlook_api_reg.proxy_provider import proxy_provider

            self.assertEqual(proxy_provider(), "raw")

    def test_unknown_provider_stays_unknown(self):
        with patch.dict(os.environ, _clean_env(PROXY_PROVIDER="kookeey"), clear=False):
            from outlook_api_reg.proxy_provider import get_proxy_provider, proxy_provider

            self.assertEqual(proxy_provider(), "kookeey")
            p = get_proxy_provider()
            self.assertEqual(p.name(), "kookeey")
            self.assertFalse(p.configured())


class BrightTemplateTests(_NoDb):
    def test_bright_template_session_slot_roundtrip(self):
        with patch.dict(os.environ, _bright_env(), clear=False):
            from outlook_api_reg.proxy_provider import get_proxy_provider
            from outlook_api_reg.proxy_utils import expand_proxy_unique, infer_country_from_template, parse_proxy

            p = get_proxy_provider()
            self.assertEqual(p.name(), "bright")
            self.assertTrue(p.configured())
            tmpl = p.build_template("US")
            self.assertIn("brd.superproxy.io:44445:", tmpl)
            self.assertIn("brd-customer-cust1-zone-resi-country-us-session-{sid}", tmpl)
            self.assertTrue(tmpl.endswith(":pw1"))
            self.assertEqual(infer_country_from_template(tmpl), "US")
            expanded = expand_proxy_unique(tmpl, 2)
            self.assertEqual(len(expanded), 2)
            self.assertNotEqual(expanded[0], expanded[1])
            cfg = parse_proxy(expanded[0])
            assert cfg is not None
            self.assertEqual(cfg.host, "brd.superproxy.io")
            self.assertEqual(cfg.port, 44445)
            self.assertIn("-session-", cfg.username or "")
            self.assertNotIn("-", (cfg.username or "").split("-session-")[-1])
            self.assertEqual(cfg.password, "pw1")

    def test_bright_strips_customer_prefix_and_omits_session_when_not_sticky(self):
        with patch.dict(os.environ, _bright_env(BRIGHT_CUSTOMER_ID="brd-customer-cust1"), clear=False):
            from outlook_api_reg.proxy_provider import get_proxy_provider

            tmpl = get_proxy_provider().build_template("US", sticky=False)
            self.assertIn("brd-customer-cust1-zone-resi-country-us:", tmpl)
            self.assertNotIn("session", tmpl)


class DataImpulseTemplateTests(_NoDb):
    def test_dataimpulse_template_sessid_roundtrip_country_not_inferred(self):
        with patch.dict(os.environ, _di_env(), clear=False):
            from outlook_api_reg.proxy_provider import get_proxy_provider
            from outlook_api_reg.proxy_utils import expand_proxy_unique, infer_country_from_template, parse_proxy

            p = get_proxy_provider()
            self.assertEqual(p.name(), "dataimpulse")
            tmpl = p.build_template("US")
            self.assertTrue(tmpl.startswith("gw.dataimpulse.com:823:"))
            self.assertIn("diuser__cr.us;sessid.{sid}", tmpl)
            self.assertEqual(infer_country_from_template(tmpl), "")
            cfg = parse_proxy(expand_proxy_unique(tmpl, 1)[0])
            assert cfg is not None
            self.assertEqual(cfg.host, "gw.dataimpulse.com")
            self.assertEqual(cfg.port, 823)
            self.assertIn("sessid.", cfg.username or "")
            self.assertNotIn("city.", cfg.username or "")
            self.assertEqual(cfg.password, "dipass")


class VacantHookTests(_NoDb):
    def test_vacant_does_not_write_http_proxy(self):
        with patch.dict(os.environ, _bright_env(), clear=False):
            os.environ.pop("HTTP_PROXY", None)
            from outlook_api_reg.proxy_provider import vacant_session_template

            tmpl = vacant_session_template(country="US")
            self.assertTrue(tmpl)
            self.assertIn("{sid}", tmpl)
            self.assertFalse((os.environ.get("HTTP_PROXY") or "").strip())

    def test_explicit_raw_skips_vendor_even_if_creds_present(self):
        with patch.dict(os.environ, _bright_env(PROXY_PROVIDER="raw"), clear=False):
            from outlook_api_reg.proxy_provider import vacant_session_template

            self.assertIsNone(vacant_session_template(country="US"))

    def test_hand_rolled_explicit_skips_vendor(self):
        with patch.dict(os.environ, _bright_env(), clear=False):
            from outlook_api_reg.proxy_provider import vacant_session_template

            self.assertIsNone(
                vacant_session_template(country="US", explicit="host:1:u:p"),
            )

    def test_existing_http_proxy_skips_vendor(self):
        with patch.dict(os.environ, _bright_env(HTTP_PROXY="http://u:p@h:1"), clear=False):
            from outlook_api_reg.proxy_provider import vacant_session_template

            self.assertIsNone(vacant_session_template(country="US"))


if __name__ == "__main__":
    unittest.main()
