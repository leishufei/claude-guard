"""Layout and interaction checks for the settings panel."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

import claude_tool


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


NODES = ["🇺🇸 美国 洛杉矶 01", "🇯🇵 日本 东京 01", "🇭🇰 香港 01"]


class SettingsLayoutTests(unittest.TestCase):
    """Exercise the panel without touching system configuration or networking."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        # Like in the main window, the panel lives inside another widget.
        self.host = QWidget()
        self.host.setStyleSheet(claude_tool.QSS)
        self.card = claude_tool.SettingsCard(self.host)
        self.addCleanup(self.host.deleteLater)
        self.addCleanup(self.host.close)

    def _show(self, mode="auto", nodes=NODES, size=(640, 590)):
        self.card.load_values({
            "targetNode": nodes[0],
            "staticIpMode": mode,
            "staticIp": "8.8.8.8",
        }, nodes)
        self.host.resize(*size)
        self.host.show()
        self.host.activateWindow()
        self.card.resize(*size)
        self.card.show()
        self.card._slide_animation.stop()
        self.card._set_slide(1.0)
        self.app.processEvents()

    def test_controls_never_overlap_or_leave_the_panel(self):
        many = [f"节点 {number:02d} " + "很长的名字 " * 12
                for number in range(30)]
        for size in ((640, 480), (640, 590), (900, 720)):
            for mode in ("auto", "manual"):
                with self.subTest(size=size, mode=mode):
                    self._show(mode, many, size)
                    card, panel = self.card, self.card.panel
                    card.show_error("请填写有效的公网 IPv4 地址")
                    self.app.processEvents()
                    self.assertEqual(panel.geometry().right(), size[0] - 1)
                    self.assertEqual(panel.width(), card.PANEL_WIDTH)
                    visible = [
                        QRect(widget.mapTo(panel, QPoint(0, 0)), widget.size())
                        for widget in (*card._controls, card.error_label)
                        if widget.isVisible()]
                    for index, area in enumerate(visible):
                        self.assertTrue(panel.rect().contains(area))
                        for other in visible[index + 1:]:
                            self.assertFalse(area.intersects(other))

    def test_mode_buttons_show_the_ip_field_only_for_a_fixed_ip(self):
        self._show()
        card = self.card
        self.assertTrue(card.auto_mode_btn.isChecked())
        self.assertFalse(card.ip_input.isVisible())
        for _ in range(2):
            QTest.mouseClick(card.manual_mode_btn, Qt.LeftButton)
            self.assertEqual(card.mode(), "manual")
            self.assertTrue(card.manual_mode_btn.isChecked())
            self.assertFalse(card.auto_mode_btn.isChecked())
            self.assertTrue(card.ip_input.isVisible())
        QTest.mouseClick(card.auto_mode_btn, Qt.LeftButton)
        self.assertEqual(card.mode(), "auto")
        self.assertFalse(card.manual_mode_btn.isChecked())
        self.assertFalse(card.ip_input.isVisible())

    def test_fixed_ip_survives_switching_modes(self):
        self._show("manual")
        card = self.card
        emitted = []
        card.saved.connect(emitted.append)
        card.ip_input.setFocus()
        card.ip_input.selectAll()
        QTest.keyClicks(card.ip_input, "9.9.9.9")
        card.auto_mode_btn.click()
        card.save_btn.click()
        self.assertEqual(emitted[-1]["staticIp"], "9.9.9.9")
        self.assertEqual(emitted[-1]["staticIpMode"], "auto")
        card.manual_mode_btn.click()
        self.assertEqual(card.ip_input.text(), "9.9.9.9")
        QTest.keyClick(card.ip_input, Qt.Key_Return)
        self.assertEqual(emitted[-1], {
            "targetNode": NODES[0],
            "staticIpMode": "manual",
            "staticIp": "9.9.9.9",
            "autoSwitchChinaOnClose": False,
        })

    def test_save_waits_for_a_real_change(self):
        self._show("manual")
        card = self.card
        saved = []
        card.saved.connect(saved.append)
        self.assertFalse(card.save_btn.isEnabled())
        QTest.keyClick(card.ip_input, Qt.Key_Return)
        self.assertEqual(saved, [])
        for change, undo in (
                (lambda: card.node_list.select(NODES[1]),
                 lambda: card.node_list.select(NODES[0])),
                (lambda: card.set_mode("auto"),
                 lambda: card.set_mode("manual")),
                (lambda: card.ip_input.setText("1.1.1.1"),
                 lambda: card.ip_input.setText("8.8.8.8")),
                (lambda: card.auto_china_checkbox.setChecked(True),
                 lambda: card.auto_china_checkbox.setChecked(False))):
            change()
            self.assertTrue(card.save_btn.isEnabled())
            undo()
            self.assertFalse(card.save_btn.isEnabled())
        # A refreshed node list keeps the edit and the saved baseline apart.
        card.node_list.select(NODES[1])
        card.set_nodes([NODES[2]])
        self.assertEqual(card.node_list.node(), NODES[1])
        self.assertTrue(card.save_btn.isEnabled())

    def test_node_list_searches_and_flags_refused_regions(self):
        self._show()
        nodes = self.card.node_list
        note = claude_tool.NodeDelegate.NOTE_ROLE
        self.assertFalse(self.card.node_search.isVisible())
        self.assertEqual(
            [bool(nodes.item(row).data(note)) for row in range(3)],
            [False, False, True])
        for row in range(3):
            self.assertEqual(nodes.item(row).toolTip(), NODES[row])

        QTest.mouseClick(nodes.viewport(), Qt.LeftButton,
                         pos=nodes.visualItemRect(nodes.item(1)).center())
        self.assertEqual(nodes.node(), NODES[1])
        QTest.keyClick(nodes, Qt.Key_Up)
        self.assertEqual(nodes.node(), NODES[0])

        many = [f"US {number:02d}" for number in range(12)] + ["JP 01"]
        self._show(nodes=many)
        self.assertTrue(self.card.node_search.isVisible())
        self.card.node_search.setText("jp")
        self.assertEqual(
            [name for row, name in enumerate(nodes.nodes())
             if not nodes.item(row).isHidden()], ["JP 01"])
        # Filtering must not change which node is selected.
        self.assertEqual(nodes.node(), "US 00")

    def test_unknown_saved_node_stays_selected_until_replaced(self):
        self.card.load_values({"targetNode": "旧节点"}, NODES)
        self.assertEqual(self.card.node_list.nodes(), ["旧节点"] + NODES)
        self.assertEqual(self.card.node_list.node(), "旧节点")
        self.card.load_values({"targetNode": ""}, NODES)
        self.assertEqual(self.card.node_list.node(), "")

    def test_escape_scrim_and_close_button_dismiss_the_panel(self):
        card = self.card
        closed = []
        card.visibility_changed.connect(closed.append)
        ways = {
            "escape in the list":
                lambda: QTest.keyClick(card.node_list, Qt.Key_Escape),
            "escape in a field":
                lambda: QTest.keyClick(card.ip_input, Qt.Key_Escape),
            "outside click":
                lambda: QTest.mouseClick(card, Qt.LeftButton, pos=QPoint(20, 80)),
            "close button": card.close_btn.click,
        }
        for name, dismiss in ways.items():
            self._show("manual")
            card.ip_input.setFocus()
            self.app.processEvents()
            closed.clear()
            dismiss()
            self.app.processEvents()
            self.assertFalse(card.isVisible(), name)
            self.assertEqual(closed, [False], name)
        # Clicking an empty part of the panel is not a click outside it.
        self._show()
        QTest.mouseClick(card.panel, Qt.LeftButton, pos=QPoint(8, 300))
        self.assertTrue(card.isVisible())

    def test_tab_cycles_inside_the_panel_and_skips_hidden_fields(self):
        self._show("manual")
        card = self.card
        card.auto_china_checkbox.setChecked(True)
        card.setFocus()
        self.app.processEvents()
        expected = [card.close_btn, card.refresh_nodes_btn, card.node_list,
                    card.auto_mode_btn, card.manual_mode_btn, card.ip_input,
                    card.detect_ip_btn, card.auto_china_checkbox,
                    card.save_btn, card.close_btn]
        for following in expected:
            QTest.keyClick(self.app.focusWidget(), Qt.Key_Tab)
            self.assertIs(self.app.focusWidget(), following)
        QTest.keyClick(card.close_btn, Qt.Key_Backtab)
        self.assertIs(self.app.focusWidget(), card.save_btn)
        card.set_mode("auto")
        card.manual_mode_btn.setFocus()
        QTest.keyClick(card.manual_mode_btn, Qt.Key_Tab)
        self.assertIs(self.app.focusWidget(), card.auto_china_checkbox)
        for field in (card.node_list, card.ip_input, card.close_btn,
                      card.node_search):
            self.assertTrue(field.accessibleName())


if __name__ == "__main__":
    unittest.main()
