"""Dry-run walkthrough of every user flow against a simulated Windows machine.

The real controller, workflow, region service, Clash switch, risk checks,
protected session, runtime guard and proxy gateway run unchanged. Only the
lowest system boundaries are simulated (tzutil/registry/Edge files, Clash
REST + Verge hotkeys, netsh, process list, HTTP egress), so nothing on the
host is touched and each scenario can assert the exact end state.
"""

import contextlib
import json
import os
import sys
import tempfile
import threading
import time
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

import claude_desktop
import claude_tool
import clash_proxy
import network_isolation
import protected_session
import region_core
import risk_check
import target_region
import win32util
from region_core import BrowserSnapshot, PolicyValue, RegionService
from edge_lifecycle import BrowserSession


HOME_IP = "36.110.12.34"          # China broadband (direct route)
JP_NODE = "🇯🇵 日本 东京 01 | IPLC"
US_NODE = "🇺🇸 美国 纽约 02"
SG_NODE = "新加坡 SG 03"
HK_NODE = "🇭🇰 香港 01"
MISLABELED = "🇺🇸 美国 05"
PLAIN_NODE = "IEPL 专线 01"


class Exit:
    def __init__(self, ip, code, country, city, zone, trust=93,
                 residential=True, asn=2516, org="KDDI CORPORATION"):
        self.ip = ip
        self.code = code
        self.country = country
        self.city = city
        self.zone = zone
        self.trust = trust
        self.residential = residential
        self.asn = asn
        self.org = org


EXITS = {
    JP_NODE: Exit("106.72.33.10", "JP", "Japan", "Tokyo", "Asia/Tokyo"),
    US_NODE: Exit("72.229.28.185", "US", "United States", "New York",
                  "America/New_York", asn=12271, org="Charter"),
    SG_NODE: Exit("103.252.118.9", "SG", "Singapore", "Singapore",
                  "Asia/Singapore", residential=False, org="DigitalOcean"),
    HK_NODE: Exit("103.97.2.20", "HK", "Hong Kong", "Hong Kong",
                  "Asia/Hong_Kong"),
    MISLABELED: Exit("103.97.2.21", "HK", "Hong Kong", "Hong Kong",
                     "Asia/Hong_Kong"),
    PLAIN_NODE: Exit("51.15.20.30", "FR", "France", "Paris", "Europe/Paris",
                     asn=12876, org="Scaleway"),
    "🇭🇰 香港 自动选择": Exit("103.97.2.22", "HK", "Hong Kong", "Hong Kong",
                          "Asia/Hong_Kong"),
}


class FakeProc:
    def __init__(self, world, pid, name, main=True):
        self.world = world
        self.pid = pid
        self._name = name
        self.main = main

    def name(self):
        return self._name

    def terminate(self):
        self.world.end_process(self, "terminate")

    def kill(self):
        self.world.end_process(self, "kill")


