"""Edge process lifecycle and the full region switch workflow."""

import json
import os
import re
import time
import winreg
from dataclasses import dataclass, field

import psutil

import win32util
from region_core import (
    APPLY_MUTEX_NAME, EDGE_ROOT, PROFILE_PATTERN, RegionService,
    _read_json_with_retry,
)

EDGE_PROCESS = "msedge.exe"
EDGE_PREFERENCES = "Preferences"


@dataclass
class BrowserSession:
    was_running: bool = False
    profiles: list = field(default_factory=list)


@dataclass
class BrowserProcessInfo:
    pid: int
    create_time: float
    executable: str


def find_edge():
    candidates = []
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(
                    root,
                    r"Software\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe") as key:
                value, _kind = winreg.QueryValueEx(key, "")
                if isinstance(value, str) and value:
                    candidates.append(value.strip('"'))
        except OSError:
            pass
    program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
    program_files_x86 = os.environ.get(
        "ProgramFiles(x86)", r"C:\Program Files (x86)")
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    candidates.extend([
        os.path.join(program_files_x86, "Microsoft", "Edge", "Application",
                     EDGE_PROCESS),
        os.path.join(program_files, "Microsoft", "Edge", "Application",
                     EDGE_PROCESS),
        os.path.join(local_app_data, "Microsoft", "Edge", "Application",
                     EDGE_PROCESS),
    ])
    for candidate in candidates:
        if (os.path.isfile(candidate)
                and os.path.basename(candidate).lower() == EDGE_PROCESS):
            return os.path.abspath(candidate)
    raise RuntimeError("未找到可验证的 Microsoft Edge 安装，请先安装或修复 Edge。")


def _normalize_user_data_path(path):
    expanded = os.path.abspath(path)
    try:
        resolved = os.path.realpath(expanded)
    except OSError:
        resolved = expanded
    return os.path.normcase(resolved.rstrip("\\"))


def _extract_user_data_dir(arguments):
    option = "--user-data-dir"
    value = None
    index = 1
    while index < len(arguments):
        argument = arguments[index]
        lower = argument.lower()
        directory = None
        if lower.startswith(option + "="):
            directory = argument[len(option) + 1:]
        elif lower == option:
            if (index + 1 >= len(arguments)
                    or arguments[index + 1].startswith("--")):
                raise RuntimeError(
                    "Edge 用户数据目录参数缺少有效路径，已停止自动退出。")
            index += 1
            directory = arguments[index]
        if directory is not None:
            stripped = directory.strip().strip('"')
            if not stripped:
                raise RuntimeError(
                    "Edge 用户数据目录参数缺少有效路径，已停止自动退出。")
            value = stripped
        index += 1
    return value


def _uses_isolated_user_data_dir(arguments, user_data_root):
    directory = _extract_user_data_dir(arguments)
    if directory is None:
        return False
    return (_normalize_user_data_path(directory)
            != _normalize_user_data_path(user_data_root))


def _has_isolated_edge_ancestor(process, user_data_root, _visited=None):
    if _visited is None:
        _visited = set()
    pid = getattr(process, "pid", None)
    if pid in _visited or len(_visited) >= 8:
        return False
    _visited.add(pid)
    try:
        parent = process.parent()
    except (psutil.NoSuchProcess, psutil.ZombieProcess, psutil.AccessDenied,
            AttributeError):
        return False
    if parent is None:
        return False
    try:
        parent_name = parent.name()
    except (psutil.NoSuchProcess, psutil.ZombieProcess, psutil.AccessDenied,
            AttributeError):
        return False
    if not isinstance(parent_name, str) or parent_name.lower() != EDGE_PROCESS:
        return False
    try:
        parent_cmdline = parent.cmdline()
    except (psutil.NoSuchProcess, psutil.ZombieProcess, psutil.AccessDenied,
            AttributeError):
        return False
    if not isinstance(parent_cmdline, (list, tuple)):
        return False
    try:
        if _uses_isolated_user_data_dir(parent_cmdline, user_data_root):
            return True
    except RuntimeError:
        return False
    return _has_isolated_edge_ancestor(parent, user_data_root, _visited)


def _is_missing_process_error(error, pid):
    code = getattr(error, "winerror", None)
    if code is None:
        code = getattr(error, "errno", None)
    return code == 87 or not psutil.pid_exists(pid)


def _pid_uses_isolated_user_data_dir(pid, user_data_root):
    try:
        process = psutil.Process(pid)
        command_line = process.cmdline()
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        return True
    except psutil.AccessDenied:
        return False
    try:
        if _uses_isolated_user_data_dir(command_line, user_data_root):
            return True
    except RuntimeError:
        return False
    return _has_isolated_edge_ancestor(process, user_data_root)


