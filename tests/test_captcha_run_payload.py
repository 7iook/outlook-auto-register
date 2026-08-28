#!/usr/bin/env python3
"""captcha.run PxCaptcha2 建任务体：四个代理字段必须是字符串（接口 400 实测）。"""
from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


class CaptchaRunPayloadTests(unittest.TestCase):
    def test_direct_emits_empty_string_proxy_fields(self):
        from outlook_api_reg.captcha import build_captcha_run_payload_official

        payload = build_captcha_run_payload_official({"country": "US", "user_agent": "Win"})
        for key in ("host", "port", "login", "password"):
            self.assertIn(key, payload)
            self.assertIsInstance(payload[key], str)
        self.assertEqual(payload["host"], "")
        self.assertEqual(payload["port"], "")

    def test_real_proxy_port_is_string_not_int(self):
        from outlook_api_reg.captcha import build_captcha_run_payload_official

        payload = build_captcha_run_payload_official({
            "country": "US",
            "user_agent": "Win",
            "proxy": "http://user:pass@1.2.3.4:6000",
        })
        self.assertEqual(payload["host"], "1.2.3.4")
        self.assertEqual(payload["port"], "6000")
        self.assertIsInstance(payload["port"], str)
        self.assertEqual(payload["login"], "user")
        self.assertEqual(payload["password"], "pass")


if __name__ == "__main__":
    unittest.main()
