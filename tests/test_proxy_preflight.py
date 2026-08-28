#!/usr/bin/env python3
"""preflight 不以 Google 为唯一探针；微软域 403 要单独说清。"""
from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def _resp(status: int, payload: dict | None = None, text: str = "") -> MagicMock:
    r = MagicMock()
    r.status_code = status
    r.text = text
    r.json.return_value = payload or {}
    return r


class PreflightProxyTests(unittest.TestCase):
    def test_ipify_success_then_login_ok(self):
        from outlook_api_reg.proxy_utils import preflight_proxy

        with patch("requests.get", side_effect=[
            _resp(200, {"ip": "1.2.3.4"}),
            _resp(200, text="ok"),
        ]) as get:
            ok, msg = preflight_proxy("http://u:p@brd.superproxy.io:44445")
        self.assertTrue(ok)
        self.assertIn("1.2.3.4", msg)
        self.assertIn("login.live.com", msg)
        self.assertNotIn("google.com", get.call_args_list[0].args[0])

    def test_alive_but_bright_forbids_login_live(self):
        from requests.exceptions import ProxyError
        from outlook_api_reg.proxy_utils import preflight_proxy

        err = ProxyError("Unable to connect to proxy", OSError("Tunnel connection failed: 403 Forbidden"))
        with patch("requests.get", side_effect=[_resp(200, {"ip": "8.8.8.8"}), err]):
            ok, msg = preflight_proxy("host.example:44445:user:pass")
        self.assertFalse(ok)
        self.assertIn("禁止 CONNECT login.live.com", msg)
        self.assertIn("8.8.8.8", msg)


if __name__ == "__main__":
    unittest.main()