class World:
    """Everything the app would read or change on the user's PC."""

    def __init__(self):
        self.lock = threading.RLock()
        self.tz = "China Standard Time"
        self.user_policy = "zh-CN,zh"
        self.machine_policy = None
        self.browser_langs = "zh-CN,zh"
        self.browser_selected = "zh-CN,zh"
        self.edge_running = True
        self.clash_mode = "rule"
        self.core_tun = False
        self.verge_tun = False
        self.system_proxy = False
        self.windows_proxy = False
        self.global_now = "🇭🇰 香港 自动选择"
        self.node_types = {name: "Shadowsocks" for name in EXITS}
        self.node_types["DIRECT"] = "Direct"
        self.node_types["自动选择"] = "URLTest"
        self.claude_procs = []
        self.next_pid = 4000
        self.firewall_rules = 0
        self.launch_args = None
        self.geo_down = False
        self.trace_down = False
        self.clash_down = False
        self.fail = {}
        self.log = []
        self.errors = []
        self.confirm_answer = True
        self.confirms = []
        self.isolation_ports = []

    # -- helpers -----------------------------------------------------------
    def record(self, entry):
        with self.lock:
            self.log.append(entry)

    def maybe_fail(self, key):
        error = self.fail.pop(key, None)
        if error is not None:
            raise error

    def exit_for_claude(self):
        if self.trace_down:
            raise OSError("trace unavailable")
        return EXITS[self.global_now]

    def exit_for_china_sites(self):
        if self.clash_mode == "global":
            return EXITS[self.global_now].ip
        return HOME_IP

    def effective_languages(self):
        return self.user_policy or self.browser_langs

    def local_offset(self):
        zones = target_region._WINDOWS_ZONES.get(self.tz, "")
        zone = zones.split()[0] if zones else "UTC"
        offset = datetime.now(ZoneInfo(zone)).utcoffset()
        return int(offset.total_seconds() // 60)

    def spawn_claude(self, args):
        with self.lock:
            self.launch_args = list(args)
            for name, main in (("claude.exe", True), ("claude.exe", False),
                               ("cowork-svc.exe", False)):
                self.next_pid += 1
                self.claude_procs.append(
                    FakeProc(self, self.next_pid, name, main))
        self.record("launch claude")

    def end_process(self, proc, how):
        with self.lock:
            if proc in self.claude_procs:
                self.claude_procs.remove(proc)
                self.record("{} {}".format(how, proc.pid))

    @property
    def claude_running(self):
        return bool(self.claude_procs)

    @property
    def firewall_blocked(self):
        return self.firewall_rules > 0


class FakeRegionSystem:
    def __init__(self, world):
        self.world = world

    def get_timezone_id(self):
        return self.world.tz

    def set_timezone_id(self, identifier):
        self.world.maybe_fail("set_timezone")
        self.world.record("tz " + identifier)
        self.world.tz = identifier

    def is_browser_running(self):
        return self.world.edge_running

    def read_browser(self):
        return BrowserSnapshot(
            "Default", self.world.browser_langs, self.world.browser_selected,
            "Preferences", b"{}", b"{}")

    def write_browser_languages(self, snapshot, languages):
        self.world.maybe_fail("write_browser")
        self.world.record("edge prefs " + languages)
        self.world.browser_langs = languages
        self.world.browser_selected = languages

    def restore_browser(self, snapshot):
        self.world.record("edge prefs restore " + snapshot.languages)
        self.world.browser_langs = snapshot.languages
        self.world.browser_selected = snapshot.selected_languages

    def read_user_policy(self):
        value = self.world.user_policy
        return PolicyValue(value is not None, value,
                           region_core.winreg.REG_SZ if value else 0)

    def read_machine_policy(self):
        value = self.world.machine_policy
        return PolicyValue(value is not None, value, 0)

    def write_user_policy(self, value):
        self.world.maybe_fail("write_policy")
        self.world.record("edge policy " + str(value.value))
        self.world.user_policy = value.value

    def remove_user_policy(self):
        self.world.record("edge policy removed")
        self.world.user_policy = None


class FakeBrowser:
    def __init__(self, world):
        self.world = world

    def close_for_switch(self, progress=None):
        self.world.maybe_fail("close_edge")
        session = BrowserSession(self.world.edge_running, ["Default"])
        if self.world.edge_running:
            self.world.record("edge closed")
            self.world.edge_running = False
        return session

    def restore(self, session):
        if session is not None and session.was_running:
            self.world.record("edge restored")
            self.world.edge_running = True


class FakeClashApi:
    def __init__(self, world):
        self.world = world

    def _group(self):
        names = [name for name in self.world.node_types]
        return {"type": "Selector", "now": self.world.global_now,
                "all": names}

    def request(self, method, path, body=None):
        world = self.world
        if method == "GET" and path == "/configs":
            return {"mode": world.clash_mode, "tun": {"enable": world.core_tun}}
        if method == "PATCH" and path == "/configs":
            world.record("clash mode " + body["mode"])
            world.clash_mode = body["mode"]
            return {}
        if method == "GET" and path == "/proxies":
            proxies = {"GLOBAL": self._group()}
            for name, kind in world.node_types.items():
                entry = {"type": kind}
                if kind in ("URLTest", "Selector"):
                    entry["all"] = []
                proxies[name] = entry
            return {"proxies": proxies}
        if method == "GET" and path == "/proxies/GLOBAL":
            return self._group()
        if method == "PUT" and path == "/proxies/GLOBAL":
            world.record("clash node " + body["name"])
            world.global_now = body["name"]
            return {}
        raise AssertionError("unexpected Clash call {} {}".format(method, path))


class FakeVerge:
    def __init__(self, world):
        self.world = world

    def read(self):
        world = self.world
        return clash_proxy.VergeProxyState(
            system_proxy=world.system_proxy, tun=world.verge_tun,
            windows_proxy=world.windows_proxy, windows_pac=False)

    def validate(self):
        return None

    def set_tun(self, enabled):
        self.world.record("tun {}".format("on" if enabled else "off"))
        self.world.verge_tun = enabled
        self.world.core_tun = enabled

    def set_system_proxy(self, enabled):
        self.world.record("system proxy {}".format("on" if enabled else "off"))
        self.world.system_proxy = enabled
        self.world.windows_proxy = enabled


def make_http(world):
    class FakeHttp:
        def __init__(self, total_timeout=None, proxy_port=None, deadline=None,
                     session_pool=None):
            self.proxy_port = proxy_port

        def get(self, url):
            if url in (risk_check.CLAUDE_TRACE_URL,
                       risk_check.CLOUDFLARE_TRACE_URL):
                exit_ = world.exit_for_claude()
                return "fl=7f\nip={}\nloc={}\nwarp=off\n".format(
                    exit_.ip, exit_.code).encode()
            if url in risk_check.CHINA_URLS:
                return "您的IP地址是：{}".format(
                    world.exit_for_china_sites()).encode()
            if "/api/iprisk/" in url or "/api/geoip/" in url:
                if world.geo_down:
                    raise OSError("geolocation unavailable")
                ip = url.rsplit("/", 1)[-1]
                exit_ = next(e for e in EXITS.values() if e.ip == ip)
                if "/api/iprisk/" in url:
                    return json.dumps({
                        "countryCode": exit_.code, "country": exit_.country,
                        "city": exit_.city, "timezone": exit_.zone,
                        "trust_score": exit_.trust, "asn": exit_.asn,
                        "asOrganization": exit_.org,
                        "isResidential": exit_.residential,
                        "is_vpn": False, "is_proxy": False, "is_tor": False,
                        "is_crawler": False, "is_abuser": False,
                    }).encode()
                return json.dumps({
                    "country": exit_.country, "country_code": exit_.code,
                    "city": exit_.city, "timezone": exit_.zone,
                    "isp": exit_.org,
                }).encode()
            raise OSError("unexpected URL " + url)
    return FakeHttp


class Machine:
    """Install the simulated machine for one scenario."""

    def __init__(self, world):
        self.world = world
        self.stack = contextlib.ExitStack()
        self.mutex = threading.RLock()

    def __enter__(self):
        world = self.world
        stack = self.stack
        tmp = stack.enter_context(tempfile.TemporaryDirectory())
        self.settings_path = os.path.join(tmp, "settings.json")
        p = lambda target, name, value: stack.enter_context(
            mock.patch.object(target, name, value))

        p(risk_check, "SETTINGS_PATH", self.settings_path)
        p(risk_check, "HttpClient", make_http(world))
        p(risk_check, "EXIT_READY_SECONDS", 0.0)
        p(risk_check, "probe_stun", lambda: [world.exit_for_claude().ip])
        p(risk_check, "probe_dns", lambda client, country: (
            ["1.0.0.1"], {"1.0.0.1": {
                "country_code": world.exit_for_claude().code.lower(),
                "isp": "Cloudflare"}}))
        p(risk_check, "read_edge_state", lambda: {
            "languages": world.effective_languages(),
            "selected_languages": world.browser_selected,
            "cookie_enabled": True})
        p(risk_check, "read_windows_timezone", lambda: world.tz)
        p(risk_check, "_local_offset_minutes", world.local_offset)

        p(win32util, "create_mutex", lambda name: name)
        p(win32util, "acquire_mutex",
          lambda handle, timeout=0: self.mutex.acquire(blocking=False))
        p(win32util, "release_mutex", lambda handle: self.mutex.release())
        p(win32util, "close_handle", lambda handle: None)
        p(win32util, "enum_visible_windows", lambda: [
            (proc.pid, proc.pid) for proc in list(world.claude_procs)
            if proc.main])
        p(win32util, "post_close", self._post_close)
        p(win32util, "start_process_with_explorer_token",
          lambda exe, args, directory: world.spawn_claude(args))
        p(win32util, "is_service_running", lambda name: False)
        p(win32util, "process_image_path",
          lambda pid: r"C:\Program Files\Claude\claude.exe")

        p(claude_desktop, "_run_system", self._netsh)
        p(claude_desktop, "list_claude_processes",
          lambda include_children=True: [
              proc for proc in list(world.claude_procs)
              if include_children or proc.main])
        p(claude_desktop, "find_all_claude_binaries",
          lambda: [r"C:\Program Files\Claude\claude.exe"])
        p(claude_desktop, "find_claude_launch_target",
          lambda: (r"C:\Program Files\Claude\claude.exe",
                   r"C:\Program Files\Claude"))
        p(claude_desktop, "inspect_claude_runtime", lambda processes=None: {
            "processes": [], "service_running": False,
            "firewall_blocked": world.firewall_blocked})
        p(claude_desktop, "_refresh_tray_icons", lambda: None)
        p(network_isolation, "ensure_proxy_isolation",
          lambda binaries, port: world.isolation_ports.append(port))
        p(network_isolation, "revoke_proxy_access",
          lambda: world.record("isolation revoked"))

        p(claude_tool, "write_error", lambda error: world.errors.append(
            str(error)) or "error.log")
        p(claude_tool.MainWindow, "confirm",
          lambda window, *args: self._confirm(*args))
        p(QSystemTrayIcon, "showMessage", lambda *args, **kwargs: None)
        return self

    def __exit__(self, *exc):
        try:
            protected_session.stop()
        finally:
            claude_desktop._EMERGENCY_CUTOFF.clear()
            self.stack.close()
        return False

    def _confirm(self, *args):
        title = args[-3]
        self.world.confirms.append(title)
        return self.world.confirm_answer

    def _post_close(self, handle):
        for proc in list(self.world.claude_procs):
            if proc.pid == handle:
                self.world.end_process(proc, "close")
        return True

    def _netsh(self, arguments, timeout=4.0):
        world = self.world
        command = " ".join(arguments)
        ok = types.SimpleNamespace(returncode=0, stdout="", stderr="")
        if arguments[:1] == ["sc.exe"]:
            return ok
        if " show rule " in command:
            if world.firewall_blocked:
                ok.stdout = "规则名称: " + claude_desktop.FIREWALL_RULE_PREFIX
                return ok
            return types.SimpleNamespace(
                returncode=1, stdout="没有与指定标准相匹配的规则。", stderr="")
        if " add rule " in command:
            world.maybe_fail("firewall_add")
            world.firewall_rules += 1
            world.record("firewall block")
            return ok
        if " delete rule " in command:
            if not world.firewall_rules:
                return types.SimpleNamespace(
                    returncode=1, stdout="没有与指定标准相匹配的规则。", stderr="")
            world.firewall_rules = 0
            world.record("firewall allow")
            return ok
        raise AssertionError("unexpected system command " + command)

    def read_settings(self):
        with open(self.settings_path, encoding="utf-8") as file:
            return json.load(file)


class WalkthroughBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.world = World()
        self.machine = Machine(self.world).__enter__()
        self.addCleanup(self.machine.__exit__, None, None, None)
        self.windows = []

    def start_app(self):
        world = self.world
        window = claude_tool.MainWindow()
        def connect():
            if world.clash_down:
                raise RuntimeError("未检测到正在运行的 Clash Verge。")
            return FakeClashApi(world)

        proxy = clash_proxy.ClashProxySwitch(
            connect=connect,
            connect_client=lambda: FakeVerge(world))
        controller = claude_tool.Controller(
            window, service=RegionService(FakeRegionSystem(world)),
            browser=FakeBrowser(world), proxy=proxy)
        controller.timer.stop()
        self.window, self.controller = window, controller
        self.addCleanup(self._close_app, window, controller)
        return window, controller

    def _close_app(self, window, controller):
        controller.timer.stop()
        self.wait_idle()
        window.exit_allowed = True
        window.on_close = None
        window.close()
        window.deleteLater()
        self.app.processEvents()

    def wait_for(self, condition, timeout=20.0, message="condition"):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if condition():
                return
            time.sleep(0.01)
        self.fail("timed out waiting for " + message
                  + "; status=" + self.status()
                  + "; errors=" + repr(self.world.errors))

    def wait_idle(self, timeout=20.0):
        controller = getattr(self, "controller", None)
        if controller is None:
            return
        self.wait_for(lambda: not controller.busy, timeout, "controller idle")
        for _ in range(5):
            self.app.processEvents()

    def tick(self):
        self.controller._refresh_claude_status()
        self.app.processEvents()

    def status(self):
        """Everything the window says about what just happened."""
        window = self.window
        texts = [window.claude_card.state_title.text(), window.tip.text()]
        if not window.reason_row.isHidden():
            texts.append(self.reason())
        if not window.settings_card.isHidden():
            texts.append(window.settings_card.error_label.text())
        text = "｜".join(filter(None, texts))
        self.assertNotIn("。", text)
        return text

    def reason(self):
        return self.window.reason_row.text_label.text()

    def has_notice(self):
        return self.window.claude_card.message() is not None

    # -- user actions ------------------------------------------------------
    def save_settings(self, node, mode="auto", ip="", auto_switch_china=None):
        window = self.window
        if not window.settings_card.isVisible():
            window.toggle_settings()
        self.wait_for(lambda: self.controller._nodes_task is None,
                      message="node list")
        card = window.settings_card
        self.assertIn(node, card.node_list.nodes())
        card.node_list.select(node)
        card.set_mode(mode)
        if mode == "manual":
            card.ip_input.setText(ip)
        if auto_switch_china is not None:
            card.auto_china_checkbox.setChecked(bool(auto_switch_china))
        self.assertEqual(card.save_btn.isEnabled(), card.is_dirty())
        card.save_btn.click()
        self.app.processEvents()

    def click(self, button):
        name = button.text() if hasattr(button, "text") else button.objectName()
        self.assertTrue(button.isEnabled(), name + " enabled")
        if hasattr(button, "click"):
            button.click()
        else:
            QTest.mouseClick(button, Qt.LeftButton)
        self.app.processEvents()

    def switch_overseas(self):
        self.click(self.window.usa_card)
        self.wait_idle()

    def switch_china(self):
        self.click(self.window.china_card)
        self.wait_idle()

    def safe_launch(self):
        self.click(self.window.launch_button)
        self.wait_idle()
        self.tick()

    def report_statuses(self):
        return {entry["name"]: entry["status"]
                for entry in self.window.risk_card._items}

    def assert_overseas(self, node, tz, languages):
        world = self.world
        self.assertEqual(world.clash_mode, "global")
        self.assertTrue(world.core_tun and world.verge_tun)
        self.assertFalse(world.system_proxy or world.windows_proxy)
        self.assertEqual(world.global_now, node)
        self.assertEqual(world.tz, tz)
        self.assertEqual(world.user_policy, languages)
        self.assertEqual(world.browser_langs, languages)

    def assert_china(self):
        world = self.world
        self.assertEqual(world.clash_mode, "rule")
        self.assertFalse(world.core_tun or world.verge_tun)
        self.assertFalse(world.system_proxy or world.windows_proxy)
        self.assertEqual(world.tz, "China Standard Time")
        self.assertEqual(world.user_policy, "zh-CN,zh")
        self.assertEqual(world.browser_langs, "zh-CN,zh")


class HappyPathWalkthrough(WalkthroughBase):
    """First run → pick node → switch → launch → drift → China → relaunch."""

    def test_full_day_of_use(self):
        world = self.world
        window, controller = self.start_app()

        # S1 startup in China mode, nothing configured yet.
        self.assertEqual(controller.current_mode, "china")
        self.assertTrue(window.china_card.is_active())
        self.assertEqual(window.china_card.action_label.text(), "")
        self.assertEqual(window.usa_card.action_label.text(), "切换")
        self.assertEqual(window.china_card.title_label.text(), "中国 北京")
        self.assertEqual(window.usa_card.title_label.text(), "美国 洛杉矶")
        self.assertIn("Claude 没有运行", self.status())
        self.assertFalse(self.has_notice())
        self.assertEqual(window.node_row.text(), "还没有选择")
        self.assertFalse(world.firewall_blocked)

        # S2 choose the Japanese node; the card predicts Tokyo / ja-JP.
        self.save_settings(JP_NODE)
        self.assertEqual(self.machine.read_settings()["targetNode"], JP_NODE)
        self.assertEqual(window.tip.text(), "设置已保存")
        self.assertTrue(window.settings_card.isHidden())
        self.assertEqual(window.node_row.text(), JP_NODE)
        self.assertEqual(window.usa_card.title_label.text(), "日本 东京")
        self.assertIn("日本 · 东京（ja-JP）", window.usa_card.toolTip())
        self.assertIn("依据节点名称推断", window.usa_card.toolTip())
        self.assertEqual(window.target_region().timezone_id,
                         "Tokyo Standard Time")
        self.assertIn("UTC+09:00", window.usa_card.toolTip())

        # S3 switch overseas: Clash first, then measured region, then Edge.
        world.log.clear()
        self.switch_overseas()
        self.assertEqual(world.errors, [])
        self.assert_overseas(JP_NODE, "Tokyo Standard Time",
                             "ja-JP,ja,en-US,en")
        self.assertTrue(world.edge_running)
        order = [entry.split(" ")[0] + " " + entry.split(" ")[1]
                 for entry in world.log]
        self.assertLess(order.index("edge closed"), order.index("tz Tokyo"))
        self.assertLess(order.index("clash node"), order.index("tz Tokyo"))
        self.assertLess(order.index("tz Tokyo"), order.index("edge restored"))
        applied = self.machine.read_settings()["appliedRegion"]
        self.assertEqual(applied["country_code"], "JP")
        self.assertEqual(applied["source"], "exit_ip")
        self.assertEqual(applied["node"], JP_NODE)
        self.assertEqual(controller.current_mode, "usa")
        self.assertTrue(window.usa_card.is_active())
        self.assertEqual(window.tip.text(), "已切到东京")
        self.assertEqual(window.china_card.action_label.text(), "切换")
        self.assertEqual(set(self.report_statuses().values()), {"pass"},
                         self.report_statuses())
        self.assertIn("9 项全部通过", window.risk_card.summary())
        self.assertEqual(window.risk_card.strip.states(), ["pass"] * 9)
        self.assertFalse(self.has_notice(), self.status())

        # S4 safe launch while already overseas: no second switch.
        world.log.clear()
        self.safe_launch()
        self.assertEqual(world.errors, [])
        self.assertFalse(any(e.startswith(("tz ", "edge ", "clash "))
                             for e in world.log), world.log)
        self.assertTrue(world.claude_running)
        self.assertFalse(world.firewall_blocked)
        self.assertEqual(world.launch_args[0],
                         "--proxy-server=http://127.0.0.1:{}".format(
                             protected_session.active_port()))
        self.assertIn("Claude 正在运行", self.status())
        self.assertFalse(self.has_notice(), self.status())
        self.assertEqual(window.tip.text(), "Claude 已启动")
        self.assertRegex(window.process_card.row.text(), r"^\d+ 个$")
        self.assertEqual(window.exit_row.text(), EXITS[JP_NODE].ip)
        time.sleep(0.6)
        self.tick()
        self.assertFalse(controller.cutoff_triggered, self.status())

        # S4b node edits are refused while Claude runs; unchanged save is fine.
        self.save_settings(US_NODE)
        self.assertIn("请先关闭它再改节点或 IP", self.status())
        self.assertFalse(window.settings_card.isHidden())
        self.assertEqual(self.machine.read_settings()["targetNode"], JP_NODE)
        self.save_settings(JP_NODE, auto_switch_china=True)
        self.assertEqual(window.tip.text(), "设置已保存")
        self.save_settings(JP_NODE, auto_switch_china=False)
        self.assertTrue(window.settings_card.isHidden())
        time.sleep(0.3)
        self.tick()
        self.assertFalse(controller.cutoff_triggered)

        # S5 someone flips the timezone back: the guard cuts Claude off.
        # An open settings panel must not cover that.
        window.toggle_settings()
        self.assertFalse(window.settings_card.isHidden())
        world.tz = "Pacific Standard Time"
        self.wait_for(lambda: controller.cutoff_triggered, 5, "cutoff")
        self.tick()
        self.assertFalse(world.claude_running)
        self.assertTrue(world.firewall_blocked)
        self.assertIn("已切断 Claude 的网络", self.status())
        self.assertEqual(self.reason(), "系统时区变成了 Pacific Standard Time")
        self.assertTrue(window.settings_card.isHidden())
        self.assertFalse(self.has_notice(), self.status())
        self.assertEqual(window.risk_card.summary(), "结果已过期，需要重测")
        self.assertTrue(window.quick_fix_btn.isVisibleTo(window.claude_card))
        self.assertEqual(window.quick_fix_btn.text(), "恢复日本模式")

        # S5b quick fix re-applies Tokyo without touching Clash again.
        world.log.clear()
        self.click(window.quick_fix_btn)
        self.wait_idle()
        self.assertFalse(window.quick_fix_btn.isVisibleTo(window.claude_card))
        self.assertIn("Claude 没有运行", self.status())
        self.assertTrue(window.reason_row.isHidden())
        self.assertEqual(world.tz, "Tokyo Standard Time")
        self.assertFalse(controller.cutoff_triggered)
        self.assertEqual(set(self.report_statuses().values()), {"pass"})

        # S6 relaunch, then go back to China mode while Claude runs.
        self.safe_launch()
        self.assertTrue(world.claude_running)
        world.confirm_answer = False
        self.click(window.china_card)
        self.assertEqual(world.confirms, ["切回中国模式"])
        self.assertFalse(controller.busy)
        self.assertTrue(world.claude_running)
        world.confirm_answer = True
        self.switch_china()
        self.tick()
        self.assertEqual(world.errors, [])
        self.assertFalse(world.claude_running)
        self.assertTrue(world.firewall_blocked)
        self.assert_china()
        self.assertEqual(controller.current_mode, "china")
        self.assertEqual(window.tip.text(), "已切到北京")
        self.assertFalse(self.has_notice(), self.status())
        with self.assertRaises(RuntimeError):
            protected_session.active_port()
        # The measured region is remembered for the card and the next switch.
        self.assertEqual(window.usa_card.title_label.text(), "日本 东京")
        self.assertEqual(window.risk_card.summary(), "还没有检测")

        # S7 safe launch straight from China mode switches automatically.
        world.log.clear()
        self.safe_launch()
        self.assertEqual(world.errors, [])
        self.assert_overseas(JP_NODE, "Tokyo Standard Time",
                             "ja-JP,ja,en-US,en")
        self.assertTrue(world.claude_running)

        # S8 close Claude, change to the New York node and switch again.
        self.click(window.kill_button)
        self.wait_idle()
        self.tick()
        self.assertFalse(world.claude_running)
        self.assertTrue(world.firewall_blocked)
        self.assertIn("Claude 没有运行", self.status())
        self.assertFalse(self.has_notice(), self.status())
        self.assertEqual(window.tip.text(), "Claude 已关闭")
        self.assertEqual(window.process_card.row.text(), "无")
        self.save_settings(US_NODE)
        self.assertEqual(window.tip.text(), "节点已更换，请重新切换")
        self.assertIn("美国 · 纽约（en-US）", window.usa_card.toolTip())
        self.assertEqual(window.usa_card.title_label.text(), "美国 纽约")
        self.assertEqual(window.target_region().timezone_id,
                         "Eastern Standard Time")
        self.assertEqual(window.usa_card.action_label.text(), "重新切换")
        self.switch_overseas()
        self.assertEqual(world.errors, [])
        self.assert_overseas(US_NODE, "Eastern Standard Time", "en-US,en")
        self.assertEqual(set(self.report_statuses().values()), {"pass"},
                         self.report_statuses())
        self.safe_launch()
        self.assertTrue(world.claude_running, self.status())


class FailureWalkthrough(WalkthroughBase):

    def test_restricted_node_name_is_flagged_on_save(self):
        self.start_app()
        self.save_settings(HK_NODE)
        self.assertIn("这个节点不能用于 Claude", self.status())
        self.assertIn("香港", self.status())

    def test_mislabeled_node_with_hong_kong_exit_is_refused(self):
        world = self.world
        window, controller = self.start_app()
        self.save_settings(MISLABELED)
        self.assertEqual(window.usa_card.title_label.text(), "美国 洛杉矶")
        self.switch_overseas()
        self.assertIn("切换没有完成", self.status())
        self.assertIn("香港", self.status())
        # Clash and the region are exactly as before the attempt.
        self.assert_china()
        self.assertEqual(world.global_now, "🇭🇰 香港 自动选择")
        self.assertTrue(world.edge_running)
        self.assertIsNone(self.machine.read_settings().get("appliedRegion"))
        self.assertEqual(controller.current_mode, "china")

    def test_geolocation_down_uses_trace_country(self):
        world = self.world
        world.geo_down = True
        window, controller = self.start_app()
        self.save_settings(PLAIN_NODE)
        self.assertEqual(window.usa_card.title_label.text(), "美国 洛杉矶")
        self.switch_overseas()
        applied = self.machine.read_settings()["appliedRegion"]
        self.assertEqual(applied["country_code"], "FR")
        self.assertEqual(world.tz, "Romance Standard Time")
        self.assertTrue(world.user_policy.startswith("fr-FR"))
        # The risk report cannot score the IP, so the launch must be blocked.
        self.assertIn("unknown", self.report_statuses().values())
        self.safe_launch()
        self.assertFalse(world.claude_running)
        self.assertIn("已拦截 Claude 启动", self.status())

    def test_trace_down_falls_back_to_node_name(self):
        world = self.world
        window, controller = self.start_app()
        self.save_settings(SG_NODE)
        world.trace_down = True
        self.switch_overseas()
        applied = self.machine.read_settings()["appliedRegion"]
        self.assertEqual(applied["country_code"], "SG")
        self.assertEqual(applied["source"], "node_name")
        self.assertEqual(world.tz, "Singapore Standard Time")

    def test_timezone_permission_failure_rolls_everything_back(self):
        world = self.world
        window, controller = self.start_app()
        self.save_settings(JP_NODE)
        world.fail["set_timezone"] = RuntimeError("拒绝访问")
        self.switch_overseas()
        self.assertIn("切换没有完成", self.status())
        self.assertIn("拒绝访问", self.status())
        self.assert_china()
        self.assertEqual(world.global_now, "🇭🇰 香港 自动选择")
        self.assertTrue(world.edge_running)
        self.assertIsNone(self.machine.read_settings().get("appliedRegion"))
        self.assertEqual(controller.current_mode, "china")
        self.assertTrue(window.usa_card.isEnabled())
        self.assertEqual(window.usa_card.action_label.text(), "切换")

    def test_edge_policy_failure_restores_timezone_and_previous_region(self):
        world = self.world
        window, controller = self.start_app()
        self.save_settings(JP_NODE)
        self.switch_overseas()
        self.switch_china()
        self.save_settings(US_NODE)
        world.fail["write_policy"] = RuntimeError("策略写入失败")
        self.switch_overseas()
        self.assertIn("切换没有完成", self.status())
        self.assert_china()
        applied = self.machine.read_settings()["appliedRegion"]
        self.assertEqual(applied["country_code"], "JP")

    def test_machine_language_policy_conflict_changes_nothing(self):
        world = self.world
        world.machine_policy = "zh-CN"
        self.start_app()
        self.save_settings(JP_NODE)
        self.switch_overseas()
        self.assertIn("计算机级 Edge 语言策略", self.status())
        self.assert_china()

    def test_clash_out_of_sync_is_refused_before_touching_anything(self):
        world = self.world
        world.verge_tun = True          # Verge says on, core says off
        self.start_app()
        self.save_settings(JP_NODE)
        world.log.clear()
        self.switch_overseas()
        self.assertIn("代理状态不一致", self.status())
        self.assertEqual(world.log, [])
        self.assertEqual(world.tz, "China Standard Time")

    def test_switch_without_node_asks_for_one(self):
        self.start_app()
        self.switch_overseas()
        self.assertIn("请先在“节点与 IP 设置”中选择 Clash 目标节点", self.status())
        self.assert_china()

    def test_clash_node_changed_while_running_cuts_off(self):
        world = self.world
        window, controller = self.start_app()
        self.save_settings(JP_NODE)
        self.safe_launch()
        self.assertTrue(world.claude_running)
        world.global_now = US_NODE
        self.wait_for(lambda: controller.cutoff_triggered, 5, "cutoff")
        self.tick()
        self.assertFalse(world.claude_running)
        self.assertIn("已切断 Claude 的网络", self.status())
        self.assertEqual(self.reason(), "Clash 节点换成了 " + US_NODE)

    def test_exit_ip_change_while_running_cuts_off(self):
        world = self.world
        window, controller = self.start_app()
        self.save_settings(JP_NODE)
        self.safe_launch()
        EXITS["🇯🇵 日本 东京 01 | IPLC"].ip = "106.72.33.99"
        try:
            self.wait_for(lambda: controller.cutoff_triggered, 10, "cutoff")
        finally:
            EXITS["🇯🇵 日本 东京 01 | IPLC"].ip = "106.72.33.10"
        self.tick()
        self.assertFalse(world.claude_running)
        self.assertIn("已切断 Claude 的网络", self.status())
        self.assertEqual(self.reason(), "出口 IP 变成了 106.72.33.99")
        self.assertEqual(window.exit_row.text(), "自动识别")

    def test_manual_ip_mismatch_blocks_launch(self):
        world = self.world
        self.start_app()
        self.save_settings(JP_NODE, mode="manual", ip="106.72.33.77")
        self.safe_launch()
        self.assertFalse(world.claude_running)
        self.assertIn("已拦截 Claude 启动", self.status())
        self.assertIn("检测没有通过", self.reason())
        details = [entry["detail"] for entry in self.window.risk_card._items]
        self.assertTrue(any("期望 106.72.33.77" in text for text in details))

    def test_manual_ip_match_launches(self):
        world = self.world
        self.start_app()
        self.save_settings(JP_NODE, mode="manual", ip=EXITS[JP_NODE].ip)
        self.safe_launch()
        self.assertTrue(world.claude_running, self.status())


    def test_clash_not_running_blocks_overseas_but_not_china(self):
        world = self.world
        window, controller = self.start_app()
        self.save_settings(JP_NODE)
        self.switch_overseas()
        world.clash_down = True
        self.switch_china()                      # works without Clash
        self.assertEqual(world.errors, [])
        self.assertEqual(world.tz, "China Standard Time")
        # Claude Guard could not close the proxy itself, so it says so.
        self.assertEqual(window.tip.text(), "已切到北京")
        self.assertIn("没有连上 Clash", self.reason())
        self.assertEqual(window.claude_card.state_title.text(),
                         "Claude 没有运行")
        self.switch_overseas()
        self.assertIn("未检测到正在运行的 Clash Verge", self.status())
        self.assertEqual(world.tz, "China Standard Time")
        self.safe_launch()
        self.assertFalse(world.claude_running)
        self.assertIn("已拦截 Claude 启动", self.status())

    def test_edge_refusing_to_close_changes_nothing(self):
        world = self.world
        self.start_app()
        self.save_settings(JP_NODE)
        world.fail["close_edge"] = RuntimeError(
            "Edge 退出未完成，尚未修改环境配置：Edge 仍有窗口或退出提示")
        self.switch_overseas()
        self.assertIn("Edge 仍有窗口", self.status())
        self.assertEqual(world.tz, "China Standard Time")
        self.assertEqual(world.clash_mode, "rule")
        self.assertIsNone(self.machine.read_settings().get("appliedRegion"))


class HousekeepingWalkthrough(WalkthroughBase):

    def test_manual_recheck_in_china_mode_reports_risks_not_crash(self):
        window, controller = self.start_app()
        self.click(window.recheck_button)
        self.wait_idle()
        self.assertTrue(window.risk_card._items)
        self.assertEqual(self.world.errors, [])

    def test_detect_ip_fills_manual_field(self):
        window, controller = self.start_app()
        window.toggle_settings()
        self.wait_for(lambda: controller._nodes_task is None)
        window.settings_card.set_mode("manual")
        self.click(window.settings_card.detect_ip_btn)
        self.wait_for(lambda: controller._detect_ip_task is None)
        self.app.processEvents()
        self.assertEqual(window.settings_card.ip_input.text(),
                         EXITS[self.world.global_now].ip)

    def test_node_list_skips_groups_and_direct(self):
        window, controller = self.start_app()
        window.toggle_settings()
        self.wait_for(lambda: controller._nodes_task is None)
        card = window.settings_card
        names = card.node_list.nodes()
        self.assertIn(JP_NODE, names)
        self.assertNotIn("DIRECT", names)
        self.assertNotIn("自动选择", names)

    def test_window_close_exits_directly_and_confirms_when_running(self):
        world = self.world
        window, controller = self.start_app()
        tray = claude_tool.TrayHost(window, controller)
        self.addCleanup(tray.tray.hide)
        self.save_settings(JP_NODE)
        self.safe_launch()
        tray.update_state()
        self.assertEqual(tray.usa_action.text(), "切至日本模式（东京）")
        self.assertTrue(tray.usa_action.isChecked())
        self.assertFalse(tray.launch_action.isEnabled())
        exited = []
        controller.exiting.connect(lambda: exited.append(True))
        window.show()
        world.confirm_answer = False
        window.close()
        self.app.processEvents()
        self.assertIn("退出 Claude Guard", world.confirms)
        self.assertTrue(window.isVisible())
        self.assertEqual(exited, [])
        self.assertTrue(world.claude_running, "canceling close keeps Claude")
        world.confirms.clear()
        self.assertFalse(tray.confirm_exit())
        self.assertIn("退出 Claude Guard", world.confirms)
        self.assertTrue(world.claude_running)
        with mock.patch.object(QApplication, "quit") as quit_app:
            world.confirm_answer = True
            window.close()
            self.app.processEvents()
            quit_app.assert_called_once()
        self.assertEqual(exited, [True])
        self.assertFalse(window.isVisible())
        self.assertFalse(world.claude_running)
        self.assertTrue(world.firewall_blocked)

    def test_auto_switch_china_on_safe_close_claude(self):
        world = self.world
        window, controller = self.start_app()
        self.save_settings(JP_NODE, auto_switch_china=True)
        self.safe_launch()
        self.assert_overseas(JP_NODE, "Tokyo Standard Time", "ja-JP,ja,en-US,en")
        self.assertTrue(world.claude_running)
        self.click(window.kill_button)
        self.wait_idle()
        self.tick()
        self.assertFalse(world.claude_running)
        self.assertTrue(world.firewall_blocked)
        self.assert_china()
        self.assertEqual(window.tip.text(), "已切到北京")

    def test_auto_switch_china_when_claude_exits_externally(self):
        world = self.world
        window, controller = self.start_app()
        self.save_settings(JP_NODE, auto_switch_china=False)
        self.safe_launch()
        self.assert_overseas(JP_NODE, "Tokyo Standard Time", "ja-JP,ja,en-US,en")
        self.assertTrue(world.claude_running)
        # Toggling only the auto-switch checkbox while Claude is running is allowed.
        self.save_settings(JP_NODE, auto_switch_china=True)
        self.assertEqual(window.tip.text(), "设置已保存")
        # User closes Claude Desktop outside Claude Guard.
        world.claude_procs.clear()
        self.tick()
        self.wait_idle()
        self.tick()
        self.assertTrue(world.firewall_blocked)
        self.assert_china()
        self.assertEqual(window.tip.text(), "已切到北京")

    def test_busy_blocks_window_close(self):
        window, controller = self.start_app()
        self.save_settings(JP_NODE)
        window.show()
        self.click(window.usa_card)
        self.assertTrue(controller.busy)
        window.exit_allowed = True
        window.close()
        self.assertIn("请等这一步完成", self.status())
        self.app.processEvents()
        self.assertTrue(window.isVisible())
        self.wait_idle()

    def test_legacy_pacific_state_reapplies_on_first_launch(self):
        world = self.world
        world.tz = "Pacific Standard Time"
        world.user_policy = world.browser_langs = "en-US,en"
        world.clash_mode, world.core_tun, world.verge_tun = "global", True, True
        world.system_proxy = world.windows_proxy = False
        world.global_now = JP_NODE
        window, controller = self.start_app()
        risk_check.save_settings({"targetNode": JP_NODE})
        controller.read_state()
        self.safe_launch()
        self.assertEqual(world.tz, "Tokyo Standard Time")
        self.assertTrue(world.claude_running, self.status())

    def test_unreadable_setup_offers_a_retry_and_locks_nothing(self):
        window, controller = self.start_app()
        self.save_settings(JP_NODE)
        self.switch_overseas()
        self.safe_launch()
        with mock.patch.object(FakeRegionSystem, "read_browser",
                               side_effect=RuntimeError("无法识别 Edge 配置。")):
            controller.read_state()
            self.assertIn("没能读取当前的时区和语言", self.status())
            self.assertEqual(window.reason_row.dismiss_button.text(), "重试")
            self.assertFalse(window.usa_card.is_active())
            for button in (window.kill_button, window.settings_button,
                           window.china_card, window.usa_card):
                self.assertTrue(button.isEnabled())
            self.click(window.reason_row.dismiss_button)
            self.assertIn("没能读取当前的时区和语言", self.status())
        self.click(window.reason_row.dismiss_button)
        self.assertFalse(self.has_notice(), self.status())
        self.assertTrue(window.usa_card.is_active())
        controller.show_startup_error(RuntimeError("没有权限"))
        self.assertEqual(window.reason_row.dismiss_button.text(), "知道了")

    def test_failed_start_names_its_own_cause_not_an_open_udp_check(self):
        self.start_app()
        self.save_settings(JP_NODE)
        self.switch_overseas()
        with mock.patch.object(risk_check, "probe_stun", lambda: []), \
                mock.patch.object(
                    win32util, "start_process_with_explorer_token",
                    side_effect=OSError(5, "无法以普通权限启动目标程序（拒绝访问。）")):
            self.safe_launch()
        self.assertEqual(
            self.report_statuses()[risk_check.ITEM_NAMES[7]], "unknown")
        self.assertIn("已拦截 Claude 启动", self.status())
        self.assertEqual(self.reason(), "无法以普通权限启动目标程序（拒绝访问）")

    def test_claude_that_never_opens_is_reported(self):
        window, controller = self.start_app()
        self.save_settings(JP_NODE)
        self.switch_overseas()
        with mock.patch.object(claude_desktop, "launch_claude_desktop"):
            self.safe_launch()
        self.assertEqual(window.tip.text(), "等待 Claude 打开")
        self.assertTrue(controller._launch_wait.isActive())
        controller._launch_wait.timeout.emit()
        self.assertEqual(window.tip.text(), "")
        self.assertEqual(self.reason(), "Claude 还没有打开，可以再启动一次")
        self.assertIn("Claude 没有运行", self.status())
        # It may still turn up late, or be started again.
        self.safe_launch()
        self.assertTrue(self.world.claude_running)
        self.assertFalse(self.has_notice(), self.status())
        self.assertEqual(window.tip.text(), "Claude 已启动")

    def test_settings_that_cannot_be_written_stay_open(self):
        window, _controller = self.start_app()
        with mock.patch.object(risk_check, "_write_settings",
                               side_effect=PermissionError("locked")):
            self.save_settings(JP_NODE)
        self.assertIn("没能保存", self.status())
        self.assertFalse(window.settings_card.isHidden())
        self.assertTrue(window.settings_card.is_dirty())
        self.assertEqual(self.machine.read_settings()["targetNode"], "")

    def test_route_that_needs_a_moment_after_the_switch_still_passes(self):
        self.start_app()
        self.save_settings(JP_NODE)
        world, answer = self.world, self.world.exit_for_claude
        failures = [2]

        def slow_route():
            if failures[0]:
                failures[0] -= 1
                raise OSError("route not ready")
            return answer()

        with mock.patch.object(risk_check, "EXIT_READY_SECONDS", 5.0), \
                mock.patch.object(world, "exit_for_claude", slow_route):
            self.switch_overseas()
        self.assertEqual(world.errors, [])
        applied = self.machine.read_settings()["appliedRegion"]
        self.assertEqual(applied["source"], "exit_ip")
        self.assertEqual(set(self.report_statuses().values()), {"pass"})

    def test_cutoff_stays_the_headline_when_the_setup_is_unreadable_too(self):
        window, controller = self.start_app()
        self.save_settings(JP_NODE)
        self.switch_overseas()
        self.safe_launch()
        with mock.patch.object(FakeRegionSystem, "read_browser",
                               side_effect=RuntimeError("无法识别 Edge 配置。")):
            self.wait_for(lambda: controller.cutoff_triggered, 8, "cutoff")
            controller.read_state()
            self.assertEqual(window.claude_card.state_title.text(),
                             "已切断 Claude 的网络")
            self.assertEqual(self.reason().splitlines(),
                             ["读不到系统时区或网页语言", "无法识别 Edge 配置"])
            self.assertEqual(window.reason_row.dismiss_button.text(), "重试")
        self.click(window.reason_row.dismiss_button)
        self.assertIn("已切断 Claude 的网络", self.status())
        self.assertFalse(self.has_notice())

    def test_claude_restarting_into_an_update_is_cut_off(self):
        window, controller = self.start_app()
        self.save_settings(JP_NODE)
        self.switch_overseas()
        self.safe_launch()
        self.tick()
        self.assertFalse(controller.cutoff_triggered)
        self.world.claude_procs.clear()
        self.world.spawn_claude([])
        with mock.patch.object(win32util, "process_image_path",
                               lambda pid: r"C:\Program Files\Claude2\claude.exe"):
            self.tick()
        self.assertTrue(controller.cutoff_triggered)
        self.assertFalse(self.world.claude_running)
        self.assertEqual(
            self.reason(), "Claude 更新后自己重新打开了，没有经过安全启动")

    def test_update_check_leaves_a_running_launch_alone(self):
        window, controller = self.start_app()
        self.save_settings(JP_NODE)
        self.switch_overseas()
        self.safe_launch()
        self.world.claude_procs.clear()
        self.world.spawn_claude([])
        with mock.patch.object(win32util, "process_image_path",
                               lambda pid: r"C:\Program Files\Claude2\claude.exe"):
            controller.busy = True
            self.tick()
            self.assertFalse(controller.cutoff_triggered)
            controller.busy = False
            self.tick()
        self.assertTrue(controller.cutoff_triggered)


if __name__ == "__main__":
    unittest.main()
