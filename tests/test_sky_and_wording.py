"""Checks for the sky cards and for the short phrases shown to the user."""

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import claude_tool
import risk_check
import runtime_guard
import sky
import ui_text


class SkyTests(unittest.TestCase):

    def test_sky_changes_smoothly_around_the_clock(self):
        previous = sky.colors_at(23.99)
        for step in range(0, 24 * 60, 5):
            current = sky.colors_at(step / 60)
            for before, after in zip(previous[:4], current[:4]):
                for channel in ("red", "green", "blue"):
                    self.assertLess(abs(getattr(before, channel)()
                                        - getattr(after, channel)()), 14, step)
            previous = current

    def test_white_text_stays_readable_on_every_sky(self):
        def luminance(color):
            def linear(value):
                value /= 255
                return (value / 12.92 if value <= 0.04045
                        else ((value + 0.055) / 1.055) ** 2.4)
            return (0.2126 * linear(color.red()) + 0.7152 * linear(color.green())
                    + 0.0722 * linear(color.blue()))
        for step in range(48):
            top, middle = sky.colors_at(step / 2)[:2]
            # The place name sits in the top fifth, the large clock above
            # the middle of the card and the date right below the middle.
            name = sky._mix(top, middle, 0.35)
            clock = sky._mix(top, middle, 0.8)
            for color, least in ((name, 4.0), (clock, 3.0), (middle, 3.9)):
                self.assertGreaterEqual(
                    1.05 / (luminance(color) + 0.05), least, step / 2)

    def test_sun_by_day_moon_by_night_and_stars_only_in_the_dark(self):
        for hour, body in ((0, "moon"), (5, "moon"), (6, "sun"), (12, "sun"),
                           (19, "sun"), (20, "moon"), (23.9, "moon")):
            kind, x, y = sky.body_at(hour)
            self.assertEqual(kind, body, hour)
            # Right of the clock and inside the card.
            self.assertTrue(0.69 <= x <= 0.91 and 0.3 <= y <= 0.83, (x, y))
        self.assertEqual(sky.colors_at(12)[4], 0)
        self.assertEqual(sky.colors_at(1)[4], 1)


class ProfileCardTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or claude_tool._create_application()

    def setUp(self):
        self.card = claude_tool.ProfileCard("日本", "东京", rounded_hills=True)
        self.card.resize(300, self.card.height())
        self.addCleanup(self.card.deleteLater)

    def _sky_pixel(self):
        image = self.card.grab().toImage()
        ratio = image.devicePixelRatio()
        area = self.card.card_rect()
        return image.pixelColor(int(area.center().x() * ratio),
                                int((area.top() + 6) * ratio))

    def test_card_sky_follows_the_local_time(self):
        self.card.set_active(True)
        self.card.set_time("12:30", "12月24日 周四", "UTC+09:00", False)
        self.assertEqual(self.card.clock.text(), "12:30")
        day = self._sky_pixel()
        self.card.set_time("23:30", "12月24日 周四", "UTC+09:00", False)
        night = self._sky_pixel()
        self.assertGreater(day.lightness(), night.lightness() + 40)
        # An unknown time must still draw something.
        self.card.set_time("—", "", "—", False)
        self._sky_pixel()

    def test_each_card_shows_the_date_of_its_own_place(self):
        window = MagicMock()
        controller = SimpleNamespace(window=window)
        now = datetime(2026, 12, 31, 20, 5, tzinfo=timezone.utc)
        for prefix, name in (("china", "Asia/Shanghai"),
                             ("usa", "America/Los_Angeles")):
            claude_tool.Controller._update_clock(controller, prefix, name, now)
        self.assertEqual(
            [call.args[:3] for call in window.set_clock.call_args_list],
            [("china", "04:05", "1月1日 周五"),
             ("usa", "12:05", "12月31日 周四")])
        self.card.set_time("04:05", "1月1日 周五", "UTC+08:00", False)
        self.assertEqual(self.card.date_label.text(), "1月1日 周五")

    def test_unknown_time_shows_no_date(self):
        window = MagicMock()
        claude_tool.Controller._update_clock(
            SimpleNamespace(window=window), "usa", "Not/AZone",
            datetime.now(timezone.utc))
        window.set_clock.assert_called_once_with("usa", "—", "", "—", False)

    def test_scene_is_only_redrawn_when_the_minute_changes(self):
        self.card.set_time("12:30", "12月24日 周四", "", False)
        with patch("claude_tool.sky.paint_sky", wraps=sky.paint_sky) as paint:
            for _ in range(3):
                self.card.set_time("12:30", "12月24日 周四", "", False)
                self.card.grab()
            self.assertEqual(paint.call_count, 1)
            self.card.set_time("12:31", "12月24日 周四", "", False)
            self.card.grab()
            self.assertEqual(paint.call_count, 2)

    def test_card_states_and_input(self):
        card = self.card
        clicks = []
        card.clicked.connect(lambda: clicks.append(True))
        card.show()
        self.app.processEvents()
        self.assertEqual(card.action_label.text(), "切换")
        QTest.mouseClick(card, Qt.LeftButton, pos=card.card_rect().center())
        QTest.keyClick(card, Qt.Key_Return)
        QTest.keyClick(card, Qt.Key_Space)
        self.assertEqual(len(clicks), 3)
        # The room for ring and shadow is not part of the button.
        QTest.mouseClick(card, Qt.LeftButton, pos=card.rect().bottomLeft())
        self.assertEqual(len(clicks), 3)

        card.set_pending(True)
        self.assertEqual(card.action_label.text(), "切换中")
        self.assertTrue(card._sweep_timer.isActive())
        card.hide()
        self.assertFalse(card._sweep_timer.isActive())
        card.set_pending(False)
        card.set_outdated(True)
        self.assertEqual(card.action_label.text(), "重新切换")
        card.set_active(True)
        self.assertEqual(card.action_label.text(), "")
        self.assertIn("当前模式", card.accessibleName())
        card.show()
        QTest.mouseClick(card, Qt.LeftButton, pos=card.card_rect().center())
        self.assertEqual(len(clicks), 3)


