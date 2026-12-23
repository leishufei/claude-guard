"""Regression tests for the UI/UX polish pass (fonts, busy state, safety prompts)."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase, QFontInfo, QFontMetrics
from PySide6.QtTest import QTest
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

    def test_busy_step_floats_below_until_a_result_arrives(self):
        window = self._window()
        window.show()
        self.app.processEvents()
        card, tip = window.claude_card, window.tip
        window.set_status("正在切换到洛杉矶", "准备中", False, tone="busy")
        self.app.processEvents()
        self.assertEqual(card.state_title.text(), "正在切换到洛杉矶")
        self.assertEqual(tip.text(), "准备中")
        self.assertTrue(tip.isVisible() and tip.is_busy())
        self.assertFalse(window.reason_row.isVisible())
        self.assertTrue(window.scroll.rect().contains(tip.geometry()))
        # It floats in the free strip below the last row.
        last = window.risk_card
        self.assertGreater(
            tip.y() + tip.SHADOW,
            last.mapTo(window.scroll, last.rect().bottomLeft()).y())
        # Background refreshes must not steal the headline from the task.
        window.set_claude_state(True, 3, False, False)
        self.assertEqual(card.state_title.text(), "正在切换到洛杉矶")
        window.hide_status()
        self.app.processEvents()
        self.assertEqual(card.state_title.text(), "Claude 正在运行")
        self.assertFalse(tip.isVisible())

    def test_finished_tip_leaves_by_itself_and_ignores_refreshes(self):
        window = self._window()
        window.show()
        window.tip.show_done("Claude 已启动。", 150)
        self.assertEqual(window.tip.text(), "Claude 已启动")
        self.assertFalse(window.tip.is_busy())
        window.hide_status()
        self.assertTrue(window.tip.isVisible())
        QTest.qWait(300)
        self.assertFalse(window.tip.isVisible())

    def test_failure_stays_in_headline_and_reason_until_dismissed(self):
        window = self._window()
        controller = self._controller(window)
        window.show()
        controller._set_explicit_status(
            "切换没有完成", "拒绝访问。请以管理员身份重试。", True)
        self.app.processEvents()
        title = window.claude_card.state_title
        self.assertEqual(title.text(), "切换没有完成")
        self.assertEqual(title.property("tone"), "danger")
        self.assertEqual(window.reason_row.text_label.text(),
                         "拒绝访问\n请以管理员身份重试")
        controller._hide_stale_status()
        self.assertEqual(title.text(), "切换没有完成")
        window.reason_row.dismiss_button.click()
        self.app.processEvents()
        self.assertEqual(title.text(), "Claude 没有运行")
        self.assertEqual(title.property("tone"), "normal")
        self.assertFalse(window.reason_row.isVisible())

    def test_reminder_keeps_the_normal_headline(self):
        window = self._window()
        window.set_status("已切到北京", "没有连上 Clash，请自己确认代理已关闭", False)
        self.assertEqual(window.claude_card.state_title.text(),
                         "Claude 没有运行")
        self.assertEqual(window.reason_row.name_label.text(), "提醒")
        self.assertIn("确认代理已关闭", window.reason_row.text_label.text())
        self.assertTrue(
            window.reason_row.dismiss_button.isVisibleTo(window.reason_row))

    def test_busy_controller_actions_use_busy_tone(self):
        window = self._window()
        controller = self._controller(window)
        with patch.object(controller, "_start_risk"):
            controller.manual_recheck()
        self.assertEqual(window.claude_card.state_title.text(), "正在检测")
        self.assertTrue(window.tip.is_busy())
        self.assertEqual(window.tip.text(), "检测中 1/9")
        controller._on_checked(4)
        self.assertEqual(window.tip.text(), "检测中 5/9")
        self.assertEqual(window.risk_card.strip.states(),
                         ["checked"] * 4 + ["waiting"] * 5)
        controller._on_checked(9)
        self.assertEqual(window.tip.text(), "检测中 9/9")
        controller.busy = False

    def test_node_row_uses_available_width_and_keeps_full_name_in_tooltip(self):
        for width, ip in ((640, "104.28.1.2"), (700, ""), (900, "")):
            with self.subTest(width=width, ip=ip):
                window = self._window()
                window.resize(width, window.height())
                window.set_endpoint({"targetNode": LONG_NODE, "staticIpMode": "auto"}, ip)
                window.show()
                self.app.processEvents()
                row = window.node_row
                label = row.value_label
                self.assertEqual(row.text(), LONG_NODE)
                shown = QFontMetrics(label.font()).elidedText(
                    LONG_NODE, Qt.ElideRight, label.width())
                self.assertGreater(len(shown), len(LONG_NODE) * 2 // 3)
                if shown != LONG_NODE:
                    self.assertIn(LONG_NODE, label.toolTip())
                self.assertTrue(row.rect().contains(label.geometry()))
                button = window.settings_button
                self.assertLess(
                    label.mapTo(row, label.rect().topRight()).x(),
                    button.mapTo(row, button.rect().topLeft()).x())

    def test_switch_to_china_asks_before_closing_running_claude(self):
        window = self._window()
        controller = self._controller(window, USA_TZ)
        controller.read_state()
        self.assertEqual(controller.target_mode, "china")
        window.claude_card._running = True
        with patch.object(controller, "switch_mode") as switch_mode:
            with patch.object(window, "confirm", return_value=False) as confirm:
                window.china_card.clicked.emit()
            self.assertEqual(confirm.call_count, 1)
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
        self.assertFalse(card.save_btn.isEnabled())
        saved = []
        card.saved.connect(saved.append)
        card.auto_china_checkbox.click()
        self.assertTrue(card.auto_china_checkbox.isChecked())
        self.assertTrue(card.save_btn.isEnabled())
        card.save_btn.click()
        self.assertEqual(len(saved), 1)
        self.assertTrue(saved[0]["autoSwitchChinaOnClose"])

    def test_preview_needs_no_admin_rights_and_leaves_running_copy_alone(self):
        shown = []

        def show_and_quit():
            shown.extend(widget for widget in self.app.topLevelWidgets()
                         if isinstance(widget, claude_tool.MainWindow)
                         and widget.isVisible())
            return 0

        service = Mock()
        service.read.return_value = SimpleNamespace(timezone_id=USA_TZ)
        app = Mock(wraps=self.app)
        app.exec.side_effect = show_and_quit
        with patch.object(claude_tool, "_create_application", return_value=app), \
                patch.object(claude_tool, "_set_dpi_awareness"), \
                patch.object(claude_tool, "RegionService", return_value=service), \
                patch("claude_tool.win32util.is_admin", return_value=False), \
                patch("claude_tool.win32util.run_elevated") as elevate, \
                patch("claude_tool.win32util.create_mutex") as mutex, \
                patch("claude_tool.win32util.notify_existing_instance") as notify, \
                patch("claude_tool.write_error", side_effect=AssertionError):
            self.addCleanup(self.app.setQuitOnLastWindowClosed, False)
            self.assertEqual(claude_tool.main(["--preview"]), 0)
        elevate.assert_not_called()
        mutex.assert_not_called()
        notify.assert_not_called()
        self.assertEqual(len(shown), 1)
        window = shown[0]
        self.assertTrue(window.launch_button.isEnabled())
        with patch.object(claude_tool, "SafeLaunchTask") as task:
            window.launch_button.click()
        task.assert_not_called()
        self.assertEqual(window.tip.text(), "这是预览，不会真的执行")
        window.settings_button.click()
        self.assertGreater(window.settings_card.node_list.count(), 8)

    def test_preview_does_not_write_settings(self):
        window = self._window()
        controller = self._controller(window)
        controller.preview = True
        with patch("claude_tool.risk_check.save_settings") as save:
            controller._save_settings({
                "targetNode": "NodeB", "staticIpMode": "auto", "staticIp": "",
                "autoSwitchChinaOnClose": False})
        save.assert_not_called()
        self.assertEqual(window.tip.text(), "这是预览，没有真的保存")

    def test_chosen_window_height_stays(self):
        window = self._window()
        window.show()
        self.app.processEvents()
        compact = window.height()
        window.resize(window.width(), compact + 150)
        window.set_claude_state(False, 0, False, False)
        self.app.processEvents()
        self.assertEqual(window.height(), compact + 150)
        window.set_status("切换没有完成", "Clash 没有回应", True)
        self.app.processEvents()
        self.assertEqual(window.height(), compact + 150)
        window.toggle_settings()
        self.app.processEvents()
        window.settings_card.close_btn.click()
        self.app.processEvents()
        self.assertEqual(window.height(), compact + 150)
        window.hide_status()
        window.resize(window.width(), compact)
        window.toggle_settings()
        window.settings_card.close_btn.click()
        self.app.processEvents()
        self.assertEqual(window.height(), compact)

    def test_growing_window_stays_on_the_screen(self):
        window = self._window()
        window.show()
        self.app.processEvents()
        area = window.screen().availableGeometry()
        window.move(40, area.bottom() - window.height() + 1)
        self.app.processEvents()
        window.toggle_settings()
        self.app.processEvents()
        self.assertGreaterEqual(
            window.height(), claude_tool.SettingsCard.MINIMUM_HEIGHT)
        self.assertLessEqual(window.frameGeometry().bottom(), area.bottom())
        self.assertEqual(window.frameGeometry().left(), 40)

    def test_unsaved_settings_need_a_second_close(self):
        window = self._window()
        window.show()
        window.toggle_settings()
        card = window.settings_card
        for close in (card.close_btn.click,
                      lambda: QTest.mouseClick(card, Qt.LeftButton)):
            if not card.isVisible():
                window.toggle_settings()
            card.auto_china_checkbox.click()
            close()
            self.assertTrue(card.isVisible())
            self.assertIn("还没有保存", card.error_label.text())
            # Editing on starts over: the next close asks again.
            card.set_mode("manual")
            self.assertTrue(card.error_label.isHidden())
            close()
            self.assertTrue(card.isVisible())
            close()
            self.assertFalse(card.isVisible())
            card.load_values({"targetNode": LONG_NODE})
        window.toggle_settings()
        card.close_btn.click()
        self.assertFalse(card.isVisible())

    def test_restoring_a_maximised_window_fits_the_content_again(self):
        window = self._window()
        window.show()
        self.app.processEvents()
        compact = window.height()
        window.set_status("切换没有完成", "Clash 没有回应", True)
        self.app.processEvents()
        window.showMaximized()
        self.app.processEvents()
        window.hide_status()
        window.showNormal()
        QTest.qWait(150)
        self.assertEqual(window.height(), compact)


if __name__ == "__main__":
    unittest.main()