def is_edge_running(user_data_root=None):
    sid = win32util.current_sid()
    session = win32util.current_session_id()
    expected_root = os.path.abspath(user_data_root or EDGE_ROOT)
    for pid, name, _ppid in win32util.snapshot_processes():
        if (name or "").lower() != EDGE_PROCESS:
            continue
        try:
            if (win32util.process_session_id(pid) != session
                    or win32util.process_sid(pid) != sid):
                continue
            if _pid_uses_isolated_user_data_dir(pid, expected_root):
                continue
            return True
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
        except OSError as error:
            if _is_missing_process_error(error, pid):
                continue
            raise
    return False


class WindowsBrowserLifecycle:
    def __init__(self):
        self.sid = win32util.current_sid()
        self.session_id = win32util.current_session_id()
        self.executable = find_edge()
        self.user_data_root = os.path.abspath(EDGE_ROOT)
        self.checked_arguments = {}

    def processes(self):
        result = []
        for process in psutil.process_iter():
            try:
                info = process.as_dict(attrs=["pid", "name"])
                if (info["name"] or "").lower() != EDGE_PROCESS:
                    continue
                if "exe" not in info or "create_time" not in info:
                    info.update(process.as_dict(attrs=["exe", "create_time"]))
                pid = info["pid"]
                if (win32util.process_session_id(pid) != self.session_id
                        or win32util.process_sid(pid) != self.sid):
                    continue
                create_time = info["create_time"]
                if create_time is None:
                    continue
                if not self._is_managed_process(process, pid, create_time):
                    continue
                executable = info["exe"] or win32util.process_image_path(pid)
                if executable.lower() != self.executable.lower():
                    raise RuntimeError(
                        "检测到当前用户运行了其他路径的 Edge，请手动退出该浏览器后重试。")
                result.append(BrowserProcessInfo(pid, create_time, executable))
            except (psutil.NoSuchProcess, psutil.ZombieProcess):
                continue
            except psutil.AccessDenied as error:
                if psutil.pid_exists(process.pid):
                    raise RuntimeError(
                        "无法核对 Edge 进程身份，请手动完全退出 Edge 后重试。") from error
            except (FileNotFoundError, ProcessLookupError):
                continue
            except OSError as error:
                if _is_missing_process_error(error, process.pid):
                    continue
                raise RuntimeError(
                    "无法核对 Edge 进程身份，请手动完全退出 Edge 后重试。") from error
        return result

    def windows(self, processes):
        identifiers = {process.pid: process for process in processes}
        result = []
        for handle, pid in win32util.enum_visible_windows():
            process = identifiers.get(pid)
            if process is not None:
                result.append((handle, process))
        return result

    def active_profiles(self):
        return read_active_profiles(self.user_data_root)

    def close_for_switch(self, progress=None):
        initial = self.processes()
        session = BrowserSession(bool(initial), [])
        if not session.was_running:
            return session
        session.profiles = self.active_profiles()
        original_windows = self.windows(initial)
        stopped_background = False
        deadline = time.monotonic() + 19.0
        try:
            _notify(progress,
                    "正在关闭 Edge，请处理浏览器中尚未保存的页面或退出提示…")
            for window in original_windows:
                self._request_close(window)
            while self.windows(self.processes()):
                if time.monotonic() >= deadline - 3.0:
                    raise RuntimeError(
                        "Edge 仍有窗口或退出提示，请先处理后重试。")
                time.sleep(0.2)
            grace = min(deadline - 2.0, time.monotonic() + 1.5)
            while self.processes() and time.monotonic() < grace:
                time.sleep(0.15)
            remaining = self.processes()
            if self.windows(remaining):
                raise RuntimeError(
                    "Edge 在退出过程中重新打开了窗口，请先处理后重试。")
            for process in remaining:
                stopped_background = True
                self._stop_background(process)
            while self.processes():
                if time.monotonic() >= deadline:
                    raise RuntimeError(
                        "Edge 后台进程未能在限定时间内退出，请完全退出 Edge 后重试。")
                time.sleep(0.1)
            return session
        except Exception as error:
            try:
                current = self.windows(self.processes())
            except Exception:
                current = []
            current_keys = {(handle, process.pid, process.create_time)
                            for handle, process in current}
            closed_window = any(
                (handle, process.pid, process.create_time) not in current_keys
                for handle, process in original_windows)
            if closed_window or stopped_background:
                try:
                    self.restore(session)
                except Exception as restore_error:
                    raise RuntimeError(
                        "Edge 退出未完成：{} 已关闭窗口的恢复也未完成：{}".format(
                            error, restore_error)) from error
            raise RuntimeError(
                "Edge 退出未完成，尚未修改环境配置：" + str(error)) from error

    def restore(self, session):
        if session is None or not session.was_running:
            return
        failures = []
        directory = os.path.dirname(self.executable)
        for profile in session.profiles:
            try:
                win32util.start_process_with_explorer_token(
                    self.executable,
                    ["--restore-last-session",
                     "--profile-directory=" + profile],
                    directory)
            except Exception as error:
                failures.append(profile + "：" + str(error))
        if failures:
            raise RuntimeError(
                "部分 Edge 配置恢复失败：" + "；".join(failures))
        deadline = time.monotonic() + 10.0
        while not self.windows(self.processes()):
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    "已请求恢复 Edge，但未检测到浏览器启动窗口。请从桌面手动打开 Edge 并恢复上次会话。")
            time.sleep(0.1)

    def _request_close(self, window):
        handle, expected = window
        current = next(
            (process for process in self.processes()
             if process.pid == expected.pid), None)
        if not _same_process(current, expected):
            return
        owner = win32util.wintypes.DWORD()
        win32util.user32.GetWindowThreadProcessId(
            handle, win32util.ctypes.byref(owner))
        if (owner.value == current.pid
                and win32util.user32.IsWindowVisible(handle)
                and not win32util.post_close(handle)):
            raise RuntimeError(
                "无法向 Edge 窗口发送正常退出请求，请手动关闭浏览器后重试。")

    def _stop_background(self, expected):
        try:
            process = psutil.Process(expected.pid)
        except psutil.NoSuchProcess:
            return
        try:
            if not process.is_running() or process.status() == psutil.STATUS_ZOMBIE:
                return
            if abs(process.create_time() - expected.create_time) > 0.01:
                raise RuntimeError("Edge 后台进程身份发生变化，已停止清理。")
            if (win32util.process_session_id(expected.pid) != self.session_id
                    or win32util.process_sid(expected.pid) != self.sid
                    or win32util.process_image_path(expected.pid).lower()
                    != expected.executable.lower()):
                raise RuntimeError("Edge 后台进程身份发生变化，已停止清理。")
            if self.windows(self.processes()):
                raise RuntimeError("Edge 仍有可见窗口，已停止清理后台进程。")
            process.terminate()
            try:
                process.wait(timeout=2.0)
            except psutil.TimeoutExpired:
                raise RuntimeError("Edge 后台进程未能退出，请手动退出后重试。")
        except psutil.NoSuchProcess:
            return

    def _is_managed_process(self, process, pid, create_time):
        key = (pid, round(create_time, 3))
        if key in self.checked_arguments:
            return self.checked_arguments[key]
        try:
            command_line = process.cmdline()
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            return False
        except psutil.AccessDenied:
            return True
        user_data_root = getattr(
            self, "user_data_root", os.path.abspath(EDGE_ROOT))
        if (_uses_isolated_user_data_dir(command_line, user_data_root)
                or _has_isolated_edge_ancestor(process, user_data_root)):
            self.checked_arguments[key] = False
            return False
        self.checked_arguments[key] = True
        return True