class WordingTests(unittest.TestCase):

    def test_reasons_read_naturally(self):
        for original, shown in (
                ("系统时区已变为 China Standard Time（应为 Tokyo Standard Time）",
                 "系统时区变回了北京时间"),
                ("系统时区已变为 UTC（应为 Tokyo Standard Time）", "系统时区变成了 UTC"),
                ("Edge 网页首选语言已变为 zh-CN", "网页语言变成了 zh-CN"),
                ("出口 IP 异常变化：当前 9.9.9.9（期望 8.8.8.8）",
                 "出口 IP 变成了 9.9.9.9"),
                ("无法确认出口 IP：远端检查超时", "查不到出口 IP，检测超时"),
                ("无法确认出口 IP，疑似代理断流", "查不到出口 IP，代理可能断了"),
                ("无法确认本地环境：检查超时", "读取系统时区和节点超时"),
                ("Clash 代理模式已变更为 direct", "Clash 切到了直连模式"),
                ("Clash 节点已变更为 US 01", "Clash 节点换成了 US 01"),
                ("读取系统时区/Edge 网页语言状态失败：拒绝访问。",
                 "读不到系统时区或网页语言\n拒绝访问"),
                ("以前没见过的原因。请重试。", "以前没见过的原因\n请重试")):
            self.assertEqual(ui_text.reason(original), shown)

    def test_guard_still_sees_the_original_texts(self):
        """The guard sorts failures by wording, so only the display changes."""
        self.assertTrue(runtime_guard._is_transient_remote_failure(
            "无法确认出口 IP，疑似代理断流"))
        self.assertFalse(runtime_guard._is_transient_remote_failure(
            "出口 IP 异常变化：当前 9.9.9.9（期望 8.8.8.8）"))
        self.assertTrue(runtime_guard._is_transient_local_failure(
            "读取系统时区/Edge 网页语言状态失败：x"))

    def test_failed_checks_name_one_or_count_many(self):
        items = [{"name": name, "status": "pass", "detail": "OK"}
                 for name in risk_check.ITEM_NAMES]
        report = {"items": items}
        self.assertEqual(ui_text.failed_checks(report), "")
        self.assertEqual(ui_text.failed_checks(None), "")
        items[2].update(status="risk", detail="46 分，低于 80 分。")
        self.assertEqual(ui_text.failed_checks(report),
                         "Claude AI 信任评分：46 分，低于 80 分")
        items[6]["status"] = "unknown"
        self.assertEqual(ui_text.failed_checks(report), "2 项检测没有通过")


class CheckProgressTests(unittest.TestCase):

    def test_progress_counts_every_check_once(self):
        """The strip and the "n/9" step rely on these numbers."""
        import concurrent.futures
        seen = []
        counter = risk_check._ProgressCounter(seen.append)
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            for checks in (1, 1, 1, 1, 3, 2):
                counter.watch(pool.submit(lambda: None), checks)
        self.assertEqual(sorted(seen), seen)
        self.assertEqual(seen[-1], len(risk_check.ITEM_NAMES))
        risk_check._ProgressCounter(None).watch(None, 1)

    def test_system_messages_keep_their_brackets_and_lose_error_numbers(self):
        self.assertEqual(
            ui_text.reason("[Errno 267] 无法以普通权限启动目标程序（目录名称无效。）"),
            "无法以普通权限启动目标程序（目录名称无效）")
        self.assertEqual(ui_text.plain("[WinError 5] 拒绝访问。"), "拒绝访问")

    def test_unanswered_udp_probe_is_never_named_as_the_cause(self):
        names = risk_check.ITEM_NAMES
        report = {"items": [
            {"name": names[7], "status": "unknown", "detail": "没有回应"}]}
        self.assertEqual(ui_text.failed_checks(report), "")
        report["items"].append(
            {"name": names[6], "status": "risk", "detail": "发现国内 DNS"})
        self.assertEqual(
            ui_text.failed_checks(report), "DNS 泄露检测：发现国内 DNS")


if __name__ == "__main__":
    unittest.main()
