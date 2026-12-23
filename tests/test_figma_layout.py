"""UI regression tests for the main window layout and interactive controls."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import claude_tool
from region_core import USA_TZ


_SETTINGS_SANDBOX = []


def setUpModule():
    """Keep tests away from the real %LOCALAPPDATA%\\ClaudeGuard settings."""
    import os
    import tempfile
    from unittest import mock
    import risk_check
    directory = tempfile.TemporaryDirectory(prefix="claudeguard-test-")
    patcher = mock.patch.object(
        risk_check, "SETTINGS_PATH",
        os.path.join(directory.name, "settings.json"))
    patcher.start()
    _SETTINGS_SANDBOX[:] = [patcher, directory]


def tearDownModule():
    patcher, directory = _SETTINGS_SANDBOX
    patcher.stop()
    directory.cleanup()


class FigmaLayoutTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or claude_tool._create_application()

    def _window(self):
        with (
            patch("claude_tool.risk_check.load_settings", return_value={
                "targetNode": "NodeA", "staticIpMode": "manual", "staticIp": "93.184.216.34",
            }),
            patch("claude_tool.read_proxy_server", return_value="93.184.216.34"),
        ):
            window = claude_tool.MainWindow()
        window.setStyleSheet(claude_tool.QSS)
        self.addCleanup(self.app.processEvents)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        window.exit_allowed = True
        return window

    def _filled_buttons(self, window):
        return [button.text()
                for button in window.root.findChildren(claude_tool.QPushButton)
                if button.objectName() == "PrimaryBtn"
                and button.isVisibleTo(window.root)]

    def test_each_state_has_one_headline_and_one_filled_button(self):
        window = self._window()
        window.set_target_region(claude_tool.target_region.DEFAULT_REGION)
        window.show()
        cases = (
            # running, count, blocked, cutoff → title, visible, filled
            ((False, 0, False, False), "Claude 没有运行",
             ["安全启动 Claude"], ["安全启动 Claude"]),
            ((False, 0, True, False), "Claude 没有运行",
             ["安全启动 Claude"], ["安全启动 Claude"]),
            ((True, 4, False, False), "Claude 正在运行",
             ["关闭 Claude"], []),
            ((False, 0, True, True), "已切断 Claude 的网络",
             ["安全启动 Claude", "恢复美国模式"], ["恢复美国模式"]),
            ((True, 2, False, True), "没能确认 Claude 已断网",
             ["关闭 Claude", "恢复美国模式"], ["关闭 Claude"]),
        )
        buttons = (window.launch_button, window.kill_button,
                   window.quick_fix_btn)
        for state, title, visible, filled in cases:
            with self.subTest(state=state):
                window.set_claude_state(*state, reason="时区变了")
                self.app.processEvents()
                self.assertEqual(window.claude_card.state_title.text(), title)
                self.assertEqual(
                    [b.text() for b in buttons if b.isVisible()], visible)
                self.assertEqual(self._filled_buttons(window), filled)
                self.assertEqual(
                    window.claude_card.state_title.property("tone"),
                    "danger" if state[3] else "normal")
                # The reason has its own row; nothing sits under the headline.
                self.assertEqual(window.reason_row.isVisible(), state[3])
                if state[3]:
                    self.assertEqual(
                        window.reason_row.text_label.text(), "时区变了")
                    self.assertFalse(
                        window.reason_row.dismiss_button.isVisible())

    def test_headline_never_contradicts_the_report(self):
        window = self._window()
        window.set_claude_state(True, 4, False, False)
        items = [{"name": name, "status": "pass", "detail": "OK"}
                 for name in claude_tool.risk_check.ITEM_NAMES]
        window.set_risk_items(items)
        self.assertEqual(window.claude_card.state_title.text(),
                         "Claude 正在运行")
        items[0]["status"] = "risk"
        window.set_risk_items(items)
        self.assertEqual(window.claude_card.state_title.text(),
                         "Claude 正在运行，1 项有风险")
        window.clear_risk()
        self.assertEqual(window.claude_card.state_title.text(),
                         "Claude 正在运行")

    def test_node_and_exit_ip_each_have_one_line(self):
        window = self._window()
        window.show()
        self.app.processEvents()
        self.assertEqual(window.width(), 700)
        self.assertEqual(window.node_row.text(), "NodeA")
        self.assertEqual(window.exit_row.text(), "93.184.216.34")
        window.set_endpoint({"targetNode": "", "staticIpMode": "auto"})
        self.assertEqual(window.node_row.text(), "还没有选择")
        self.assertEqual(window.exit_row.text(), "自动识别")
        window.set_endpoint({"targetNode": "NodeB", "staticIpMode": "auto"},
                            "104.28.1.2")
        self.assertEqual(window.exit_row.text(), "104.28.1.2")
        window.set_endpoint({"targetNode": "NodeB", "staticIpMode": "manual"})
        self.assertEqual(window.exit_row.text(), "还没有填写")

    def test_settings_slide_over_the_window_and_close_again(self):
        window = self._window()
        window.show()
        self.app.processEvents()
        self.assertFalse(window.settings_card.isVisible())
        # Error texts in clash_proxy and target_region name this button.
        self.assertEqual(window.settings_button.text(), "节点与 IP 设置")
        compact = window.height()

        window.settings_button.click()
        for _ in range(4):
            self.app.processEvents()
        card = window.settings_card
        self.assertTrue(card.isVisible())
        self.assertEqual(card.geometry(), window.scroll.rect())
        for size in ((900, 700), (640, card.MINIMUM_HEIGHT)):
            window.resize(*size)
            self.app.processEvents()
            self.assertEqual(card.geometry(), window.scroll.rect())
        # Content underneath is out of reach until the panel closes.
        point = window.launch_button.mapTo(
            window.scroll, window.launch_button.rect().center())
        self.assertTrue(card.isAncestorOf(window.scroll.childAt(point))
                        or window.scroll.childAt(point) is card)

        card.close_btn.click()
        for _ in range(4):
            self.app.processEvents()
        self.assertFalse(card.isVisible())
        self.assertEqual(window.height(), compact)

    def test_settings_panel_slides_in_from_the_right(self):
        window = self._window()
        window.show()
        window.toggle_settings()
        card = window.settings_card
        self.assertGreater(card.panel.x(), window.width() - card.PANEL_WIDTH)
        QTest.qWait(400)
        self.assertEqual(card.panel.geometry().right(), card.width() - 1)
        self.assertEqual(card._slide, 1.0)

    def test_cutoff_names_the_reason_and_offers_the_quick_fix(self):
        window = self._window()
        service = Mock()
        service.read.return_value = SimpleNamespace(timezone_id=USA_TZ)
        controller = claude_tool.Controller(window, preview=True, service=service)
        controller.timer.stop()
        controller.preview = False
        self.addCleanup(setattr, controller, "preview", True)
        self.addCleanup(controller.deleteLater)
        window.set_risk_items([
            {"name": name, "status": "pass", "detail": "OK"}
            for name in claude_tool.risk_check.ITEM_NAMES
        ])

        with (
            patch("claude_tool.claude_desktop.cut_off_claude_traffic"),
            patch("claude_tool.claude_desktop.is_traffic_blocked", return_value=True),
            patch("claude_tool.claude_desktop.list_claude_processes", return_value=[]),
        ):
            controller._trigger_emergency_cutoff("Clash 代理模式已变更为 rule")
        window.show()
        self.app.processEvents()

        card = window.claude_card
        self.assertTrue(card.quick_fix_btn.isVisible())
        self.assertEqual(self._filled_buttons(window), ["恢复美国模式"])
        self.assertEqual(card.state_title.text(), "已切断 Claude 的网络")
        self.assertEqual(window.reason_row.name_label.text(), "原因")
        self.assertEqual(window.reason_row.text_label.text(),
                         "Clash 切到了规则模式")
        self.assertTrue(window.usa_card.is_active())
        self.assertEqual(window.process_card.row.text(), "无")
        # A report from before the change must not keep claiming a pass.
        self.assertEqual(window.risk_card.summary(), "结果已过期，需要重测")
        self.assertTrue(window.risk_card.is_stale())
        self.assertFalse(window.risk_card.strip.isVisible())
        self.assertIn("不代表现在",
                      window.risk_card.row.value_label.toolTip())

    def test_close_claude_clears_cutoff_and_hides_quick_fix(self):
        window = self._window()
        service = Mock()
        service.read.return_value = SimpleNamespace(timezone_id=USA_TZ)
        controller = claude_tool.Controller(window, preview=True, service=service)
        controller.timer.stop()
        controller.preview = False
        self.addCleanup(setattr, controller, "preview", True)
        self.addCleanup(controller.deleteLater)

        with (
            patch("claude_tool.claude_desktop.cut_off_claude_traffic"),
            patch("claude_tool.claude_desktop.is_traffic_blocked", return_value=True),
            patch("claude_tool.claude_desktop.list_claude_processes", return_value=[]),
        ):
            controller._trigger_emergency_cutoff("Clash 代理模式已变更为 rule")
        window.show()
        self.app.processEvents()
        self.assertTrue(window.claude_card.quick_fix_btn.isVisibleTo(window.claude_card))

        with (
            patch("claude_tool.claude_desktop.is_traffic_blocked", return_value=True),
            patch("claude_tool.claude_desktop.list_claude_processes", return_value=[]),
        ):
            controller._on_close_claude_done()
        self.app.processEvents()
        self.assertFalse(controller.cutoff_triggered)
        self.assertFalse(window.claude_card.quick_fix_btn.isVisibleTo(window.claude_card))
        self.assertEqual(window.claude_card.state_title.text(), "Claude 没有运行")
        self.assertEqual(window.claude_card.state_title.property("tone"), "normal")

    def test_switching_to_china_mode_clears_risk_report(self):
        window = self._window()
        service = Mock()
        service.read.return_value = SimpleNamespace(timezone_id=claude_tool.CHINA_TZ)
        controller = claude_tool.Controller(window, preview=True, service=service)
        controller.timer.stop()
        controller.preview = False
        self.addCleanup(setattr, controller, "preview", True)
        self.addCleanup(controller.deleteLater)

        window.set_risk_items([
            {"name": name, "status": "pass", "detail": "OK"}
            for name in claude_tool.risk_check.ITEM_NAMES
        ])
        window.risk_card.set_expanded(True)
        self.assertIn("9 项全部通过", window.risk_card.summary())

        with (
            patch("claude_tool.claude_desktop.is_traffic_blocked", return_value=True),
            patch("claude_tool.claude_desktop.list_claude_processes", return_value=[]),
        ):
            controller._on_apply_done("china", False)
        self.app.processEvents()
        self.assertEqual(window.risk_card.summary(), "还没有检测")
        self.assertFalse(window.risk_card.pass_box.isVisibleTo(window.risk_card))
        self.assertFalse(window.risk_card.toggle_button.isVisibleTo(window.risk_card))

    def test_idle_standby_shows_no_notice(self):
        window = self._window()
        service = Mock()
        service.read.return_value = SimpleNamespace(timezone_id=claude_tool.CHINA_TZ)
        controller = claude_tool.Controller(window, preview=True, service=service)
        controller.timer.stop()
        self.addCleanup(controller.deleteLater)
        window.show()
        self.app.processEvents()
        self.assertFalse(window.reason_row.isVisible())
        self.assertFalse(window.tip.isVisible())
        self.assertEqual(window.claude_card.state_title.text(), "Claude 没有运行")

    def test_bundled_fonts_are_loaded(self):
        self._window()
        families = set(QFontDatabase.families())
        for family in ("Figtree", "Noto Sans SC"):
            self.assertIn(family, families)
        # Static files, so Qt never falls back to one synthetic weight.
        self.assertTrue({"Regular", "Medium", "SemiBold", "Bold"}
                        <= set(QFontDatabase.styles("Figtree")))

    def test_risk_rows_prioritize_risk_and_unknown_first_while_keeping_provenance(self):
        window = self._window()
        items = [
            {"name": "ItemPass", "status": "pass", "detail": "OK"},
            {"name": "ItemUnknown", "status": "unknown", "detail": "Pending"},
            {"name": "ItemRisk", "status": "risk", "detail": "Blocked"},
        ]
        window.set_risk_items(items)
        card = window.risk_card
        self.assertEqual(card._items, items)
        self.assertTrue(card.summary().startswith(
            "1 项有风险，1 项待确认，1 项通过"))

        def names(box):
            return [label.text() for label in box.findChildren(claude_tool.QLabel)
                    if label.objectName() == "RiskName"]

        # Problems stay on screen; passed checks wait behind “查看全部”.
        self.assertEqual(names(card.issue_box), ["ItemRisk", "ItemUnknown"])
        self.assertEqual(names(card.pass_box), ["ItemPass"])
        self.assertTrue(card.issue_box.isVisibleTo(card))
        self.assertFalse(card.pass_box.isVisibleTo(card))
        card.toggle_button.click()
        self.assertTrue(card.pass_box.isVisibleTo(card))
        self.assertEqual(card.toggle_button.text(), "收起")
        # The strip keeps the report's own order.
        self.assertEqual(card.strip.states(), ["pass", "unknown", "risk"])

    def test_settings_save_button_follows_dirty_state(self):
        window = self._window()
        window.show()
        window.settings_button.click()
        self.app.processEvents()
        card = window.settings_card
        self.assertFalse(card.save_btn.isEnabled())

        card.ip_input.setText("1.1.1.1")
        self.app.processEvents()
        self.assertTrue(card.save_btn.isEnabled())

        card.mark_saved({
            "targetNode": "NodeA",
            "staticIpMode": "manual",
            "staticIp": "1.1.1.1",
        })
        self.assertFalse(card.save_btn.isEnabled())

    def test_focus_ring_only_appears_for_keyboard_users(self):
        window = self._window()
        window.show()
        window.activateWindow()
        self.app.processEvents()
        buttons = window.root.findChildren(claude_tool.QPushButton)
        self.assertNotIn(self.app.focusWidget(), buttons)
        # Disabling the focused button must not hand focus to its neighbour.
        window.launch_button.setFocus()
        window.set_apply_enabled(False)
        self.app.processEvents()
        self.assertNotIn(self.app.focusWidget(), buttons)
        window.set_apply_enabled(True)
        QTest.keyClick(window.scroll, Qt.Key_Tab)
        self.assertIn(self.app.focusWidget(), buttons)


if __name__ == "__main__":
    unittest.main()