def _same_process(first, second):
    return (first is not None
            and first.pid == second.pid
            and abs(first.create_time - second.create_time) <= 0.01
            and os.path.normcase(first.executable)
            == os.path.normcase(second.executable))


def _notify(progress, message):
    if progress:
        try:
            progress(message)
        except Exception:
            pass


def read_active_profiles(user_data_root):
    path = os.path.join(user_data_root, "Local State")
    try:
        _raw, state = _read_json_with_retry(path)
    except (OSError, RuntimeError, ValueError, RecursionError) as error:
        raise RuntimeError(
            "Edge 会话配置无法读取，已停止自动退出。请先用 Edge 修复配置。") from error
    if not isinstance(state, dict):
        raise RuntimeError("Edge 会话配置无法读取，已停止自动退出。请先用 Edge 修复配置。")
    profiles = state.get("profile")
    if not isinstance(profiles, dict):
        raise RuntimeError("无法识别 Edge 会话配置，已停止自动退出。")
    result = []
    active = profiles.get("last_active_profiles")
    if active is not None:
        if not isinstance(active, list):
            raise RuntimeError("Edge 活跃配置列表格式无效，已停止自动退出。")
        for name in active:
            _add_profile(result, name, user_data_root)
    last_used = profiles.get("last_used")
    _add_profile(result, last_used, user_data_root)
    if last_used in result:
        result.remove(last_used)
    result.append(last_used)
    return result


