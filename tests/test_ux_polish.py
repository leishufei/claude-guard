"""Regression tests for the UI/UX polish pass (fonts, busy state, safety prompts)."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase, QFontInfo, QFontMetrics
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

import claude_tool
from region_core import CHINA_TZ, USA_TZ

LONG_NODE = "🇺🇸 美国 洛杉矶 01 | IEPL 专线 | 原生 IP | 家宽 | 低延迟"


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


class UxPolishTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or claude_tool._create_application()
        claude_tool._ensure_app_fonts()

    def _window(self, node=LONG_NODE, mode="auto", ip=""):
        settings = {"targetNode": node, "staticIpMode": mode, "staticIp": ip}
        with patch("claude_tool.risk_check.load_settings", return_value=settings):
            window = claude_tool.MainWindow()
        window.setStyleSheet(claude_tool.QSS)
        window.exit_allowed = True
        self.addCleanup(self.app.processEvents)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        return window

    def _controller(self, window, timezone_id=USA_TZ):
        service = Mock()
        service.read.return_value = SimpleNamespace(timezone_id=timezone_id)
        controller = claude_tool.Controller(window, preview=True, service=service)
        controller.timer.stop()
        controller.preview = False
        self.addCleanup(setattr, controller, "preview", True)
        self.addCleanup(controller.deleteLater)
        return controller

    def test_chinese_font_exposes_real_weights_instead_of_thin_only(self):
        styles = set(QFontDatabase.styles("Noto Sans SC"))
        self.assertTrue({"Regular", "Medium", "SemiBold", "Bold"} <= styles, styles)
        self.assertNotIn("Thin", styles)
        for weight, style in ((QFont.Normal, "Regular"), (QFont.Medium, "Medium"),
                              (QFont.DemiBold, "SemiBold"), (QFont.Bold, "Bold")):
            font = QFont("Noto Sans SC")
            font.setWeight(weight)
            with self.subTest(style=style):
                self.assertEqual(QFontInfo(font).styleName(), style)

    def test_busy_status_shows_spinner_until_a_final_status_arrives(self):
        window = self._window()
        window.show()
        self.app.processEvents()
        card = window.claude_card
        window.set_status("正在切换到美国模式", "正在准备浏览器会话与代理配置…",
                          False, tone="busy")
        self.app.processEvents()
        self.assertEqual(window.status_panel.property("busy"), "true")
        self.assertTrue(card.status_spinner.isVisibleTo(card))
        self.assertTrue(card.status_spinner.is_spinning())
        self.assertFalse(card.status_icon.isVisibleTo(card))
        window.set_status("美国模式检测完成", "全部通过", False, tone="running")
        self.app.processEvents()
        self.assertEqual(window.status_panel.property("busy"), "false")
        self.assertFalse(card.status_spinner.isVisibleTo(card))
        self.assertFalse(card.status_spinner.is_spinning())
        self.assertTrue(card.status_icon.isVisibleTo(card))
        window.set_status("正在安全关闭", "…", False, tone="busy")
        window.hide_status()
        self.assertFalse(card.status_spinner.is_spinning())

    def test_busy_controller_actions_use_busy_tone(self):
        window = self._window()
        controller = self._controller(window)
        with patch.object(controller, "_start_risk"):
            controller.manual_recheck()
        self.assertEqual(window.status_panel.property("busy"), "true")
        controller.busy = False

    def test_endpoint_pill_uses_available_width_and_keeps_full_name_in_tooltip(self):
        for width, ip in ((640, "104.28.1.2"), (700, ""), (900, "")):
            with self.subTest(width=width, ip=ip):
                window = self._window()
                window.resize(width, window.height())
                window.set_endpoint({"targetNode": LONG_NODE, "staticIpMode": "auto"}, ip)
                window.show()
                self.app.processEvents()
                pill = window.endpoint_pill
                metrics = QFontMetrics(pill.font())
                node_part = pill.text().rsplit(" · ", 1)[0]
                legacy = metrics.elidedText(LONG_NODE, Qt.ElideRight, 72)
                self.assertGreaterEqual(len(node_part), len(legacy))
                if width >= 700:
                    self.assertGreater(metrics.horizontalAdvance(node_part), 72)
                self.assertIn(LONG_NODE, pill.toolTip())
                self.assertIn(LONG_NODE, window.footer_endpoint.toolTip())
                bar = window.top_frame.rect()
                self.assertTrue(bar.contains(pill.geometry()))
                self.assertLess(pill.geometry().right(), window.settings_button.x())
                self.assertGreaterEqual(pill.width(), pill.sizeHint().width() - 1)

    def test_node_dropdown_is_wide_enough_for_long_names(self):
        card = claude_tool.SettingsCard()
        card.setStyleSheet(claude_tool.QSS)
        self.addCleanup(card.deleteLater)
        card.load_values({"targetNode": LONG_NODE, "staticIpMode": "auto"},
                         ["HK 01", LONG_NODE])
        card.resize(640, card.sizeHint().height())
        card.show()
        self.app.processEvents()
        self.assertIn(LONG_NODE, card.node_combo.toolTip())
        card.node_combo.showPopup()
        self.app.processEvents()
        view = card.node_combo.view()
        widest = view.fontMetrics().horizontalAdvance(LONG_NODE)
        self.assertGreaterEqual(view.minimumWidth(),
                                min(widest, card.node_combo.screen()
                                    .availableGeometry().width() - 48))
        card.node_combo.hidePopup()

    def test_switch_to_china_asks_before_closing_running_claude(self):
        window = self._window()
        controller = self._controller(window, USA_TZ)
        controller.read_state()
        self.assertEqual(controller.target_mode, "china")
        window.claude_card._running = True
        with patch.object(controller, "switch_mode") as switch_mode:
            with patch.object(window, "confirm", return_value=False) as confirm:
                window.china_card.clicked.emit()
                window.apply_button.click()
            self.assertEqual(confirm.call_count, 2)
            switch_mode.assert_not_called()
            with patch.object(window, "confirm", return_value=True):
                window.china_card.clicked.emit()
            switch_mode.assert_called_once_with("china")
            switch_mode.reset_mock()
            window.claude_card._running = False
            with patch.object(window, "confirm") as confirm:
                window.china_card.clicked.emit()
                window.usa_card.clicked.emit()
            confirm.assert_not_called()
            self.assertEqual(switch_mode.call_count, 2)

    def _tray(self, window, **controller_attrs):
        controller = Mock(is_busy=False, tray_status_text="Claude Guard · Claude 已运行",
                          **controller_attrs)
        with patch.object(QSystemTrayIcon, "show"):
            host = claude_tool.TrayHost(window, controller)
        self.addCleanup(host.deleteLater)
        self.addCleanup(host.menu.deleteLater)
        self.addCleanup(host.tray.deleteLater)
        return host, controller

    def test_tray_exit_asks_when_claude_is_running(self):
        window = self._window()
        host, _controller = self._tray(window)
        window.claude_card._running = True
        with (patch.object(window, "confirm", return_value=False) as confirm,
              patch.object(host, "try_exit") as try_exit):
            self.assertFalse(host.confirm_exit())
        confirm.assert_called_once()
        try_exit.assert_not_called()
        window.claude_card._running = False
        with (patch.object(window, "confirm") as confirm,
              patch.object(host, "try_exit", return_value=True) as try_exit):
            self.assertTrue(host.confirm_exit())
        confirm.assert_not_called()
        try_exit.assert_called_once()

    def test_tray_menu_shows_status_and_current_mode(self):
        window = self._window()
        host, controller = self._tray(window, current_mode="china",
                                      cutoff_triggered=False)
        host.update_state()
        self.assertEqual(host.status_action.text(), "Claude Guard · Claude 已运行")
        self.assertFalse(host.status_action.isEnabled())
        self.assertTrue(host.china_action.isChecked())
        self.assertFalse(host.china_action.isEnabled())
        self.assertFalse(host.usa_action.isChecked())
        self.assertTrue(host.usa_action.isEnabled())
        controller.cutoff_triggered = True
        host.update_state()
        self.assertTrue(host.china_action.isEnabled())

    def test_closing_window_exits_directly_without_hiding_to_tray(self):
        window = self._window()
        controller = self._controller(window, CHINA_TZ)
        window.exit_allowed = False
        window.show()
        self.app.processEvents()
        exited = []
        controller.exiting.connect(lambda: exited.append(True))
        with (patch("claude_tool.claude_desktop.cut_off_claude_traffic") as cutoff,
              patch("protected_session.close_gate") as close_gate,
              patch("protected_session.stop") as stop_session,
              patch.object(window, "confirm") as confirm):
            window.close()
            self.app.processEvents()
        confirm.assert_not_called()
        close_gate.assert_called_once()
        cutoff.assert_called_once()
        stop_session.assert_called_once()
        self.assertFalse(window.isVisible())
        self.assertEqual(exited, [True])

    def test_closing_window_confirms_when_claude_is_running(self):
        window = self._window()
        controller = self._controller(window, USA_TZ)
        window.exit_allowed = False
        window.claude_card._running = True
        window.show()
        self.app.processEvents()
        exited = []
        controller.exiting.connect(lambda: exited.append(True))
        with (patch.object(window, "confirm", return_value=False) as confirm,
              patch("claude_tool.claude_desktop.cut_off_claude_traffic") as cutoff):
            window.close()
            self.app.processEvents()
        confirm.assert_called_once()
        cutoff.assert_not_called()
        self.assertTrue(window.isVisible())
        self.assertEqual(exited, [])
        with (patch.object(window, "confirm", return_value=True) as confirm,
              patch("claude_tool.claude_desktop.cut_off_claude_traffic") as cutoff,
              patch("protected_session.close_gate"),
              patch("protected_session.stop")):
            window.close()
            self.app.processEvents()
        confirm.assert_called_once()
        cutoff.assert_called_once()
        self.assertFalse(window.isVisible())
        self.assertEqual(exited, [True])

    def test_auto_switch_china_checkbox_tracks_dirty_state(self):
        card = claude_tool.SettingsCard()
        card.setStyleSheet(claude_tool.QSS)
        self.addCleanup(card.deleteLater)
        card.load_values({
            "targetNode": "NodeA",
            "staticIpMode": "auto",
            "staticIp": "",
            "autoSwitchChinaOnClose": False,
        }, ["NodeA"])
        self.assertFalse(card.auto_china_checkbox.isChecked())
        self.assertFalse(card.unsaved_badge.isVisible())
        saved = []
        card.saved.connect(saved.append)
        card.auto_china_checkbox.click()
        self.assertTrue(card.auto_china_checkbox.isChecked())
        self.assertTrue(card.unsaved_badge.isVisibleTo(card))
        card.save_btn.click()
        self.assertEqual(len(saved), 1)
        self.assertTrue(saved[0]["autoSwitchChinaOnClose"])


if __name__ == "__main__":
    unittest.main()
