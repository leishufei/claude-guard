"""Turn internal status texts into the short phrases the window shows.

The guard classifies failures by their original wording (see runtime_guard),
so those texts stay as they are and are only reworded for display here.
"""

import re

import risk_check

_MODES = {"rule": "规则模式", "direct": "直连模式"}

_REASONS = tuple((re.compile(pattern), text) for pattern, text in (
    (r"系统时区已变为 China Standard Time.*", "系统时区变回了北京时间"),
    (r"系统时区已变为 ([^（]+).*", r"系统时区变成了 \1"),
    (r"Edge 网页首选语言已变为 (.+)", r"网页语言变成了 \1"),
    (r"读取系统时区/Edge 网页语言状态失败：?", "读不到系统时区或网页语言\n"),
    (r"读取时区与 Edge 语言配置失败：", ""),
    (r"出口 IP 异常变化：当前 ([^（]+).*", r"出口 IP 变成了 \1"),
    (r"无法确认出口 IP：远端检查超时", "查不到出口 IP，检测超时"),
    (r"无法确认出口 IP，疑似代理断流", "查不到出口 IP，代理可能断了"),
    (r"无法确认启动基准 IP.*", "没有记录到启动时的出口 IP"),
    (r"无法确认远端环境：检查超时", "查不到出口 IP，检测超时"),
    (r"无法确认本地环境：检查超时", "读取系统时区和节点超时"),
    (r"Clash 节点已变更为 (.+)", r"Clash 节点换成了 \1"),
    (r"Clash TUN 内核已关闭|Clash Verge TUN 开关已关闭", "Clash 的 TUN 被关掉了"),
    (r"检测到系统代理被开启", "系统代理被打开了"),
    (r"Clash 状态异常：?", "读不到 Clash 的状态\n"),
    (r"未配置 Clash 目标节点", "还没有选择节点"),
    (r"未发现有效的独立保护会话", "Claude 没有经过安全启动"),
))


def plain(text):
    """One phrase per line, without closing full stops or ellipses."""
    text = re.sub(r"\[(?:Errno|WinError) \d+\] ?", "", str(text or ""))
    # System messages quoted in brackets end in their own full stop.
    text = re.sub(r"[。．.\s]+(?=[）)])", "", text)
    parts = re.split(r"[。\n]+", text)
    return "\n".join(
        part for part in (part.strip().rstrip("…；;") for part in parts)
        if part)


def reason(text):
    """Reword why Claude was cut off or a step failed."""
    text = str(text or "")
    mode = re.fullmatch(r"Clash 代理模式已变更为 (\w+)", text)
    if mode:
        return "Clash 切到了" + _MODES.get(mode[1], mode[1] + " 模式")
    for pattern, replacement in _REASONS:
        text = pattern.sub(replacement, text)
    return plain(text)


def failed_checks(report):
    """Name the one check that stopped the launch, or say how many did."""
    items = report.get("items") if isinstance(report, dict) else None
    failed = [entry for entry in items or []
              if isinstance(entry, dict) and entry.get("status") != "pass"
              and not risk_check.is_only_a_hint(entry)]
    if not failed:
        return ""
    if len(failed) > 1:
        return "{} 项检测没有通过".format(len(failed))
    return plain("{}：{}".format(
        failed[0].get("name", "未知项"), failed[0].get("detail", "没有通过")))