def _is_file_with_retry(path, retries=6, delay=0.015):
    parent = os.path.dirname(path)
    for attempt in range(retries + 1):
        if os.path.isfile(path):
            return True
        if attempt >= retries or not os.path.isdir(parent):
            return False
        time.sleep(delay * (attempt + 1))
    return False


def _add_profile(result, name, user_data_root):
    if (not isinstance(name, str)
            or not PROFILE_PATTERN.fullmatch(name)
            or not _is_file_with_retry(
                os.path.join(user_data_root, name, EDGE_PREFERENCES))):
        raise RuntimeError(
            "Edge 会话包含无法识别的配置，已停止自动退出。请手动保存会话后重试。")
    if name not in result:
        result.append(name)


class ClaudeGuardWorkflow:
    def __init__(self, service=None, browser=None, proxy=None,
                 region_resolver=None, region_store=None):
        self.service = service or RegionService()
        self.browser = browser or WindowsBrowserLifecycle()
        self.proxy = proxy
        self.region_resolver = region_resolver
        self.region_store = region_store
        self.last_region = None

    def _target_node(self):
        if self.proxy is not None:
            return self.proxy.get_target_node()
        import risk_check
        return str(risk_check.load_settings().get("targetNode") or "").strip()

    def _resolve_region(self, progress):
        """Locate the target node's exit after Clash routes through it."""
        node = self._target_node()
        if self.region_resolver is not None:
            return self.region_resolver(node, progress)
        import risk_check
        import target_region
        return target_region.resolve_for_switch(
            node, risk_check._clash_mixed_port(), progress)

    def _store(self):
        if self.region_store is not None:
            return self.region_store
        import target_region
        return target_region

    def apply(self, mode, progress=None):
        handle = win32util.create_mutex(APPLY_MUTEX_NAME)
        try:
            if not win32util.acquire_mutex(handle, 0):
                raise RuntimeError("另一个环境切换正在进行，请稍后重试。")
            try:
                return self._apply_locked(mode, progress)
            finally:
                win32util.release_mutex(handle)
        finally:
            win32util.close_handle(handle)

    def _apply_locked(self, mode, progress):
        proxy_snapshot = None
        if mode == "usa" and self.proxy is not None:
            _notify(progress, "正在检查 Clash 与目标节点…")
            proxy_snapshot = self.proxy.prepare_usa()
        elif mode == "china" and self.proxy is not None:
            try:
                _notify(progress, "正在检查 Clash 状态以关闭代理并切回规则模式…")
                proxy_snapshot = self.proxy.prepare_china()
            except Exception:
                proxy_snapshot = None
        browser_session = self.browser.close_for_switch(progress)
        failure = None
        proxy_applied = False
        previous_region = None
        region_saved = False
        try:
            if proxy_snapshot is not None:
                if mode == "usa":
                    _notify(progress, "正在设置 Clash 全局目标节点、关闭系统代理并开启 TUN…")
                    self.proxy.apply_usa(proxy_snapshot)
                else:
                    _notify(progress, "正在关闭 Clash 系统代理与 TUN 并切回规则模式…")
                    self.proxy.apply_china(proxy_snapshot)
                proxy_applied = True
            profile = None
            if mode == "usa":
                from region_core import RegionProfile
                _notify(progress, "正在经目标节点实测出口所在地区…")
                region = self._resolve_region(progress)
                profile = RegionProfile.for_region(region)
                _notify(progress, "出口地区：{}，正在设置{}时区与{}网页语言…".format(
                    region.describe(), region.place,
                    self._store().language_label(region.languages)))
                previous_region = self._store().applied_region()
                self._store().save_applied_region(region)
                region_saved = True
                self.last_region = region
            else:
                _notify(progress, "正在保存时区与 Edge 网页语言…")
            self.service.apply(mode, profile)
        except Exception as error:
            failure = error
            if region_saved:
                try:
                    self._store().save_applied_region(
                        previous_region
                        if previous_region is not None
                        and previous_region.source != "default" else None)
                except Exception:
                    pass
                self.last_region = None
            if proxy_applied:
                try:
                    self.proxy.restore(proxy_snapshot)
                except Exception as rollback:
                    failure = RuntimeError(
                        "{} Clash 恢复失败：{}".format(error, rollback))
        try:
            if browser_session.was_running:
                _notify(progress, "正在以普通用户权限恢复 Edge 会话…")
            self.browser.restore(browser_session)
        except Exception as restore_error:
            if failure is None:
                prefix = "配置已保存，但 Edge 恢复未完成："
            else:
                prefix = "切换未完成：{} Edge 恢复也未完成：".format(failure)
            raise RuntimeError(prefix + str(restore_error)) from restore_error
        if failure is not None:
            raise RuntimeError(str(failure)) from failure
        return browser_session.was_running
