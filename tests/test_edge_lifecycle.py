"""Tests for Edge process snapshots during concurrent monitoring."""

import sys
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import edge_lifecycle


class BrowserProcessTests(unittest.TestCase):

    def setUp(self):
        self.browser = edge_lifecycle.WindowsBrowserLifecycle.__new__(
            edge_lifecycle.WindowsBrowserLifecycle)
        self.browser.sid = "test-user"
        self.browser.session_id = 1
        self.browser.executable = r"C:\Edge\msedge.exe"
        self.browser.checked_arguments = {}
        self.process = Mock()
        self.process.pid = 42
        self.snapshot = {
            "pid": 42,
            "name": "msedge.exe",
            "exe": self.browser.executable,
            "create_time": 123.0,
        }
        self.process.info = self.snapshot.copy()
        self.process.as_dict.return_value = self.snapshot.copy()
        self.process.cmdline.return_value = [self.browser.executable]
        contexts = ExitStack()
        self.addCleanup(contexts.close)
        contexts.enter_context(patch.object(
            edge_lifecycle.psutil, "process_iter",
            return_value=iter([self.process])))
        contexts.enter_context(patch.object(
            edge_lifecycle.win32util, "process_session_id", return_value=1))
        contexts.enter_context(patch.object(
            edge_lifecycle.win32util, "process_sid", return_value="test-user"))

    def test_concurrent_scan_replaces_info_during_identity_check(self):
        def read_sid(pid):
            self.process.info = {
                "pid": pid, "name": "msedge.exe",
                "exe": self.browser.executable,
            }
            return "test-user"

        with patch.object(edge_lifecycle.win32util, "process_sid",
                          side_effect=read_sid):
            result = self.browser.processes()

        self.assertEqual(result, [edge_lifecycle.BrowserProcessInfo(
            42, 123.0, self.browser.executable)])

    def test_concurrent_scan_replaces_info_before_iteration(self):
        self.process.info = {"pid": 42, "name": "msedge.exe"}
        with patch.object(edge_lifecycle.win32util, "process_sid",
                          return_value="test-user"):
            result = self.browser.processes()

        self.assertEqual(result, [edge_lifecycle.BrowserProcessInfo(
            42, 123.0, self.browser.executable)])

    def test_exited_process_is_skipped(self):
        self.process.as_dict.side_effect = edge_lifecycle.psutil.NoSuchProcess(42)
        self.assertEqual(self.browser.processes(), [])

    def test_isolated_user_data_dir_process_is_ignored(self):
        self.browser.user_data_root = r"C:\Users\alice\AppData\Local\Microsoft\Edge\User Data"
        self.process.cmdline.return_value = [
            self.browser.executable,
            "--headless",
            r"--user-data-dir=C:\Users\alice\AppData\Local\Temp\playwright_chromiumdev_profile-abc",
        ]
        self.assertEqual(self.browser.processes(), [])
        # Cached decision remains skipped on subsequent polls.
        self.assertEqual(self.browser.processes(), [])

    def test_isolated_user_data_dir_two_arg_form_is_ignored(self):
        self.browser.user_data_root = r"C:\Users\alice\AppData\Local\Microsoft\Edge\User Data"
        self.process.cmdline.return_value = [
            self.browser.executable,
            "--user-data-dir",
            r"C:\Temp\custom-edge-profile",
        ]
        self.assertEqual(self.browser.processes(), [])

    def test_default_user_data_dir_is_still_managed(self):
        self.browser.user_data_root = r"C:\Users\alice\AppData\Local\Microsoft\Edge\User Data"
        self.process.cmdline.return_value = [
            self.browser.executable,
            r"--user-data-dir=C:\Users\alice\AppData\Local\Microsoft\Edge\User Data\\",
        ]
        result = self.browser.processes()
        self.assertEqual(result, [edge_lifecycle.BrowserProcessInfo(
            42, 123.0, self.browser.executable)])

    def test_child_of_isolated_edge_is_ignored(self):
        self.browser.user_data_root = r"C:\Users\alice\AppData\Local\Microsoft\Edge\User Data"
        parent = Mock()
        parent.pid = 41
        parent.name.return_value = "msedge.exe"
        parent.cmdline.return_value = [
            self.browser.executable,
            r"--user-data-dir=C:\Temp\playwright_profile",
        ]
        self.process.parent.return_value = parent
        self.process.cmdline.return_value = [self.browser.executable, "--type=renderer"]
        self.assertEqual(self.browser.processes(), [])

    def test_missing_user_data_dir_value_still_raises(self):
        self.browser.user_data_root = r"C:\Users\alice\AppData\Local\Microsoft\Edge\User Data"
        self.process.cmdline.return_value = [
            self.browser.executable,
            "--user-data-dir=",
        ]
        with self.assertRaises(RuntimeError):
            self.browser.processes()

    def test_transient_win32_error_87_is_skipped(self):
        with patch.object(edge_lifecycle.win32util, "process_session_id",
                          side_effect=OSError(87, "无法读取进程会话。")):
            self.assertEqual(self.browser.processes(), [])


class IsEdgeRunningTests(unittest.TestCase):

    def test_ignores_isolated_profile_and_detects_default_profile(self):
        root = r"C:\Users\alice\AppData\Local\Microsoft\Edge\User Data"
        isolated = Mock()
        isolated.pid = 100
        isolated.cmdline.return_value = [
            r"C:\Edge\msedge.exe",
            "--headless",
            r"--user-data-dir=C:\Temp\playwright_chromiumdev_profile-xyz",
        ]
        default_proc = Mock()
        default_proc.pid = 200
        default_proc.cmdline.return_value = [r"C:\Edge\msedge.exe"]

        with (
            patch.object(edge_lifecycle.win32util, "current_sid", return_value="u1"),
            patch.object(edge_lifecycle.win32util, "current_session_id", return_value=1),
            patch.object(edge_lifecycle.win32util, "process_session_id", return_value=1),
            patch.object(edge_lifecycle.win32util, "process_sid", return_value="u1"),
        ):
            with (
                patch.object(edge_lifecycle.win32util, "snapshot_processes",
                             return_value=[(100, "msedge.exe", 1)]),
                patch.object(edge_lifecycle.psutil, "Process", return_value=isolated),
            ):
                self.assertFalse(edge_lifecycle.is_edge_running(root))

            with (
                patch.object(edge_lifecycle.win32util, "snapshot_processes",
                             return_value=[(100, "msedge.exe", 1), (200, "msedge.exe", 1)]),
                patch.object(edge_lifecycle.psutil, "Process",
                             side_effect=lambda pid: isolated if pid == 100 else default_proc),
            ):
                self.assertTrue(edge_lifecycle.is_edge_running(root))

    def test_skips_process_exiting_with_error_87(self):
        with (
            patch.object(edge_lifecycle.win32util, "current_sid", return_value="u1"),
            patch.object(edge_lifecycle.win32util, "current_session_id", return_value=1),
            patch.object(edge_lifecycle.win32util, "snapshot_processes",
                         return_value=[(300, "msedge.exe", 1)]),
            patch.object(edge_lifecycle.win32util, "process_session_id",
                         side_effect=OSError(87, "无法读取进程会话。")),
        ):
            self.assertFalse(edge_lifecycle.is_edge_running())


if __name__ == "__main__":
    unittest.main()
