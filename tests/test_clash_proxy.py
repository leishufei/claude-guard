import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import clash_proxy


class HotkeyTests(unittest.TestCase):

    def test_shift_s(self):
        key = clash_proxy.parse_hotkey("SHIFT+S")
        self.assertEqual(key["id"], 33554469)
        self.assertEqual(key["windows_modifiers"], 4)
        self.assertEqual(key["virtual_key"], ord("S"))

    def test_ctrl_alt_t(self):
        key = clash_proxy.parse_hotkey("CTRL+ALT+T")
        self.assertEqual(key["windows_modifiers"], 3)
        self.assertEqual(key["virtual_key"], ord("T"))

    def test_cmd_or_ctrl(self):
        key = clash_proxy.parse_hotkey("CMDORCTRL+1")
        self.assertEqual(key["windows_modifiers"], 2)

    def test_invalid(self):
        for value in ("SHIFT+", "SHIFT+SS", "FOO+S"):
            with self.subTest(value=value):
                with self.assertRaises(RuntimeError):
                    clash_proxy.parse_hotkey(value)


class ConfigParserTests(unittest.TestCase):

    def test_verge_config(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "verge.yaml"
            path.write_text(
                "enable_tun_mode: true\n"
                "enable_system_proxy: false\n"
                "hotkeys:\n"
                "- toggle_system_proxy,SHIFT+S\n"
                "- toggle_tun_mode,SHIFT+V\n"
                "enable_global_hotkey: true\n"
                "other:\n"
                "  enable_tun_mode: false\n",
                encoding="utf-8")
            settings = clash_proxy.VergeHotkeySettings(str(path))
            config = settings._read_config()
            self.assertEqual(config["enable_tun_mode"], "true")
            self.assertEqual(config["enable_system_proxy"], "false")
            self.assertEqual(config["toggle_system_proxy"], "SHIFT+S")
            self.assertEqual(config["toggle_tun_mode"], "SHIFT+V")
            self.assertTrue(clash_proxy._flag(
                config, "enable_tun_mode", False))

    def test_flag_invalid(self):
        with self.assertRaises(RuntimeError):
            clash_proxy._flag({"enable_tun_mode": "yes"},
                              "enable_tun_mode", False)

    def test_clash_yaml_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "clash-verge.yaml"
            path.write_text(
                "external-controller-pipe: '\\\\.\\pipe\\verge-test'\n"
                "secret: 'a#b''c'\n"
                "external-controller: ''\n",
                encoding="utf-8")
            values = clash_proxy.read_settings(str(path))
            self.assertEqual(values["external-controller-pipe"],
                             "\\\\.\\pipe\\verge-test")
            self.assertEqual(values["secret"], "a#b'c")


class ResponseTests(unittest.TestCase):

    def test_chunked_response(self):
        body = (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n"
                b"5\r\nhello\r\n6\r\n world\r\n0\r\n\r\n")
        self.assertEqual(clash_proxy._parse_response(body), b"hello world")

    def test_content_length_response(self):
        body = (b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}")
        self.assertEqual(clash_proxy._parse_response(body), b"{}")

    def test_non_success_response(self):
        with self.assertRaises(ValueError):
            clash_proxy._parse_response(
                b"HTTP/1.1 500 Error\r\nContent-Length: 0\r\n\r\n")

    def test_address_must_be_loopback(self):
        with self.assertRaises(RuntimeError):
            clash_proxy.LocalClashApi(address="http://example.com:9090/")
        with self.assertRaises(RuntimeError):
            clash_proxy.LocalClashApi(address="http://127.0.0.1:9090/path")
        clash_proxy.LocalClashApi(address="http://127.0.0.1:9090/")

    def test_read_proxy_server_parses_yaml_node(self):
        import tempfile
        from pathlib import Path

        yaml_text = (
            "proxies:\n"
            "  - {name: StaticNode, type: socks5, server: 93.184.216.34, port: 1080}\n"
            "- name: 'Unindented Static'\n"
            "  type: socks5\n"
            "  server: 1.1.1.1\n"
            "  - name: 'US Static'\n"
            "    type: http\n"
            '    server: "8.8.8.8"\n'
            "    port: 8080\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            cfg = Path(directory) / "clash-verge.yaml"
            cfg.write_text(yaml_text, encoding="utf-8")
            self.assertEqual(
                clash_proxy.read_proxy_server("StaticNode", str(cfg)),
                "93.184.216.34",
            )
            self.assertEqual(
                clash_proxy.read_proxy_server("Unindented Static", str(cfg)),
                "1.1.1.1",
            )
            self.assertEqual(
                clash_proxy.read_proxy_server("US Static", str(cfg)),
                "8.8.8.8",
            )
            self.assertEqual(clash_proxy.read_proxy_server("Missing", str(cfg)), "")

    def test_target_node_and_list_global_nodes(self):
        class FakeApi:
            def request(self, method, path):
                if method == "GET" and path == "/proxies":
                    return {
                        "proxies": {
                            "DIRECT": {"type": "Direct"},
                            "GLOBAL": {
                                "type": "Selector",
                                "all": ["DIRECT", "StaticNode", "US Static"],
                            },
                            "StaticNode": {"type": "Socks5"},
                            "US Static": {"type": "Shadowsocks"},
                        }
                    }
                return {}

        switcher = clash_proxy.ClashProxySwitch(
            connect=lambda: FakeApi(),
            target_node="US Static",
        )
        self.assertEqual(switcher.get_target_node(), "US Static")
        self.assertEqual(switcher.list_global_nodes(), ["StaticNode", "US Static"])

    def test_verify_usa_active_reads_configs_once(self):
        calls = []

        class FakeApi:
            def request(self, method, path):
                calls.append((method, path))
                if path == "/configs":
                    return {"mode": "global", "tun": {"enable": True}}
                if path == "/proxies/GLOBAL":
                    return {"now": "StaticNode"}
                return {}

        class FakeClient:
            def read(self):
                return clash_proxy.VergeProxyState(
                    system_proxy=False, tun=True,
                    windows_proxy=False, windows_pac=False)

        switcher = clash_proxy.ClashProxySwitch(
            connect=lambda: FakeApi(),
            connect_client=lambda: FakeClient(),
            target_node="StaticNode",
        )
        ok, reason = switcher.verify_usa_active()
        self.assertTrue(ok)
        self.assertIn("StaticNode", reason)
        self.assertEqual(calls, [("GET", "/configs"), ("GET", "/proxies/GLOBAL")])

    def test_missing_target_node_is_rejected_without_hardcoded_fallback(self):
        switcher = clash_proxy.ClashProxySwitch(
            connect=lambda: None,
            connect_client=lambda: None,
        )
        with patch(
                "risk_check.load_settings",
                return_value={"targetNode": "", "staticIpMode": "auto", "staticIp": ""}):
            self.assertEqual(switcher.get_target_node(), "")
            with self.assertRaises(RuntimeError):
                switcher.prepare_usa()
            ok, reason = switcher.verify_usa_active()
            self.assertFalse(ok)
            self.assertIn("未配置", reason)

    def test_prepare_usa_reports_specific_state_mismatch(self):
        cases = [
            (
                "system_proxy_verge_on_windows_off",
                True,
                False,
                False,
                False,
                "系统代理：Verge 开启 / Windows 关闭",
                ("TUN：",),
            ),
            (
                "system_proxy_verge_off_windows_on",
                False,
                True,
                True,
                True,
                "系统代理：Verge 关闭 / Windows 开启",
                ("TUN：",),
            ),
            (
                "tun_verge_on_core_off",
                False,
                False,
                True,
                False,
                "TUN：Verge 开启 / 内核 关闭",
                ("系统代理：",),
            ),
            (
                "both_mismatched",
                True,
                False,
                False,
                True,
                "系统代理：Verge 开启 / Windows 关闭；TUN：Verge 关闭 / 内核 开启",
                (),
            ),
        ]
        for label, sys_proxy, win_proxy, verge_tun, core_tun, expected, excluded in cases:
            with self.subTest(label=label):
                class FakeApi:
                    def request(self, method, path):
                        if path == "/configs":
                            return {"mode": "rule", "tun": {"enable": core_tun}}
                        return {}

                class FakeClient:
                    def read(self):
                        return clash_proxy.VergeProxyState(
                            system_proxy=sys_proxy,
                            tun=verge_tun,
                            windows_proxy=win_proxy,
                            windows_pac=False,
                        )

                switcher = clash_proxy.ClashProxySwitch(
                    connect=lambda: FakeApi(),
                    connect_client=lambda: FakeClient(),
                    target_node="StaticNode",
                )
                with self.assertRaises(RuntimeError) as ctx:
                    switcher.prepare_usa()
                message = str(ctx.exception)
                self.assertIn(expected, message)
                for absent in excluded:
                    self.assertNotIn(absent, message)

    def test_apply_china_disables_tun_and_system_proxy_and_sets_rule_mode(self):
        cases = [
            ("from_usa_global_tun", "global", True, False, False),
            ("from_rule_system_proxy_on", "rule", False, True, False),
            ("tun_off_reenables_system_proxy", "global", True, False, True),
        ]
        for label, init_mode, init_tun, init_sys, tun_off_enables_sys in cases:
            with self.subTest(label=label):
                state = {
                    "mode": init_mode,
                    "core_tun": init_tun,
                    "verge_tun": init_tun,
                    "system_proxy": init_sys,
                    "windows_proxy": init_sys,
                    "calls": [],
                }

                class FakeApi:
                    def request(self, method, path, body=None):
                        if method == "GET" and path == "/configs":
                            return {"mode": state["mode"], "tun": {"enable": state["core_tun"]}}
                        if method == "PATCH" and path == "/configs":
                            state["mode"] = body["mode"]
                            state["calls"].append(("mode", body["mode"]))
                            return {}
                        if method == "GET" and path == "/proxies":
                            return {"proxies": {"GLOBAL": {"now": "USNode"}}}
                        return {}

                class FakeClient:
                    def read(self):
                        return clash_proxy.VergeProxyState(
                            system_proxy=state["system_proxy"],
                            tun=state["verge_tun"],
                            windows_proxy=state["windows_proxy"],
                            windows_pac=False,
                        )

                    def validate(self):
                        pass

                    def set_tun(self, enabled):
                        state["verge_tun"] = enabled
                        state["core_tun"] = enabled
                        if not enabled and tun_off_enables_sys:
                            state["system_proxy"] = True
                            state["windows_proxy"] = True
                        state["calls"].append(("tun", enabled))

                    def set_system_proxy(self, enabled):
                        state["system_proxy"] = enabled
                        state["windows_proxy"] = enabled
                        state["calls"].append(("system_proxy", enabled))

                switcher = clash_proxy.ClashProxySwitch(
                    connect=lambda: FakeApi(),
                    connect_client=lambda: FakeClient(),
                    target_node="USNode",
                )
                snapshot = switcher.prepare_china()
                switcher.apply_china(snapshot)
                self.assertEqual(state["mode"], "rule")
                self.assertFalse(state["core_tun"])
                self.assertFalse(state["verge_tun"])
                self.assertFalse(state["system_proxy"])
                self.assertFalse(state["windows_proxy"])
                self.assertNotIn(("system_proxy", True), state["calls"])

    def test_find_hotkey_window_allows_any_version_when_required_components_exist(self):
        exe = r"E:\Clash Verge\clash-verge.exe"
        for version in ("2.5.10", "2.6.0", "3.1.0", ""):
            with self.subTest(version=version):
                with (
                    unittest.mock.patch("clash_proxy._installed_executable", return_value=(exe, version)),
                    unittest.mock.patch("clash_proxy.win32util.current_sid", return_value="S-1-5-21-1"),
                    unittest.mock.patch("clash_proxy.win32util.current_session_id", return_value=1),
                    unittest.mock.patch("clash_proxy.win32util.enum_top_level_windows", return_value=[(101, 2001)]),
                    unittest.mock.patch("clash_proxy.win32util.window_class_name", return_value="global_hotkey_app"),
                    unittest.mock.patch("clash_proxy.win32util.process_session_id", return_value=1),
                    unittest.mock.patch("clash_proxy.win32util.process_sid", return_value="S-1-5-21-1"),
                    unittest.mock.patch("clash_proxy.win32util.process_image_path", return_value=exe),
                ):
                    self.assertEqual(clash_proxy._find_hotkey_window(), 101)

    def test_find_hotkey_window_requires_unique_matching_window(self):
        exe = r"E:\Clash Verge\clash-verge.exe"
        for windows in ([], [(101, 2001), (102, 2002)]):
            with self.subTest(count=len(windows)):
                with (
                    unittest.mock.patch("clash_proxy._installed_executable", return_value=(exe, "2.6.0")),
                    unittest.mock.patch("clash_proxy.win32util.current_sid", return_value="S-1-5-21-1"),
                    unittest.mock.patch("clash_proxy.win32util.current_session_id", return_value=1),
                    unittest.mock.patch("clash_proxy.win32util.enum_top_level_windows", return_value=windows),
                    unittest.mock.patch("clash_proxy.win32util.window_class_name", return_value="global_hotkey_app"),
                    unittest.mock.patch("clash_proxy.win32util.process_session_id", return_value=1),
                    unittest.mock.patch("clash_proxy.win32util.process_sid", return_value="S-1-5-21-1"),
                    unittest.mock.patch("clash_proxy.win32util.process_image_path", return_value=exe),
                ):
                    with self.assertRaises(RuntimeError):
                        clash_proxy._find_hotkey_window()


if __name__ == "__main__":
    unittest.main()
