"""PySide6 desktop UI for Claude Guard."""

import ctypes
import os
import sys
import threading
import traceback
from ctypes import wintypes
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import (
    QAbstractNativeEventFilter, QEasingCurve, QEvent, QMargins, QObject, QPointF, QRectF, QSize, Qt,
    QThread, QTimer, QVariantAnimation, Signal,
)
from PySide6.QtGui import (
    QAction, QBrush, QColor, QConicalGradient, QFont, QFontDatabase, QFontMetrics, QIcon,
    QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QProxyStyle, QPushButton,
    QScrollArea, QSizePolicy, QStyle, QStyledItemDelegate, QSystemTrayIcon, QVBoxLayout, QWidget,
)
from zoneinfo import ZoneInfo

import claude_desktop
import risk_check
import sky
import startup as startup_tasks
import target_region
import ui_text
import win32util
from clash_proxy import ClashProxySwitch, read_proxy_server
from edge_lifecycle import WindowsBrowserLifecycle
from region_core import (
    CHINA_TZ, USA_TZ, RegionProfile, RegionService,
)

APP_TITLE = "Claude Guard"
APP_USER_MODEL_ID = "ClaudeGuard.App"
APP_DIR = Path(__file__).resolve().parent
ASSETS_DIR = (
    Path(sys._MEIPASS)
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS")
    else APP_DIR.parent / "assets"
)
ICON_PATH = ASSETS_DIR / "App.ico"
FONTS_DIR = ASSETS_DIR / "fonts"
LOCAL_DIR = Path(os.environ.get("LOCALAPPDATA", "")) / "ClaudeGuard"
ERROR_LOG = LOCAL_DIR / "error.log"
INSTANCE_PREFIX = "ClaudeGuard.Instance."
_FONTS_LOADED = False


def _ensure_app_fonts():
    """Load the bundled Figtree and Noto Sans SC fonts into Qt."""
    global _FONTS_LOADED
    if _FONTS_LOADED or QApplication.instance() is None:
        return
    _FONTS_LOADED = True
    if FONTS_DIR.is_dir():
        for font_file in sorted(FONTS_DIR.glob("*.ttf")):
            QFontDatabase.addApplicationFont(str(font_file))
    QFont.insertSubstitutions(
        "Figtree", ["Noto Sans SC", "Microsoft YaHei UI", "Segoe UI"])


FONT_UI = '"Figtree", "Noto Sans SC", "Microsoft YaHei UI", "Segoe UI"'

PALETTE = {
    "window": "#fbfbfa",
    "surface": "#ffffff",
    "surface_muted": "#f3f2f0",
    "border": "#ececea",
    "border_strong": "#d9dadd",
    "control": "#b9bcc2",
    "ink": "#17191d",
    "ink_soft": "#2c2f36",
    "text_muted": "#636871",
    "text_disabled": "#a3a7ae",
    "accent": "#1b62c9",
    "accent_deep": "#144a9a",
    "accent_soft": "#e9f0fb",
    "success": "#23774a",
    "warning": "#8a5a00",
    "danger": "#c0362c",
}


QSS = f"""
QWidget {{ font-family: {FONT_UI}; font-size: 13px; color: {PALETTE["ink"]}; }}
QMainWindow, QScrollArea, QWidget#Root, QMessageBox {{ background: {PALETTE["window"]}; }}
QScrollArea {{ border: none; }}
QFrame#Rule {{ background: {PALETTE["border"]}; border: none; }}
QLabel#StateTitle {{ font-size: 25px; font-weight: 600; }}
QLabel#StateTitle[tone="danger"] {{ color: {PALETTE["danger"]}; }}
QLabel#FormError {{ color: {PALETTE["danger"]}; }}
QLabel#CardTitle {{ font-size: 16px; font-weight: 600; color: #ffffff; }}
QLabel#CardAction {{ color: #ffffff; }}
QLabel#Clock {{ font-size: 54px; font-weight: 500; color: #ffffff; }}
QLabel#ClockDate {{ font-size: 15px; font-weight: 500; color: #ffffff; }}
QLabel#Reason {{ font-weight: 600; }}
QLabel#Reason[error="true"] {{ color: {PALETTE["danger"]}; }}
QLabel#RowName {{ color: {PALETTE["text_muted"]}; }}
QLabel#AuditDetail, QLabel#ProcMeta {{ font-size: 12px; color: {PALETTE["text_muted"]}; }}
QLabel#StatePass {{ color: {PALETTE["success"]}; }}
QLabel#StateRisk {{ font-weight: 600; color: {PALETTE["danger"]}; }}
QLabel#StateUnknown {{ font-weight: 600; color: {PALETTE["warning"]}; }}
QLabel#RiskName:disabled, QLabel#AuditDetail:disabled, QLabel#StatePass:disabled, QLabel#StateRisk:disabled, QLabel#StateUnknown:disabled {{ color: {PALETTE["text_disabled"]}; }}
QFrame#SettingsPanel {{ background: {PALETTE["surface"]}; border: none; border-left: 1px solid {PALETTE["border"]}; }}
QLabel#PanelTitle {{ font-size: 17px; font-weight: 600; }}
QLabel#FieldLabel {{ color: {PALETTE["text_muted"]}; }}
QLabel#ScrollHint {{ background: {PALETTE["surface"]}; border: 1px solid {PALETTE["border_strong"]}; border-radius: 14px; }}
QPushButton {{ border-radius: 10px; padding: 0 18px; }}
QPushButton#PrimaryBtn {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {PALETTE["ink_soft"]}, stop:1 {PALETTE["ink"]}); color: {PALETTE["surface"]}; border: 1px solid {PALETTE["ink"]}; font-weight: 600; }}
QPushButton#PrimaryBtn:hover {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #434751, stop:1 {PALETTE["ink_soft"]}); }}
QPushButton#PrimaryBtn:pressed {{ background: {PALETTE["ink"]}; }}
QPushButton#PrimaryBtn:disabled {{ background: #9b9ea4; border-color: #9b9ea4; }}
QPushButton#OutlineBtn {{ background: {PALETTE["surface"]}; border: 1px solid {PALETTE["border_strong"]}; font-weight: 600; }}
QPushButton#OutlineBtn:hover {{ border-color: {PALETTE["control"]}; }}
QPushButton#OutlineBtn:pressed {{ background: {PALETTE["surface_muted"]}; }}
QPushButton#OutlineBtn:disabled {{ color: {PALETTE["text_disabled"]}; border-color: {PALETTE["border"]}; }}
QPushButton#PrimaryBtn:focus, QPushButton#OutlineBtn:focus {{ border: 2px solid {PALETTE["accent"]}; padding: 0 17px; }}
QPushButton#LinkBtn {{ background: transparent; color: {PALETTE["accent"]}; border: none; padding: 0; }}
QPushButton#LinkBtn:hover {{ color: {PALETTE["accent_deep"]}; }}
QPushButton#LinkBtn:focus {{ color: {PALETTE["accent_deep"]}; text-decoration: underline; }}
QPushButton#LinkBtn:disabled {{ color: {PALETTE["text_disabled"]}; }}
QPushButton#CloseBtn {{ background: transparent; border: 1px solid transparent; border-radius: 8px; padding: 0; }}
QPushButton#CloseBtn:hover {{ background: {PALETTE["surface_muted"]}; }}
QPushButton#CloseBtn:focus {{ border-color: {PALETTE["accent"]}; }}
QFrame#Segments {{ background: {PALETTE["surface_muted"]}; border: none; border-radius: 10px; }}
QPushButton#Segment {{ background: transparent; border: 1px solid transparent; border-radius: 8px; color: {PALETTE["text_muted"]}; padding: 0 9px; }}
QPushButton#Segment:hover {{ color: {PALETTE["ink"]}; }}
QPushButton#Segment:checked {{ background: {PALETTE["surface"]}; color: {PALETTE["ink"]}; border-color: {PALETTE["border_strong"]}; font-weight: 600; }}
QPushButton#Segment:focus {{ border-color: {PALETTE["accent"]}; }}
QLineEdit {{ background: {PALETTE["surface"]}; border: 1px solid {PALETTE["border_strong"]}; border-radius: 10px; padding: 0 12px; min-height: 36px; max-height: 36px; selection-background-color: {PALETTE["accent"]}; }}
QLineEdit:focus {{ border: 2px solid {PALETTE["accent"]}; padding: 0 11px; }}
QListWidget#NodeList {{ background: transparent; border: none; outline: none; }}
QListWidget#NodeList QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0; }}
QListWidget#NodeList QScrollBar::handle:vertical {{ background: {PALETTE["border_strong"]}; border-radius: 4px; min-height: 32px; }}
QListWidget#NodeList QScrollBar::handle:vertical:hover {{ background: {PALETTE["control"]}; }}
QListWidget#NodeList QScrollBar::add-line, QListWidget#NodeList QScrollBar::sub-line {{ height: 0; }}
QListWidget#NodeList QScrollBar::add-page, QListWidget#NodeList QScrollBar::sub-page {{ background: transparent; }}
QMessageBox QLabel#qt_msgbox_label {{ font-size: 16px; font-weight: 600; min-width: 320px; }}
QMessageBox QLabel#qt_msgbox_informativelabel {{ color: {PALETTE["text_muted"]}; }}
QToolTip {{ background: {PALETTE["surface"]}; color: {PALETTE["ink"]}; border: 1px solid {PALETTE["border_strong"]}; padding: 4px 6px; }}
"""


def write_error(error):
    try:
        LOCAL_DIR.mkdir(parents=True, exist_ok=True)
        with open(ERROR_LOG, "a", encoding="utf-8") as file:
            file.write(datetime.now().astimezone().isoformat() + "\n")
            file.write("".join(traceback.format_exception(
                type(error), error, error.__traceback__)))
            file.write("\n")
        return str(ERROR_LOG)
    except OSError:
        return "无法写入错误记录"


def _close_icon():
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(PALETTE["ink"]), 2.6)
    pen.setCapStyle(Qt.RoundCap)
    painter.setPen(pen)
    painter.drawLine(8, 8, 24, 24)
    painter.drawLine(24, 8, 8, 24)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


def _match_title_bar(window):
    """Give the native title bar the window colour (Windows 11 only)."""
    if sys.platform != "win32":
        return
    try:
        set_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
        handle = wintypes.HWND(int(window.winId()))
        for attribute, name in ((35, "window"), (36, "ink")):
            color = QColor(PALETTE[name])
            value = wintypes.DWORD(
                color.red() | color.green() << 8 | color.blue() << 16)
            set_attribute(handle, wintypes.DWORD(attribute),
                          ctypes.byref(value), ctypes.sizeof(value))
    except (AttributeError, OSError):
        pass


def _label(text, name, parent=None):
    value = QLabel(text, parent)
    value.setObjectName(name)
    value.setWordWrap(True)
    value.setMinimumWidth(0)
    return value


def _repolish(widget, obj_name=None):
    if obj_name is not None:
        widget.setObjectName(obj_name)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def _clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())


def _invalidate_layout_tree(root):
    """Invalidate nested child layouts bottom-up so cached heightForWidth resets."""
    for child in reversed(root.findChildren(QWidget)):
        child.updateGeometry()
        layout = child.layout()
        if layout is not None:
            layout.invalidate()
            layout.activate()
    root.updateGeometry()
    layout = root.layout()
    if layout is not None:
        layout.invalidate()
        layout.activate()


class GuardStyle(QProxyStyle):
    """Keep stylesheet focus borders without native dotted focus rectangles."""

    def drawPrimitive(self, element, option, painter, widget=None):
        if (element == QStyle.PE_FrameFocusRect
                and isinstance(widget, (QPushButton, QCheckBox, QListWidget))):
            return
        super().drawPrimitive(element, option, painter, widget)


def _animate(widget, setter, duration):
    """Return a 0..1 animation bound to ``setter``.

    It finishes at once when the user turned system animations off.
    """
    animation = QVariantAnimation(widget)
    animation.setEasingCurve(QEasingCurve.OutCubic)
    animation.setDuration(
        duration if widget.style().styleHint(
            QStyle.SH_Widget_Animation_Duration, None, widget) else 0)
    animation.valueChanged.connect(setter)
    return animation


def _glide(animation, start, end):
    animation.stop()
    animation.setStartValue(float(start))
    animation.setEndValue(float(end))
    animation.start()


class ToggleCheckBox(QCheckBox):
    """Full-width row with the text on the left and a switch on the right."""

    _TRACK = QSize(36, 20)

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def sizeHint(self):
        width = self.fontMetrics().horizontalAdvance(self.text())
        return QSize(width + 16 + self._TRACK.width(), 28)

    def minimumSizeHint(self):
        return self.sizeHint()

    def hitButton(self, position):
        return self.rect().contains(position)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        enabled, checked = self.isEnabled(), self.isChecked()
        painter.setPen(QColor(
            PALETTE["ink"] if enabled else PALETTE["text_disabled"]))
        painter.drawText(
            self.rect().adjusted(0, 0, -self._TRACK.width() - 12, 0),
            Qt.AlignVCenter | Qt.AlignLeft, self.text())

        track = QRectF(
            self.width() - self._TRACK.width() - 2,
            (self.height() - self._TRACK.height()) / 2,
            self._TRACK.width(), self._TRACK.height())
        if self.hasFocus():
            painter.setPen(QPen(QColor(PALETTE["accent"]), 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(track.adjusted(-2, -2, 2, 2), 12, 12)
        color = (PALETTE["border_strong"] if not enabled
                 else PALETTE["accent"] if checked else PALETTE["control"])
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(color))
        painter.drawRoundedRect(track, 10, 10)
        painter.setBrush(QColor(PALETTE["surface"]))
        center = track.right() - 10 if checked else track.left() + 10
        painter.drawEllipse(QPointF(center, track.center().y()), 7.5, 7.5)
        painter.end()


class NodeDelegate(QStyledItemDelegate):
    """Radio row: node name, plus a second line when its region is refused."""

    NOTE_ROLE = Qt.UserRole + 1

    def sizeHint(self, option, index):
        return QSize(0, 54 if index.data(self.NOTE_ROLE) else 40)

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        selected = bool(option.state & QStyle.State_Selected)
        rect = QRectF(option.rect).adjusted(1, 1, -1, -1)
        if selected or option.state & QStyle.State_MouseOver:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(
                PALETTE["accent_soft" if selected else "surface_muted"]))
            painter.drawRoundedRect(rect, 8, 8)
        view = option.widget
        if view is not None and view.hasFocus() and view.currentIndex() == index:
            painter.setPen(QPen(QColor(PALETTE["accent"]), 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(rect, 8, 8)

        dot = QPointF(rect.left() + 18, rect.center().y())
        painter.setPen(QPen(QColor(
            PALETTE["accent" if selected else "control"]),
            5 if selected else 1.5))
        painter.setBrush(QColor(PALETTE["surface"]))
        radius = 5.5 if selected else 7.5
        painter.drawEllipse(dot, radius, radius)

        note = index.data(self.NOTE_ROLE)
        text_rect = rect.adjusted(36, 6 if note else 0, -10, -6 if note else 0)
        painter.setPen(QColor(PALETTE["text_muted" if note else "ink"]))
        painter.setFont(option.font)
        painter.drawText(
            text_rect, Qt.AlignLeft | (Qt.AlignTop if note else Qt.AlignVCenter),
            QFontMetrics(option.font).elidedText(
                index.data(), Qt.ElideRight, int(text_rect.width())))
        if note:
            font = QFont(option.font)
            font.setPixelSize(12)
            painter.setFont(font)
            painter.setPen(QColor(PALETTE["warning"]))
            painter.drawText(text_rect, Qt.AlignLeft | Qt.AlignBottom, note)
        painter.restore()


class NodeList(QListWidget):
    """Single-choice list of Clash nodes."""

    SEARCH_THRESHOLD = 8

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("NodeList")
        self.setAccessibleName("目标节点")
        self.setItemDelegate(NodeDelegate(self))
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMinimumHeight(72)

    def node(self):
        item = self.currentItem()
        return item.text().strip() if item is not None else ""

    def nodes(self):
        return [self.item(row).text() for row in range(self.count())]

    def select(self, node):
        """Select ``node``; anything unknown clears the selection."""
        names = self.nodes()
        self.setCurrentRow(names.index(node) if node in names else -1)
        if self.currentItem() is not None:
            self.scrollToItem(self.currentItem())

    def set_nodes(self, nodes, selected=""):
        names = list(nodes or [])
        if selected and selected not in names:
            names.insert(0, selected)
        blocked = self.blockSignals(True)
        self.clear()
        for name in names:
            item = QListWidgetItem(name, self)
            item.setToolTip(name)
            try:
                target_region.infer_from_node_name(name)
            except target_region.TargetRegionError:
                item.setData(NodeDelegate.NOTE_ROLE, "这个地区不能用于 Claude")
        self.select(selected)
        self.blockSignals(blocked)
        self.viewport().update()

    def set_filter(self, text):
        needle = text.strip().lower()
        for row in range(self.count()):
            item = self.item(row)
            item.setHidden(needle not in item.text().lower())
        self.viewport().update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if any(not self.item(row).isHidden() for row in range(self.count())):
            return
        painter = QPainter(self.viewport())
        painter.setPen(QColor(PALETTE["text_muted"]))
        painter.drawText(
            self.viewport().rect().adjusted(8, 8, -8, -8),
            Qt.AlignTop | Qt.AlignLeft | Qt.TextWordWrap,
            "没有匹配的节点" if self.count()
            else "没有读到节点\n请确认 Clash 已打开，再刷新一次")
        painter.end()


class ElidedLabel(QLabel):
    """Single-line label that elides on paint and keeps the full text."""

    def __init__(self, text, name, parent=None):
        super().__init__(text, parent)
        self.setObjectName(name)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

    def minimumSizeHint(self):
        return QSize(0, super().minimumSizeHint().height())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.setFont(self.font())
        painter.drawText(
            self.rect(), Qt.AlignVCenter | Qt.AlignLeft,
            self.fontMetrics().elidedText(
                self.text(), Qt.ElideRight, self.width()))
        painter.end()


def _button(text, name, height=32):
    button = QPushButton(text)
    button.setObjectName(name)
    button.setFixedHeight(height)
    button.setCursor(Qt.PointingHandCursor)
    button.setFocusPolicy(Qt.TabFocus)
    return button


def _date_text(moment):
    """``12月24日 周四``, spelled out here because strftime needs a locale."""
    return "{}月{}日 周{}".format(
        moment.month, moment.day, "一二三四五六日"[moment.weekday()])


def _rule(parent=None):
    rule = QFrame(parent)
    rule.setObjectName("Rule")
    rule.setFixedHeight(1)
    return rule


class InfoRow(QWidget):
    """One "name / value / actions" line in the main window."""

    INDENT = 80

    def __init__(self, name, value="", parent=None):
        super().__init__(parent)
        self.setFixedHeight(46)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        name_label = QLabel(name)
        name_label.setObjectName("RowName")
        name_label.setFixedWidth(self.INDENT)
        layout.addWidget(name_label)
        self.value_label = ElidedLabel(value, "RowValue")
        layout.addWidget(self.value_label, 1)

    def add_action(self, button):
        self.layout().addSpacing(16)
        self.layout().addWidget(button, 0, Qt.AlignVCenter)

    def text(self):
        return self.value_label.text()

    def set_text(self, text, tooltip=""):
        self.value_label.setText(text)
        self.value_label.setToolTip(tooltip or text)


class ProfileCard(QWidget):
    """Region choice painted as the sky over that place right now."""

    clicked = Signal()

    # Room around the card for its ring and shadow; layouts must allow for it.
    INSET = QMargins(7, 7, 7, 17)
    HEIGHT = 172
    RADIUS = 18

    def __init__(self, title, place, detail="", rounded_hills=False,
                 parent=None):
        super().__init__(parent)
        self._title = title
        self._detail = detail
        self._rounded_hills = rounded_hills
        self._active = False
        self._pending = False
        self._outdated = False
        self._hovered = False
        self._keyboard_focus = False
        self._offset_text = ""
        self._daylight = False
        self._minutes = None
        self._scene_key = None
        self._scene_pixmap = None
        self._light = 0.0
        self._light_target = 0.0
        self._light_animation = _animate(self, self._set_light, 240)
        self._sweep = 0
        self._sweep_timer = QTimer(self)
        self._sweep_timer.setInterval(33)
        self._sweep_timer.timeout.connect(self._advance_sweep)
        self.setFixedHeight(
            self.HEIGHT + self.INSET.top() + self.INSET.bottom())
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFocusPolicy(Qt.StrongFocus)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(self.INSET + QMargins(18, 14, 18, 14))
        layout.setSpacing(0)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.title_label = ElidedLabel(f"{title} {place}", "CardTitle")
        top.addWidget(self.title_label, 1)
        self.action_label = QLabel()
        self.action_label.setObjectName("CardAction")
        top.addWidget(self.action_label)
        layout.addLayout(top)
        self.clock = QLabel("—")
        self.clock.setObjectName("Clock")
        if hasattr(QFont, "setFeature"):
            font = self.clock.font()
            font.setFeature(QFont.Tag("tnum"), 1)
            self.clock.setFont(font)
        # Less than the font asks for, so the date stays clear of the hills.
        self.clock.setFixedHeight(58)
        layout.addWidget(self.clock)
        self.date_label = QLabel()
        self.date_label.setObjectName("ClockDate")
        layout.addWidget(self.date_label)
        layout.addStretch(1)
        self._sync_tooltip()
        self._sync_action()

    def card_rect(self):
        return self.rect().marginsRemoved(self.INSET)

    def mouseReleaseEvent(self, event):
        if (not self._active
                and event.button() == Qt.LeftButton
                and self.card_rect().contains(event.position().toPoint())):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            if not self._active:
                self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def enterEvent(self, event):
        self._hovered = True
        self._sync_light()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self._sync_light()
        super().leaveEvent(event)

    def focusInEvent(self, event):
        # Returning to the window keeps whatever ring was there before.
        if event.reason() != Qt.ActiveWindowFocusReason:
            self._keyboard_focus = event.reason() in (
                Qt.TabFocusReason, Qt.BacktabFocusReason,
                Qt.ShortcutFocusReason)
        self.update()
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self.update()
        super().focusOutEvent(event)

    def changeEvent(self, event):
        if event.type() == QEvent.EnabledChange:
            self._sync_action()
        super().changeEvent(event)

    def set_region(self, title, place, detail=""):
        """Retitle the card for the region overseas mode will use."""
        self._title = title
        self._detail = detail
        self.title_label.setText(f"{title} {place}")
        self._sync_tooltip()
        self._sync_action()

    def set_time(self, clock_text, date_text, offset_text, daylight):
        """Show ``HH:MM`` with its date and move the sky to that time."""
        self.clock.setText(clock_text)
        self.date_label.setText(date_text)
        hours, separator, minutes = clock_text.partition(":")
        value = int(hours) * 60 + int(minutes) if separator else None
        if value != self._minutes:
            self._minutes = value
            self.update()
        self._offset_text = offset_text
        self._daylight = bool(daylight)
        self._sync_tooltip()

    def is_active(self):
        return self._active

    def set_active(self, active):
        self._active = bool(active)
        self._sync_action()

    def set_pending(self, pending):
        self._pending = bool(pending)
        self._sync_action()

    def set_outdated(self, outdated):
        """The mode was set up for another node and has to be redone."""
        self._outdated = bool(outdated)
        self._sync_action()

    def _sync_tooltip(self):
        offset = self._offset_text + ("，夏令时" if self._daylight else "")
        self.setToolTip("\n".join(
            part for part in (self._detail, offset) if part))

    def _sync_action(self):
        self.action_label.setText(
            "切换中" if self._pending else "" if self._active
            else "重新切换" if self._outdated else "切换")
        clickable = self.isEnabled() and not self._active
        self.setCursor(Qt.PointingHandCursor if clickable else Qt.ArrowCursor)
        self.setAccessibleName(
            f"{self._title}（当前模式）" if self._active
            else f"切换到{self._title}环境")
        self._sync_light()
        self._sync_sweep()

    def _sync_light(self):
        """The current card is fully lit; the other one wakes up on hover."""
        target = (1.0 if self._active or self._pending
                  else 0.7 if self._hovered and self.isEnabled() else 0.0)
        if target != self._light_target:
            self._light_target = target
            if self.isVisible():
                _glide(self._light_animation, self._light, target)
            else:
                self._light_animation.stop()
                self._set_light(target)
        self.update()

    def _set_light(self, value):
        self._light = float(value)
        self.update()

    def _advance_sweep(self):
        self._sweep = (self._sweep + 7) % 360
        self.update()

    def _sync_sweep(self):
        if self._pending and self.isVisible():
            self._sweep_timer.start()
        else:
            self._sweep_timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_sweep()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._sync_sweep()

    def _scene(self, size):
        """Rounded sky pixmap, redrawn once a minute or when resized."""
        ratio = self.devicePixelRatioF()
        key = (size.width(), size.height(), ratio, self._minutes)
        if key != self._scene_key:
            pixmap = QPixmap(size * ratio)
            pixmap.setDevicePixelRatio(ratio)
            pixmap.fill(Qt.transparent)
            rect = QRectF(0, 0, size.width(), size.height())
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.Antialiasing)
            hour = 12.0 if self._minutes is None else self._minutes / 60
            sky.paint_sky(painter, rect, hour, self._rounded_hills)
            mask = QPainterPath()
            mask.addRect(rect.adjusted(-1, -1, 1, 1))
            corners = QPainterPath()
            corners.addRoundedRect(rect, self.RADIUS, self.RADIUS)
            painter.setCompositionMode(QPainter.CompositionMode_DestinationOut)
            painter.fillPath(mask.subtracted(corners), Qt.black)
            painter.end()
            self._scene_key, self._scene_pixmap = key, pixmap
        return self._scene_pixmap

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        rect = self.card_rect()
        card = QRectF(rect)
        for step in range(11):
            spread = 7 - step
            painter.setBrush(QColor(18, 22, 40, round(3 + 4 * self._light)))
            painter.drawRoundedRect(
                card.adjusted(-spread, 8 - spread, spread, 8 + spread),
                self.RADIUS + spread, self.RADIUS + spread)
        ring = card.adjusted(-4, -4, 4, 4)
        pen = None
        if self._pending:
            sweep = QConicalGradient(ring.center(), -self._sweep)
            fade = QColor(PALETTE["ink"])
            fade.setAlpha(30)
            sweep.setColorAt(0.0, QColor(PALETTE["ink"]))
            sweep.setColorAt(0.45, fade)
            sweep.setColorAt(0.98, fade)
            sweep.setColorAt(1.0, QColor(PALETTE["ink"]))
            pen = QPen(QBrush(sweep), 2)
        elif self._keyboard_focus and self.hasFocus():
            pen = QPen(QColor(PALETTE["accent"]), 2)
        elif self._active:
            pen = QPen(QColor(PALETTE["ink"]), 2)
        if pen is not None:
            painter.setPen(pen)
            painter.setBrush(QColor(PALETTE["window"]))
            painter.drawRoundedRect(ring, self.RADIUS + 4, self.RADIUS + 4)
            painter.setPen(Qt.NoPen)
        painter.drawPixmap(rect.topLeft(), self._scene(rect.size()))
        if self._light < 1:
            painter.setBrush(QColor(20, 22, 32, round(105 * (1 - self._light))))
            painter.drawRoundedRect(card, self.RADIUS, self.RADIUS)
        painter.end()


class SettingsCard(QWidget):
    """Node and IP settings: a panel that slides in over the main window."""

    saved = Signal(dict)
    visibility_changed = Signal(bool)

    PANEL_WIDTH = 372
    MINIMUM_HEIGHT = 590

    _MODE_TIPS = {
        "auto": "每次启动前实测出口 IP，运行中变了就断网",
        "manual": "只允许你填写的固定公网 IPv4，对不上就断网",
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self._mode = "auto"
        self._saved_state = None
        self._discard_offered = False
        self._slide = 1.0
        self._slide_animation = _animate(self, self._set_slide, 260)
        self.setFocusPolicy(Qt.ClickFocus)

        self.panel = QFrame(self)
        self.panel.setObjectName("SettingsPanel")
        # Without this, clicks on empty panel areas would reach the scrim.
        self.panel.setAttribute(Qt.WA_NoMousePropagation, True)
        column = QVBoxLayout(self.panel)
        column.setContentsMargins(24, 18, 24, 20)
        column.setSpacing(0)

        header = QHBoxLayout()
        title = QLabel("节点与 IP 设置")
        title.setObjectName("PanelTitle")
        header.addWidget(title, 1)
        self.close_btn = _button("", "CloseBtn", 32)
        self.close_btn.setFixedWidth(32)
        self.close_btn.setIcon(_close_icon())
        self.close_btn.setAccessibleName("关闭设置")
        self.close_btn.clicked.connect(self.request_close)
        header.addWidget(self.close_btn)
        header.setContentsMargins(0, 0, -6, 0)
        column.addLayout(header)
        column.addSpacing(14)

        node_header = QHBoxLayout()
        node_label = QLabel("目标节点")
        node_label.setObjectName("FieldLabel")
        node_header.addWidget(node_label, 1)
        self.refresh_nodes_btn = _button("刷新节点", "LinkBtn", 24)
        node_header.addWidget(self.refresh_nodes_btn)
        column.addLayout(node_header)
        column.addSpacing(6)
        self.node_search = QLineEdit()
        self.node_search.setPlaceholderText("搜索节点")
        self.node_search.setAccessibleName("搜索节点")
        self.node_search.setClearButtonEnabled(True)
        self.node_search.hide()
        column.addWidget(self.node_search)
        column.addSpacing(4)
        self.node_list = NodeList()
        node_label.setBuddy(self.node_list)
        column.addWidget(self.node_list, 1)
        column.addSpacing(16)

        ip_label = QLabel("出口 IP")
        ip_label.setObjectName("FieldLabel")
        column.addWidget(ip_label)
        column.addSpacing(8)
        segments = QFrame()
        segments.setObjectName("Segments")
        segments.setFixedHeight(38)
        segment_layout = QHBoxLayout(segments)
        segment_layout.setContentsMargins(3, 3, 3, 3)
        segment_layout.setSpacing(2)
        self.auto_mode_btn = _button("自动识别", "Segment", 32)
        self.manual_mode_btn = _button("手动指定", "Segment", 32)
        for mode, button in (("auto", self.auto_mode_btn),
                             ("manual", self.manual_mode_btn)):
            button.setCheckable(True)
            button.setToolTip(self._MODE_TIPS[mode])
            button.clicked.connect(
                lambda _checked=False, value=mode: self.set_mode(value))
            segment_layout.addWidget(button, 1)
        column.addWidget(segments)
        self.ip_box = QWidget()
        ip_row = QHBoxLayout(self.ip_box)
        ip_row.setContentsMargins(0, 10, 0, 0)
        ip_row.setSpacing(8)
        self.ip_input = QLineEdit()
        self.ip_input.setAccessibleName("固定出口 IP")
        self.ip_input.setPlaceholderText("如 203.0.113.8")
        ip_label.setBuddy(self.ip_input)
        ip_row.addWidget(self.ip_input, 1)
        self.detect_ip_btn = _button("填入当前 IP", "OutlineBtn", 38)
        ip_row.addWidget(self.detect_ip_btn)
        column.addWidget(self.ip_box)
        column.addSpacing(16)

        self.auto_china_checkbox = ToggleCheckBox("关闭 Claude 后切回北京")
        self.auto_china_checkbox.setToolTip(
            "自动恢复北京时间和简体中文，并关闭 Clash 代理")
        column.addWidget(self.auto_china_checkbox)
        column.addSpacing(16)

        self.error_label = _label("", "FormError")
        self.error_label.setContentsMargins(0, 0, 0, 10)
        self.error_label.hide()
        column.addWidget(self.error_label)
        self.save_btn = _button("保存设置", "PrimaryBtn", 40)
        column.addWidget(self.save_btn)

        controls = (self.close_btn, self.refresh_nodes_btn, self.node_search,
                    self.node_list, self.auto_mode_btn, self.manual_mode_btn,
                    self.ip_input, self.detect_ip_btn,
                    self.auto_china_checkbox, self.save_btn)
        self._controls = controls
        QShortcut(QKeySequence(Qt.Key_Escape), self,
                  activated=self.request_close,
                  context=Qt.WidgetWithChildrenShortcut)
        self.node_search.textChanged.connect(self.node_list.set_filter)
        self.node_list.currentRowChanged.connect(self._on_edited)
        self.ip_input.textChanged.connect(self._on_edited)
        self.ip_input.returnPressed.connect(self.save_btn.click)
        self.auto_china_checkbox.toggled.connect(self._on_edited)
        self.save_btn.clicked.connect(self._emit_save)
        self.set_mode("auto")

    def setVisible(self, visible):
        visible = bool(visible)
        changed = visible == self.isHidden()
        if visible and changed:
            self.show_error("")
            self.node_search.clear()
            self._sync_geometry()
        super().setVisible(visible)
        if visible and changed:
            self.raise_()
            self.setFocus(Qt.PopupFocusReason)
            if self.isVisible():
                _glide(self._slide_animation, 0, 1)
        if changed:
            self.visibility_changed.emit(visible)

    def _set_slide(self, value):
        self._slide = float(value)
        self._sync_geometry()
        self.update()

    def _sync_geometry(self):
        width = min(self.PANEL_WIDTH, self.width())
        self.panel.setGeometry(
            self.width() - round(width * self._slide), 0, width, self.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_geometry()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(
            self.rect(), QColor(23, 25, 29, round(97 * self._slide)))
        painter.end()

    def mousePressEvent(self, event):
        event.accept()
        self.request_close()

    def request_close(self):
        """Close the panel; unsaved edits need a second attempt to be lost."""
        if self.is_dirty() and not self._discard_offered:
            self.show_error("改动还没有保存，再关一次就放弃")
            self._discard_offered = True
            return
        self.setVisible(False)

    def wheelEvent(self, event):
        event.accept()

    def focusNextPrevChild(self, forward):
        """Keep Tab inside the panel while it covers the window."""
        stops = [control for control in self._controls
                 if control.isVisibleTo(self) and control.isEnabled()]
        if not stops:
            return True
        current = self.focusWidget()
        if current in stops:
            position = stops.index(current) + (1 if forward else -1)
        else:
            position = 0 if forward else -1
        stops[position % len(stops)].setFocus(
            Qt.TabFocusReason if forward else Qt.BacktabFocusReason)
        return True

    def mode(self):
        return self._mode

    def set_mode(self, mode):
        self._mode = "manual" if mode == "manual" else "auto"
        manual = self._mode == "manual"
        self.auto_mode_btn.setChecked(not manual)
        self.manual_mode_btn.setChecked(manual)
        self.ip_box.setVisible(manual)
        self._on_edited()

    def _state(self):
        return {
            "targetNode": self.node_list.node(),
            "staticIpMode": self._mode,
            "staticIp": self.ip_input.text().strip(),
            "autoSwitchChinaOnClose": self.auto_china_checkbox.isChecked(),
        }

    def is_dirty(self):
        return self._state() != self._saved_state

    def _on_edited(self, *_args):
        self.show_error("")
        self.save_btn.setEnabled(self.is_dirty())

    def show_error(self, text):
        """Explain a rejected value next to the save button."""
        self._discard_offered = False
        self.error_label.setText(ui_text.plain(text))
        self.error_label.setVisible(bool(text))

    def mark_saved(self, settings):
        mode = str(settings.get("staticIpMode") or "auto")
        self._saved_state = {
            "targetNode": str(settings.get("targetNode") or "").strip(),
            "staticIpMode": mode if mode == "manual" else "auto",
            "staticIp": str(settings.get("staticIp") or "").strip(),
            "autoSwitchChinaOnClose": bool(
                settings.get("autoSwitchChinaOnClose", False)),
        }
        self.save_btn.setEnabled(self.is_dirty())

    def load_values(self, settings, nodes=None):
        """Reset every field to the saved settings."""
        self._set_nodes(nodes, str(settings.get("targetNode") or "").strip())
        self.ip_input.setText(str(settings.get("staticIp") or "").strip())
        self.auto_china_checkbox.setChecked(
            bool(settings.get("autoSwitchChinaOnClose", False)))
        self.set_mode(str(settings.get("staticIpMode") or "auto"))
        self.mark_saved(settings)

    def set_nodes(self, nodes):
        """Replace the node list while keeping current form edits."""
        self._set_nodes(nodes, self.node_list.node())
        self.save_btn.setEnabled(self.is_dirty())

    def _set_nodes(self, nodes, selected):
        self.node_list.set_nodes(nodes, selected)
        searchable = self.node_list.count() > NodeList.SEARCH_THRESHOLD
        if not searchable:
            self.node_search.clear()
        self.node_search.setVisible(searchable)
        self.node_list.set_filter(self.node_search.text())

    def _emit_save(self):
        if self.is_dirty():
            self.saved.emit(self._state())


class TipBar(QWidget):
    """Small floating capsule: the step in progress, or what just finished."""

    HEIGHT = 34
    SHADOW = 8

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = ""
        self._busy = False
        self._shown = 0.0
        self._angle = 0
        self._fade = _animate(self, self._set_shown, 200)
        self._spin = QTimer(self)
        self._spin.setInterval(33)
        self._spin.timeout.connect(self._advance)
        self._leave = QTimer(self)
        self._leave.setSingleShot(True)
        self._leave.timeout.connect(self.dismiss)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.hide()

    def text(self):
        return self._text if not self.isHidden() else ""

    def is_busy(self):
        return self._busy and not self.isHidden()

    def show_busy(self, text, milliseconds=0):
        """Show the running step until it is replaced, dismissed or timed out."""
        self._leave.stop()
        if milliseconds:
            self._leave.start(milliseconds)
        self._show(text, True)

    def show_done(self, text, milliseconds=2600):
        self._leave.start(milliseconds)
        self._show(text, False)

    def dismiss(self):
        self._leave.stop()
        self._spin.stop()
        self._busy = False
        self.hide()

    def dismiss_busy(self):
        if self._busy:
            self.dismiss()

    def _show(self, text, busy):
        self._text = ui_text.plain(text)
        self._busy = busy
        self.setAccessibleName(self._text)
        self._spin.start() if busy else self._spin.stop()
        appearing = self.isHidden()
        self.place()
        self.show()
        self.raise_()
        if appearing and self.isVisible():
            _glide(self._fade, 0, 1)
        elif appearing:
            self._set_shown(1.0)
        self.update()

    def place(self):
        """Sit centred above the bottom edge of the window."""
        parent = self.parentWidget()
        available = parent.width() - 2 * self.SHADOW
        width = min(self.fontMetrics().horizontalAdvance(self._text) + 56,
                    available - 40) + 2 * self.SHADOW
        height = self.HEIGHT + 2 * self.SHADOW
        self.setGeometry((parent.width() - width) // 2,
                         parent.height() - height - 14 + self.SHADOW,
                         width, height)

    def _advance(self):
        self._angle = (self._angle + 14) % 360
        self.update()

    def _set_shown(self, value):
        self._shown = float(value)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setOpacity(self._shown)
        painter.translate(0, 6 * (1 - self._shown))
        body = QRectF(self.rect()).adjusted(
            self.SHADOW, self.SHADOW, -self.SHADOW, -self.SHADOW)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(18, 22, 40, 9))
        for spread in range(self.SHADOW - 2, 0, -1):
            painter.drawRoundedRect(
                body.adjusted(-spread, 2 - spread, spread, 2 + spread),
                17 + spread, 17 + spread)
        painter.setBrush(QColor(PALETTE["ink"]))
        painter.drawRoundedRect(body, 17, 17)

        mark = QRectF(body.left() + 14, body.center().y() - 6.5, 13, 13)
        pen = QPen(QColor("#ffffff" if self._busy else "#7ddba3"), 1.8)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        if self._busy:
            painter.drawArc(mark, -self._angle * 16, 270 * 16)
        else:
            painter.drawPolyline([
                mark.topLeft() + QPointF(1, 7), mark.topLeft() + QPointF(5, 11),
                mark.topLeft() + QPointF(12.5, 2.5)])
        painter.setPen(QColor("#ffffff"))
        text_rect = body.adjusted(36, 0, -16, 0)
        painter.drawText(
            text_rect, Qt.AlignVCenter | Qt.AlignLeft,
            self.fontMetrics().elidedText(
                self._text, Qt.ElideRight, int(text_rect.width()) + 1))
        painter.end()


class ReasonRow(QWidget):
    """Why the headline is red (or a reminder), in the same row layout."""

    dismissed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        body = QHBoxLayout()
        body.setContentsMargins(0, 13, 0, 13)
        body.setSpacing(0)
        self.name_label = QLabel()
        self.name_label.setObjectName("RowName")
        self.name_label.setFixedWidth(InfoRow.INDENT)
        body.addWidget(self.name_label, 0, Qt.AlignTop)
        self.text_label = _label("", "Reason")
        self.text_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        body.addWidget(self.text_label, 1)
        self.dismiss_button = _button("知道了", "LinkBtn", 20)
        self.dismiss_button.clicked.connect(self.dismissed)
        body.addSpacing(16)
        body.addWidget(self.dismiss_button, 0, Qt.AlignTop)
        column.addLayout(body)
        column.addWidget(_rule())
        self.hide()

    def show_reason(self, text, error=True, dismissable=True):
        self.name_label.setText("原因" if error else "提醒")
        self.text_label.setText(ui_text.plain(text))
        self.text_label.setProperty("error", "true" if error else "false")
        _repolish(self.text_label)
        self.dismiss_button.setVisible(dismissable)
        self.setVisible(True)


class ClaudeControlCard(QWidget):
    """Headline: what Claude is doing now, plus the one action that matters."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._running = False
        self._blocked = False
        self._cutoff_triggered = False
        self._cutoff_reason = ""
        self._count = 0
        self._risk_count = 0
        self._busy_title = ""
        self._message = None
        self._actions_enabled = True

        header = QHBoxLayout(self)
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(24)
        self.setMinimumHeight(44)
        self.state_title = _label("", "StateTitle")
        header.addWidget(self.state_title, 1)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.launch_button = _button("安全启动 Claude", "PrimaryBtn", 40)
        self.kill_button = _button("关闭 Claude", "OutlineBtn", 40)
        self.quick_fix_btn = _button("恢复海外模式", "PrimaryBtn", 40)
        self.quick_fix_btn.setToolTip("重新设置时区、语言和代理节点，然后再检测一次")
        actions.addWidget(self.launch_button)
        actions.addWidget(self.kill_button)
        actions.addWidget(self.quick_fix_btn)
        header.addLayout(actions)

        # The window lays these two out; this card decides what they say.
        self.reason_row = ReasonRow()
        self.tip = None
        self._render()

    def update_claude_state(self, running, count, blocked, cutoff_triggered,
                            reason=""):
        self._running = bool(running)
        self._count = count
        self._blocked = bool(blocked)
        self._cutoff_triggered = bool(cutoff_triggered)
        self._cutoff_reason = str(reason or "")
        self._render()

    def set_risk_count(self, count):
        self._risk_count = count
        self._render()

    def set_region_name(self, name):
        self.quick_fix_btn.setText(f"恢复{name}模式")

    def is_busy(self):
        return bool(self._busy_title)

    def set_busy(self, title, step):
        """Let a running task own the headline until end_busy()."""
        self._busy_title = title
        self._message = None
        self.set_busy_step(step)
        self._render()

    def set_busy_step(self, step):
        if self._busy_title and self.tip is not None:
            self.tip.show_busy(step)

    def end_busy(self):
        self._busy_title = ""
        if self.tip is not None:
            self.tip.dismiss_busy()
        self._render()

    def show_message(self, title, detail, error):
        """Keep a failure (headline + reason) or a reminder until dismissed."""
        self._message = (title, detail, bool(error))
        self._render()

    def clear_message(self):
        self._message = None
        self._render()

    def message(self):
        return self._message

    def set_actions_enabled(self, enabled):
        self._actions_enabled = bool(enabled)
        self._render()

    def _state_text(self):
        if self._cutoff_triggered:
            return ("已切断 Claude 的网络" if self._blocked
                    else "没能确认 Claude 已断网")
        if self._running:
            return "Claude 正在运行" + (
                f"，{self._risk_count} 项有风险" if self._risk_count else "")
        return "Claude 没有运行"

    def _render(self):
        busy = self.is_busy()
        failed = self._message is not None and self._message[2]
        cutoff, running = self._cutoff_triggered, self._running
        self.state_title.setText(
            self._busy_title or (self._message[0] if failed and not cutoff
                                 else self._state_text()))
        tone = "danger" if not busy and (failed or cutoff) else "normal"
        if self.state_title.property("tone") != tone:
            self.state_title.setProperty("tone", tone)
            _repolish(self.state_title)

        reasons = [self._cutoff_reason or "运行环境发生了变化"] if cutoff else []
        if self._message is not None:
            reasons.append(ui_text.plain(self._message[1]))
        reasons = dict.fromkeys("\n".join(reasons).splitlines())
        if busy or not reasons:
            self.reason_row.setVisible(False)
        else:
            self.reason_row.show_reason(
                "\n".join(reasons), error=cutoff or failed,
                dismissable=self._message is not None)

        # One filled button per state; anything else stays outlined.
        self.quick_fix_btn.setVisible(cutoff)
        self.kill_button.setVisible(running)
        self.launch_button.setVisible(not running)
        self._set_style(self.kill_button, primary=cutoff)
        self._set_style(self.quick_fix_btn, primary=not running)
        self._set_style(self.launch_button, primary=not cutoff)
        self.launch_button.setEnabled(self._actions_enabled and not running)
        self.kill_button.setEnabled(self._actions_enabled)
        self.quick_fix_btn.setEnabled(self._actions_enabled)

    @staticmethod
    def _set_style(button, primary):
        name = "PrimaryBtn" if primary else "OutlineBtn"
        if button.objectName() != name:
            _repolish(button, name)


class ProcessCard(QWidget):
    """Process line with an expandable list of recognised processes."""

    toggled = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._expanded = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.row = InfoRow("进程", "无")
        self.toggle_button = _button("查看", "LinkBtn", 28)
        self.toggle_button.setAccessibleName("查看 Claude 进程和联网限制")
        self.toggle_button.clicked.connect(self.toggle)
        self.row.add_action(self.toggle_button)
        layout.addWidget(self.row)

        self.panel = QWidget()
        panel_layout = QVBoxLayout(self.panel)
        panel_layout.setContentsMargins(InfoRow.INDENT, 0, 0, 14)
        panel_layout.setSpacing(8)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(8)
        panel_layout.addLayout(self.rows)
        self.meta_label = _label("正在读取", "ProcMeta")
        panel_layout.addWidget(self.meta_label)
        self.lock_button = _button("结束残留进程并禁止联网", "OutlineBtn", 34)
        self.lock_button.setVisible(False)
        panel_layout.addWidget(self.lock_button, 0, Qt.AlignLeft)
        self.panel.setVisible(False)
        layout.addWidget(self.panel)

    def is_expanded(self):
        return self._expanded

    def toggle(self):
        self.set_expanded(not self._expanded)
        self.toggled.emit(self._expanded)

    def set_expanded(self, expanded):
        self._expanded = bool(expanded)
        self.panel.setVisible(self._expanded)
        self.toggle_button.setText("收起" if self._expanded else "查看")

    def set_state(self, running, count, blocked, cutoff):
        self.row.set_text(
            "无" if not running
            else f"还有 {count} 个没有结束" if cutoff else f"{count} 个")
        self.lock_button.setVisible(
            not running and not cutoff and not blocked)

    def set_details(self, snapshot, wfp_isolated=False):
        parts = ["只能通过代理联网" if wfp_isolated
                 else "已禁止联网" if snapshot.get("firewall_blocked")
                 else "没有查到联网限制"]
        if snapshot.get("service_running"):
            parts.append("Cowork 服务还在运行")
        self.meta_label.setText("，".join(parts))
        self.panel.setUpdatesEnabled(False)
        try:
            _clear_layout(self.rows)
            for proc in snapshot.get("processes") or []:
                row = QWidget(self.panel)
                row_layout = QHBoxLayout(row)
                row_layout.setContentsMargins(0, 0, 0, 0)
                row_layout.setSpacing(12)
                memory = proc.get("memory_mb") or 0.0
                for text, name in (
                        (proc["name"], "ProcName"),
                        (proc["role"], "ProcMeta"),
                        (f"{memory:.0f} MB" if memory > 0 else "", "ProcMeta")):
                    if text:
                        label = _label(text, name)
                        label.setWordWrap(False)
                        row_layout.addWidget(label)
                row_layout.addStretch(1)
                pid = _label(f"PID {proc['pid']}", "ProcMeta")
                pid.setWordWrap(False)
                row_layout.addWidget(pid)
                self.rows.addWidget(row)
                row.show()
        finally:
            self.panel.setUpdatesEnabled(True)


class CheckStrip(QWidget):
    """One small segment per safety check, in report order."""

    _COLORS = {"pass": "success", "risk": "danger", "unknown": "warning",
               "checked": "accent", "waiting": "border_strong"}
    _SEGMENT = QSize(15, 7)
    _GAP = 3

    def __init__(self, parent=None):
        super().__init__(parent)
        self._states = []
        total = len(risk_check.ITEM_NAMES)
        self.setFixedSize(
            total * self._SEGMENT.width() + (total - 1) * self._GAP,
            self._SEGMENT.height())
        self.hide()

    def states(self):
        return list(self._states)

    def set_states(self, states):
        self._states = list(states)
        self.setVisible(bool(self._states))
        self.update()

    def set_progress(self, done):
        total = len(risk_check.ITEM_NAMES)
        self.set_states(["checked"] * done + ["waiting"] * (total - done))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        step = self._SEGMENT.width() + self._GAP
        for index, state in enumerate(self._states):
            painter.setBrush(QColor(PALETTE[self._COLORS[state]]))
            painter.drawRoundedRect(
                QRectF(index * step, 0, self._SEGMENT.width(),
                       self._SEGMENT.height()), 2, 2)
        painter.end()


class RiskCard(QWidget):
    """Safety report: one summary line, problems always listed below it."""

    toggled = Signal(bool)

    _STATES = {
        "risk": ("StateRisk", "有风险"),
        "pass": ("StatePass", "通过"),
        "unknown": ("StateUnknown", "待确认"),
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self._expanded = False
        self._items = []
        self._checked_at = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.row = InfoRow("安全检测", "还没有检测")
        self.strip = CheckStrip()
        self.row.add_action(self.strip)
        self.toggle_button = _button("查看全部", "LinkBtn", 28)
        self.toggle_button.clicked.connect(self.toggle)
        self.row.add_action(self.toggle_button)
        self.recheck_button = _button("开始检测", "LinkBtn", 28)
        self.row.add_action(self.recheck_button)
        layout.addWidget(self.row)

        self.issue_box, self.issue_rows = self._make_box()
        self.pass_box, self.pass_rows = self._make_box()
        layout.addWidget(self.issue_box)
        layout.addWidget(self.pass_box)
        self._sync_visibility()

    @staticmethod
    def _make_box():
        box = QWidget()
        rows = QVBoxLayout(box)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(0)
        return box, rows

    def summary(self):
        return self.row.text()

    def risk_count(self):
        return self._count("risk")

    def _count(self, status):
        return sum(1 for entry in self._items
                   if self._status(entry) == status)

    @classmethod
    def _status(cls, entry):
        status = entry.get("status")
        return status if status in cls._STATES else "unknown"

    def toggle(self):
        self.set_expanded(not self._expanded)

    def set_expanded(self, expanded):
        self._expanded = bool(expanded)
        self._sync_visibility()
        self.toggled.emit(self._expanded)

    def _sync_visibility(self):
        passed = self._count("pass")
        self.issue_box.setVisible(passed < len(self._items))
        self.pass_box.setVisible(self._expanded and passed > 0)
        self.toggle_button.setVisible(passed > 0)
        self.toggle_button.setText("收起" if self._expanded else "查看全部")
        self.recheck_button.setText("重新检测" if self._items else "开始检测")

    def set_checking(self):
        self._set_pending("正在检测")
        self.set_progress(0)

    def set_progress(self, done):
        """``done`` checks have their data; verdicts follow all at once."""
        self.strip.set_progress(done)

    def set_preparing(self):
        self._set_pending("等待检测")

    def set_incomplete(self):
        self._set_pending("没有检测完，需要重测")

    def set_outdated(self):
        """The environment moved on, so the last verdict no longer holds."""
        if self._items:
            self._set_pending("结果已过期，需要重测")

    def is_stale(self):
        """Whether the listed results are from an earlier check (greyed out)."""
        return bool(self._items) and not self.issue_box.isEnabled()

    def _set_pending(self, summary):
        self.row.set_text(
            summary, f"下面是 {self._checked_at} 的结果，不代表现在"
            if self._items else "")
        self.strip.set_states([])
        self._set_stale(True)
        self.toggled.emit(self._expanded)

    def _set_stale(self, stale):
        self.issue_box.setEnabled(not stale)
        self.pass_box.setEnabled(not stale)

    def reset(self):
        self._items = []
        self._checked_at = ""
        _clear_layout(self.issue_rows)
        _clear_layout(self.pass_rows)
        self.row.set_text("还没有检测")
        self.strip.set_states([])
        self._sync_visibility()
        self.toggled.emit(self._expanded)

    def set_items(self, items):
        self._items = list(items or [])
        if not self._items:
            self.reset()
            return
        local_now = datetime.now().astimezone()
        self._checked_at = local_now.strftime("%m-%d %H:%M")
        self.row.set_text(self._summary_text(), f"{self._checked_at} 检测")
        self.strip.set_states(self._status(entry) for entry in self._items)
        self._set_stale(False)

        self.setUpdatesEnabled(False)
        try:
            _clear_layout(self.issue_rows)
            _clear_layout(self.pass_rows)
            order = ("risk", "unknown", "pass")
            for entry in sorted(
                    self._items, key=lambda item: order.index(self._status(item))):
                rows = (self.pass_rows if self._status(entry) == "pass"
                        else self.issue_rows)
                self._add_row(rows, entry)
            self._sync_visibility()
        finally:
            self.setUpdatesEnabled(True)
        self.toggled.emit(self._expanded)

    def _summary_text(self):
        total = len(self._items)
        passed = self._count("pass")
        if passed == total:
            return f"{total} 项全部通过"
        parts = ((self._count("risk"), "项有风险"),
                 (self._count("unknown"), "项待确认"),
                 (passed, "项通过"))
        return "，".join(f"{count} {text}" for count, text in parts if count)

    def _add_row(self, rows, entry):
        box = rows.parentWidget()
        rows.addWidget(_rule(box))
        row = QWidget(box)
        grid = QGridLayout(row)
        grid.setContentsMargins(0, 9, 0, 9)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(2)
        grid.setColumnStretch(0, 1)
        grid.addWidget(_label(entry["name"], "RiskName"), 0, 0)
        grid.addWidget(
            _label(ui_text.plain(entry["detail"]), "AuditDetail"), 1, 0)
        name, text = self._STATES[self._status(entry)]
        state = QLabel(text)
        state.setObjectName(name)
        grid.addWidget(state, 0, 1, 2, 1, Qt.AlignVCenter | Qt.AlignRight)
        rows.addWidget(row)
        row.show()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        _ensure_app_fonts()
        self.setWindowTitle(APP_TITLE)
        self.setMinimumWidth(640)
        self.resize(700, 480)
        self.setWindowIcon(QIcon(str(ICON_PATH)))
        self.exit_allowed = False
        self.on_close = None
        self.on_settings_opening = None
        self._initial_focus_done = False
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.setInterval(0)
        self._fit_timer.timeout.connect(self.fit_height)
        self._content_height = 0
        self._chosen_height = 0
        self._build()
        self.apply_active(None)
        self.fit_height()

    def _build(self):
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFocusPolicy(Qt.ClickFocus)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.root = QWidget()
        self.root.setObjectName("Root")
        self.scroll.setWidget(self.root)
        self.setCentralWidget(self.scroll)

        # The bottom margin leaves room for the floating tip. The cards carry
        # their own side inset, so everything else gets the same amount here.
        inset = ProfileCard.INSET
        content = QVBoxLayout(self.root)
        content.setContentsMargins(28 - inset.left(), 24, 28 - inset.right(), 54)
        content.setSpacing(0)

        self.claude_card = ClaudeControlCard()
        self.launch_button = self.claude_card.launch_button
        self.kill_button = self.claude_card.kill_button
        self.quick_fix_btn = self.claude_card.quick_fix_btn
        self.reason_row = self.claude_card.reason_row
        header = QHBoxLayout()
        header.setContentsMargins(inset.left(), 0, inset.right(), 0)
        header.addWidget(self.claude_card)
        content.addLayout(header)
        content.addSpacing(17)

        profiles = QHBoxLayout()
        profiles.setSpacing(0)
        self.china_card = ProfileCard("中国", "北京", "简体中文，关闭代理")
        self.usa_card = ProfileCard("美国", "洛杉矶", rounded_hills=True)
        profiles.addWidget(self.china_card, 1)
        profiles.addWidget(self.usa_card, 1)
        content.addLayout(profiles)

        rows = QVBoxLayout()
        rows.setContentsMargins(inset.left(), 0, inset.right(), 0)
        rows.setSpacing(0)
        rows.addWidget(self.reason_row)
        self.node_row = InfoRow("节点")
        self.settings_button = _button("节点与 IP 设置", "LinkBtn", 28)
        self.settings_button.clicked.connect(self.toggle_settings)
        self.node_row.add_action(self.settings_button)
        self.exit_row = InfoRow("出口 IP")
        self.process_card = ProcessCard()
        self.risk_card = RiskCard()
        self.recheck_button = self.risk_card.recheck_button
        for row in (self.node_row, self.exit_row, self.process_card):
            rows.addWidget(row)
            rows.addWidget(_rule())
        rows.addWidget(self.risk_card)
        content.addLayout(rows)
        content.addStretch(1)

        # Floating layers, from bottom to top.
        self.scroll_hint = QLabel("↓", self.scroll)
        self.scroll_hint.setObjectName("ScrollHint")
        self.scroll_hint.setAccessibleName("下面还有内容")
        self.scroll_hint.setAlignment(Qt.AlignCenter)
        self.scroll_hint.setFixedSize(28, 28)
        self.scroll_hint.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.scroll_hint.setVisible(False)
        self.tip = TipBar(self.scroll)
        self.claude_card.tip = self.tip
        initial_settings = risk_check.load_settings()
        self.settings_card = SettingsCard(self.scroll)
        self.settings_card.load_values(initial_settings)
        self.settings_card.setVisible(False)
        self.set_endpoint(initial_settings)

        self.scroll.installEventFilter(self)
        self.tip.installEventFilter(self)
        self.risk_card.toggled.connect(lambda _exp: self._schedule_fit_height())
        self.process_card.toggled.connect(lambda _exp: self._schedule_fit_height())
        self.settings_card.visibility_changed.connect(
            self._on_settings_visibility_changed)
        vbar = self.scroll.verticalScrollBar()
        vbar.valueChanged.connect(self._sync_scroll_hint)
        vbar.rangeChanged.connect(self._sync_scroll_hint)

    def eventFilter(self, watched, event):
        if watched is self.scroll and event.type() == QEvent.Resize:
            self.settings_card.setGeometry(self.scroll.rect())
            self.tip.place()
            self._sync_scroll_hint()
        elif watched is self.tip and event.type() in (QEvent.Show, QEvent.Hide):
            self._sync_scroll_hint()
        return super().eventFilter(watched, event)

    def _schedule_fit_height(self):
        self._fit_timer.start()

    def toggle_settings(self):
        visible = not self.settings_card.isVisible()
        if visible and self.on_settings_opening is not None:
            self.on_settings_opening()
        self.settings_card.setVisible(visible)

    def _sync_scroll_hint(self, *_args):
        bar = self.scroll.verticalScrollBar()
        self.scroll_hint.setVisible(
            bar.maximum() > 0 and bar.value() < bar.maximum()
            and self.tip.isHidden())
        self.scroll_hint.move(
            (self.scroll.width() - self.scroll_hint.width()) // 2,
            self.scroll.height() - self.scroll_hint.height() - 12)

    def _on_settings_visibility_changed(self, visible):
        self.settings_card.setGeometry(self.scroll.rect())
        if not visible:
            self.scroll.setFocus()
        self._schedule_fit_height()

    def confirm(self, title, text, confirm_text):
        """Ask before a disruptive action; the safe choice is the default."""
        box = QMessageBox(self if self.isVisible() else None)
        box.setWindowTitle(APP_TITLE)
        box.setText(title)
        box.setInformativeText(text)
        box.setWindowIcon(self.windowIcon())
        if not self.isVisible():
            box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        accept = box.addButton(confirm_text, QMessageBox.AcceptRole)
        cancel = box.addButton("取消", QMessageBox.RejectRole)
        for button in (accept, cancel):
            button.setObjectName("OutlineBtn")
            button.setMinimumSize(96, 36)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is accept

    def set_apply_enabled(self, enabled):
        focused = self.focusWidget()
        if (not enabled and focused is not None
                and not self.settings_card.isAncestorOf(focused)):
            # Keep Qt from handing the focus ring to an unrelated button.
            self.scroll.setFocus()
        self.claude_card.set_actions_enabled(enabled)
        self.process_card.lock_button.setEnabled(enabled)
        self.recheck_button.setEnabled(enabled)
        self.settings_button.setEnabled(enabled)
        self.china_card.setEnabled(enabled)
        self.usa_card.setEnabled(enabled)

    def set_target_region(self, region, note=""):
        """Show the overseas region (from the node / last switch) on the UI."""
        self._target_region = region
        tooltip = "{}\n时区：{}（{}）\n网页语言：{}\n{}".format(
            region.describe(), region.timezone_id, region.iana_timezone,
            region.languages,
            note or target_region.SOURCE_LABELS.get(region.source, "")).rstrip()
        self.usa_card.set_region(region.country, region.place, tooltip)
        self.claude_card.set_region_name(region.country)

    def target_region(self):
        return getattr(self, "_target_region", target_region.DEFAULT_REGION)

    def set_claude_state(self, running, count, blocked, cutoff_triggered,
                         reason=""):
        if cutoff_triggered and not self.claude_card._cutoff_triggered:
            # Nothing may cover or contradict the red headline.
            self.settings_card.setVisible(False)
            self.tip.dismiss()
        self.claude_card.update_claude_state(
            running, count, blocked, cutoff_triggered, reason)
        self.process_card.set_state(running, count, blocked, cutoff_triggered)
        self._schedule_fit_height()

    def set_endpoint(self, settings, active_ip=""):
        node = str(settings.get("targetNode") or "").strip()
        manual = str(settings.get("staticIpMode") or "auto") == "manual"
        ip = str(active_ip or (settings.get("staticIp") if manual else "")
                 or "").strip()
        self.node_row.set_text(node or "还没有选择")
        self.exit_row.set_text(
            ip or ("还没有填写" if manual else "自动识别"),
            "手动指定" if manual else "每次启动时自动识别")

    def apply_active(self, mode, outdated=False):
        """Ring the current card; ``outdated`` asks to redo overseas mode."""
        self.china_card.set_active(mode == "china")
        self.usa_card.set_active(mode == "usa")
        self.usa_card.set_outdated(outdated)

    def set_pending_mode(self, mode):
        self.china_card.set_pending(mode == "china")
        self.usa_card.set_pending(mode == "usa")

    def set_status(self, title, detail, error, tone=None):
        """Show the running step (tone="busy"), a failure or a reminder."""
        if tone == "busy":
            self.claude_card.set_busy(title, detail)
        else:
            self.claude_card.end_busy()
            self.claude_card.show_message(title, detail, error)
        self.fit_height()
        self._schedule_fit_height()

    def hide_status(self):
        self.claude_card.end_busy()
        self.claude_card.clear_message()
        self.fit_height()
        self._schedule_fit_height()

    def set_risk_items(self, items):
        if isinstance(items, dict):
            items = items.get("items") or []
        self.risk_card.set_items(items)
        self.claude_card.set_risk_count(self.risk_card.risk_count())
        self.fit_height()
        self._schedule_fit_height()

    def clear_risk(self):
        self.risk_card.reset()
        self.claude_card.set_risk_count(0)
        self.fit_height()
        self._schedule_fit_height()

    def set_clock(self, prefix, value, date, offset, daylight):
        card = self.china_card if prefix == "china" else self.usa_card
        card.set_time(value, date, offset, daylight)

    def fit_height(self):
        _invalidate_layout_tree(self.root)
        layout = self.root.layout()
        viewport_width = self.scroll.viewport().width()
        width = (viewport_width
                 if self.isVisible() and viewport_width > 0
                 else max(viewport_width, self.width(), self.minimumWidth()))
        hint = (layout.totalHeightForWidth(width)
                if layout.hasHeightForWidth()
                else layout.sizeHint().height())
        screen = self.screen()
        available = screen.availableGeometry().height() if screen else 1080
        if not self.settings_card.isHidden():
            hint = max(hint, SettingsCard.MINIMUM_HEIGHT)
        height = min(max(hint, 240), int(available * 0.9))
        self._content_height = height
        height = max(height, self._chosen_height)
        if (not self.isMaximized() and not self.isFullScreen()
                and self.height() != height):
            self.resize(self.width(), height)
            self._keep_on_screen()
        self.root.updateGeometry()
        QTimer.singleShot(0, self._sync_scroll_hint)

    def _keep_on_screen(self):
        """Growing must not push the save button or tips off the screen."""
        if not self.isVisible() or self.isMinimized() or self.screen() is None:
            return
        area = self.screen().availableGeometry()
        frame = self.frameGeometry()
        if frame.bottom() > area.bottom():
            self.move(frame.left(), max(
                area.top(), area.bottom() - frame.height() + 1))

    def changeEvent(self, event):
        super().changeEvent(event)
        if (event.type() == QEvent.WindowStateChange
                and event.oldState() & (Qt.WindowMaximized
                                        | Qt.WindowFullScreen)):
            # Restoring brings back an old height that nobody chose just now.
            QTimer.singleShot(100, self._forget_chosen_height)

    def _forget_chosen_height(self):
        self._chosen_height = 0
        self.fit_height()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if (self.isVisible() and not self.isMaximized()
                and not self.isFullScreen()):
            # Someone who drags the window taller wants to keep it that way.
            height = event.size().height()
            self._chosen_height = (
                height if height > self._content_height + 4 else 0)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._initial_focus_done:
            self._initial_focus_done = True
            self.scroll.setFocus()
            _match_title_bar(self)
        self._schedule_fit_height()

    def closeEvent(self, event):
        if self.on_close is not None:
            self.on_close(event)
            return
        event.accept()


class ApplyTask(QThread):
    progress = Signal(str)
    done = Signal(bool)
    failed = Signal(object)

    def __init__(self, workflow, mode, close_claude_first=False):
        super().__init__()
        self.workflow = workflow
        self.mode = mode
        self.close_claude_first = close_claude_first

    def run(self):
        try:
            if self.close_claude_first:
                claude_desktop.close_claude_desktop(
                    graceful=True, block_network=True,
                    progress=self.progress.emit)
            restarted = self.workflow.apply(self.mode, self.progress.emit)
            self.done.emit(restarted)
        except Exception as error:
            self.failed.emit(error)


class RiskTask(QThread):
    checked = Signal(int)
    done = Signal(object)
    failed = Signal(object)

    def __init__(self, after_switch=False):
        super().__init__()
        self.after_switch = after_switch

    def run(self):
        try:
            port = risk_check._clash_mixed_port()
            if self.after_switch:
                risk_check.wait_for_exit(port)
            self.done.emit(risk_check.run_checks(
                client=risk_check.HttpClient(proxy_port=port),
                progress=self.checked.emit))
        except Exception as error:
            self.failed.emit(error)


class SafeLaunchTask(QThread):
    progress = Signal(str)
    checking_started = Signal()
    checked = Signal(int)
    risk_ready = Signal(object)
    done = Signal(object)
    failed = Signal(object, object)
    protection_failed = Signal(str, object)

    def __init__(self, workflow, service, proxy):
        super().__init__()
        self.workflow = workflow
        self.service = service
        self.proxy = proxy
        self.protection_callback = self.protection_failed.emit

    def run(self):
        report = None
        try:
            import protected_session
            protected_session.stop()
            claude_desktop.close_claude_desktop(
                graceful=False, block_network=True)
            state = self.service.read()
            node = getattr(self.proxy, "get_target_node", lambda: "")()
            is_usa = _overseas_state_matches(
                state, target_region.applied_region(), node, strict=True)
            usa_proxy_ok, _reason = self.proxy.verify_usa_active()
            switched = not is_usa or not usa_proxy_ok
            if switched:
                self.progress.emit("切换到海外节点")
                self.workflow.apply("usa", self.progress.emit)

            self.progress.emit("检测中")
            self.checking_started.emit()
            upstream_port = risk_check._clash_mixed_port()
            if switched:
                risk_check.wait_for_exit(upstream_port)
            report = risk_check.run_checks(
                client=risk_check.HttpClient(proxy_port=upstream_port),
                progress=self.checked.emit)
            self.risk_ready.emit(report)

            passed, message = claude_desktop.validate_prelaunch_report(report)
            if not passed:
                claude_desktop.block_claude_traffic()
                raise claude_desktop.ChecksFailedError(message)

            if self.isInterruptionRequested():
                raise RuntimeError("紧急保护已触发，已取消本次启动。")
            monitor = claude_desktop.EnvironmentMonitor(
                self.service, self.proxy,
                expected_region=target_region.applied_region())
            monitor.proxy_port = upstream_port
            for entry in report.get("items", []):
                if entry.get("name") == risk_check.ITEM_NAMES[1]:
                    monitor.set_baseline_ip(risk_check._first_ipv4(
                        entry.get("detail", "")))
                    break
            binaries = claude_desktop.find_all_claude_binaries()
            protected_session.start(
                monitor, upstream_port, binaries, self.protection_callback)
            self.progress.emit("检测通过，正在打开 Claude")
            claude_desktop.launch_claude_desktop(binaries=binaries)
            self.done.emit(report)
        except Exception as error:
            try:
                protected_session.stop()
            except Exception as cleanup_error:
                error = RuntimeError("{}；保护清理失败：{}".format(
                    error, cleanup_error))
            self.failed.emit(error, report)


class CloseClaudeTask(QThread):
    progress = Signal(str)
    done = Signal()
    failed = Signal(object)

    def run(self):
        try:
            claude_desktop.close_claude_desktop(
                graceful=True, block_network=True,
                progress=self.progress.emit)
            self.done.emit()
        except Exception as error:
            self.failed.emit(error)


class IpMonitorTask(QThread):
    result_ready = Signal(bool, str)

    def __init__(self, monitor):
        super().__init__()
        self.monitor = monitor

    def run(self):
        try:
            ok, reason = self.monitor.check_remote_ip()
            self.result_ready.emit(ok, reason)
        except Exception as error:
            self.result_ready.emit(False, str(error))


class DetectExitIpTask(QThread):
    done = Signal(str, str)

    def run(self):
        try:
            client = risk_check.HttpClient(
                total_timeout=8.0, proxy_port=risk_check._clash_mixed_port())
            ip = risk_check.fetch_trace_ip(client, risk_check.CLAUDE_TRACE_URL)
            if not ip:
                ip = risk_check.fetch_trace_ip(
                    client, risk_check.CLOUDFLARE_TRACE_URL)
            self.done.emit(ip, "" if ip else "未能获取当前公网出口 IP")
        except Exception as error:
            self.done.emit("", str(error))


class LoadNodesTask(QThread):
    done = Signal(object)

    def __init__(self, proxy):
        super().__init__()
        self.proxy = proxy

    def run(self):
        try:
            nodes = self.proxy.list_global_nodes()
        except Exception:
            nodes = []
        self.done.emit(nodes)


class ProcessDetailsTask(QThread):
    done = Signal(object)

    def run(self):
        try:
            snapshot = claude_desktop.inspect_claude_runtime()
            self.done.emit(snapshot)
        except Exception:
            pass


class StartupRegisterTask(QThread):
    failed = Signal(object)

    def run(self):
        try:
            startup_tasks.ensure_registered()
        except Exception as error:
            self.failed.emit(error)


def _overseas_state_matches(state, applied, node, strict=False):
    """Whether Windows/Edge still carry the overseas region applied for node.

    strict (safe launch) also requires that the region on record was applied
    for exactly this node, so a node change or a pre-upgrade setup re-applies.
    """
    timezone_id = getattr(state, "timezone_id", "")
    if (not isinstance(timezone_id, str)
            or timezone_id.lower() != applied.timezone_id.lower()):
        return False
    languages = (getattr(state, "languages", "")
                 or getattr(state, "browser_languages", "") or "")
    languages = languages.lower() if isinstance(languages, str) else ""
    primary = languages.split(",")[0].strip().split("-")[0]
    if languages and primary != applied.primary_language:
        return False
    node = node.strip() if isinstance(node, str) else ""
    if strict:
        return bool(node) and applied.node == node
    return not applied.node or not node or applied.node == node


class Controller(QObject):
    state_changed = Signal()
    risk_completed = Signal(object)
    emergency_cutoff = Signal(str)
    background_failure = Signal(object, str, object)
    exiting = Signal()

    def __init__(self, window, preview=False, service=None, browser=None,
                 proxy=None, risk_runner=None):
        super().__init__()
        self.window = window
        self.preview = preview
        self.service = service or RegionService()
        self.proxy = proxy or ClashProxySwitch()
        self.workflow = None
        self.monitor = claude_desktop.EnvironmentMonitor(
            self.service, self.proxy)
        self.busy = False
        self.switch_failed = False
        self.cutoff_triggered = False
        self._cutoff_lock = threading.Lock()
        self.target_mode = "usa"
        self.current_mode = "china"
        self.risk_status = None
        self.tray_status = APP_TITLE
        self._apply_task = None
        self._risk_task = None
        self._launch_task = None
        self._launch_generation = None
        self._verified_pids = set()
        self._close_task = None
        self._ip_task = None
        self._detect_ip_task = None
        self._nodes_task = None
        self._cached_nodes = []
        self._process_details_task = None
        self._startup_task = None
        self._tick_counter = 0
        self._firewall_blocked = False
        self._wfp_isolated = False
        self._was_claude_running = False
        self._has_explicit_status = False
        self._explicit_status_kind = None
        self._risk_finished_text = ""
        self._cutoff_reason = ""
        self._cleaned_up = False
        self.background_failure.connect(self._on_background_cutoff)

        if not preview:
            self.workflow = self._make_workflow(browser, self.proxy)
            self._firewall_blocked = claude_desktop.is_traffic_blocked()

        self.window.china_card.clicked.connect(lambda: self.request_switch("china"))
        self.window.usa_card.clicked.connect(lambda: self.request_switch("usa"))
        self.window.launch_button.clicked.connect(self.safe_launch_claude)
        self.window.kill_button.clicked.connect(self.close_claude)
        self.window.process_card.lock_button.clicked.connect(self.close_claude)
        self.window.quick_fix_btn.clicked.connect(
            lambda: self.switch_mode("usa", force=True))
        self.window.recheck_button.clicked.connect(self.manual_recheck)
        self.window.on_settings_opening = self._load_settings_ui
        self.window.settings_card.refresh_nodes_btn.clicked.connect(
            self._start_load_nodes)
        self.window.settings_card.detect_ip_btn.clicked.connect(
            self._detect_current_exit_ip)
        self.window.settings_card.saved.connect(self._save_settings)
        self.window.reason_row.dismissed.connect(self._dismiss_status)
        self.window.process_card.toggled.connect(self._on_toggle_processes)
        self.window.on_close = self._on_close

        self._launch_wait = QTimer(self)
        self._launch_wait.setSingleShot(True)
        self._launch_wait.setInterval(30000)
        self._launch_wait.timeout.connect(self._on_launch_overdue)

        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._on_tick)
        self.timer.start()
        self.read_state()
        self._update_clocks()
        self._refresh_claude_status()

    def _set_explicit_status(self, title, detail, error, tone=None, kind=None):
        self._has_explicit_status = True
        self._explicit_status_kind = kind
        self.window.set_status(title, detail, error, tone=tone)
        self.window.reason_row.dismiss_button.setText(
            "重试" if kind == "unreadable" else "知道了")

    def _clear_explicit_status(self):
        self._has_explicit_status = False
        self._explicit_status_kind = None
        self._hide_stale_status()

    def _dismiss_status(self):
        unreadable = self._explicit_status_kind == "unreadable"
        self._clear_explicit_status()
        if unreadable:
            self.read_state()

    def _hide_stale_status(self):
        """Without a pending message the headline alone describes the state."""
        if not self._has_explicit_status and not self.busy:
            self.window.hide_status()

    def _show_claude_state(self, running, count):
        self.window.set_claude_state(
            running, count, self._firewall_blocked, self.cutoff_triggered,
            self._cutoff_reason)

    def _clear_cutoff(self):
        self.cutoff_triggered = False
        self._cutoff_reason = ""
        card = self.window.claude_card
        self._show_claude_state(card._running, card._count)

    def _show_cutoff(self, reason):
        """Headline what went wrong and retire the now stale report."""
        self._cutoff_reason = ui_text.reason(reason)
        self.window.risk_card.set_outdated()
        try:
            count = len(claude_desktop.list_claude_processes(
                include_children=True))
        except Exception:
            # Never let a failed process scan hide the cutoff itself.
            count = self.window.claude_card._count
        self._show_claude_state(count > 0, count)

    def _make_workflow(self, browser, proxy):
        from edge_lifecycle import ClaudeGuardWorkflow
        return ClaudeGuardWorkflow(
            self.service,
            browser or WindowsBrowserLifecycle(),
            proxy or ClashProxySwitch())

    def _cleanup_for_exit(self):
        if self._cleaned_up:
            return
        self._cleaned_up = True
        if not self.preview:
            import protected_session
            protected_session.close_gate("保护程序退出")
            claude_desktop.cut_off_claude_traffic("保护程序退出")
            protected_session.stop()
        self.timer.stop()
        for task in (self._ip_task, self._detect_ip_task, self._risk_task,
                     self._nodes_task, self._process_details_task,
                     self._startup_task):
            if task is not None and task.isRunning():
                task.wait(1500)

    def _on_close(self, event):
        if self.busy:
            event.ignore()
            self.window.claude_card.set_busy_step("请等这一步完成再关闭窗口")
            return
        if (not self.window.exit_allowed and not self.preview
                and self.window.claude_card._running
                and not self.window.confirm(
                    "退出 Claude Guard",
                    "退出后就没有保护了，正在运行的 Claude 会被断网",
                    "退出并切断")):
            event.ignore()
            return
        self._cleanup_for_exit()
        event.accept()
        self.exiting.emit()

    def toggle_settings(self):
        self.window.toggle_settings()

    def _active_whitelist_ip(self):
        monitor = getattr(self, "monitor", None)
        baseline = str(getattr(monitor, "baseline_ip", "") or "").strip()
        if baseline:
            return baseline
        settings = risk_check.load_settings()
        if str(settings.get("staticIpMode") or "auto") != "manual":
            return ""
        return str(settings.get("staticIp") or "").strip()

    def _load_settings_ui(self):
        settings = risk_check.load_settings()
        self.window.set_endpoint(settings, self._active_whitelist_ip())
        self.window.settings_card.load_values(settings, self._cached_nodes)
        if not self.preview:
            self._start_load_nodes()

    def show_sample_nodes(self):
        """Fill the node list for the preview, which never contacts Clash."""
        self._cached_nodes = [
            "美国 洛杉矶 01", "美国 纽约 02", "日本 东京 01", "新加坡 01",
            "英国 伦敦 01", "德国 法兰克福 01", "加拿大 多伦多 01",
            "韩国 首尔 01", "香港 01", "法国 巴黎 01"]

    def _start_load_nodes(self):
        if self._nodes_task is not None or self._only_previewing():
            return
        self.window.settings_card.refresh_nodes_btn.setEnabled(False)
        self.window.settings_card.refresh_nodes_btn.setText("刷新中")
        task = LoadNodesTask(self.proxy)
        self._nodes_task = task
        task.done.connect(self._on_nodes_loaded)
        task.finished.connect(self._clear_nodes_task)
        task.finished.connect(task.deleteLater)
        task.start()

    def _clear_nodes_task(self):
        self._nodes_task = None
        self.window.settings_card.refresh_nodes_btn.setText("刷新节点")
        self.window.settings_card.refresh_nodes_btn.setEnabled(not self.busy)

    def _on_nodes_loaded(self, nodes):
        self._cached_nodes = list(nodes or [])
        self.window.settings_card.set_nodes(self._cached_nodes)

    def start_startup_registration(self):
        if self.preview or self._startup_task is not None:
            return
        task = StartupRegisterTask()
        self._startup_task = task
        task.failed.connect(self.show_startup_error)
        task.finished.connect(self._clear_startup_task)
        task.finished.connect(task.deleteLater)
        task.start()

    def _clear_startup_task(self):
        self._startup_task = None

    def _detect_current_exit_ip(self):
        if self._detect_ip_task is not None or self._only_previewing():
            return
        self.window.settings_card.detect_ip_btn.setEnabled(False)
        self.window.settings_card.detect_ip_btn.setText("识别中")
        task = DetectExitIpTask()
        self._detect_ip_task = task
        task.done.connect(self._on_detect_exit_ip_done)
        task.finished.connect(self._clear_detect_ip_task)
        task.finished.connect(task.deleteLater)
        task.start()

    def _clear_detect_ip_task(self):
        self._detect_ip_task = None

    def _on_detect_exit_ip_done(self, ip, error):
        card = self.window.settings_card
        card.detect_ip_btn.setText("填入当前 IP")
        card.detect_ip_btn.setEnabled(True)
        if card.mode() != "manual":
            return
        if ip:
            card.ip_input.setText(ip)
        elif error:
            card.show_error("没有识别到当前 IP\n" + error)

    def _save_settings(self, updates):
        card = self.window.settings_card
        mode = str(updates.get("staticIpMode") or "auto")
        target_node = str(updates.get("targetNode") or "").strip()
        if not target_node:
            card.show_error("请先选择一个节点")
            return
        ip_value = str(updates.get("staticIp") or "").strip()
        current = risk_check.load_settings()
        auto_switch_china = (
            bool(updates["autoSwitchChinaOnClose"])
            if "autoSwitchChinaOnClose" in updates
            else bool(current.get("autoSwitchChinaOnClose", False))
        )
        if self.window.claude_card._running or self.busy:
            unchanged = (
                str(current.get("targetNode") or "").strip() == target_node
                and str(current.get("staticIpMode") or "auto") == mode
                and (mode == "auto"
                     or str(current.get("staticIp") or "").strip() == ip_value))
            if not unchanged:
                card.show_error(
                    "请等当前操作完成再改节点或 IP" if self.busy
                    else "Claude 正在运行，请先关闭它再改节点或 IP")
                return
        if mode == "manual":
            if not risk_check.public_ipv4(ip_value):
                card.show_error("请填写有效的公网 IPv4 地址")
                return
        saved_payload = {
            "targetNode": target_node,
            "staticIpMode": mode,
            "staticIp": ip_value,
            "autoSwitchChinaOnClose": auto_switch_china,
        }
        try:
            if not self.preview:
                risk_check.save_settings(saved_payload)
        except OSError as error:
            write_error(error)
            card.show_error("没能保存，设置文件被占用或不能写入")
            return
        card.mark_saved(saved_payload)
        if not self.window.claude_card._running:
            self.monitor.set_baseline_ip("")
        self.window.set_endpoint(saved_payload, self._active_whitelist_ip())
        card.setVisible(False)
        try:
            target_region.predicted_region(target_node)
            region_error = ""
        except target_region.TargetRegionError as restricted:
            region_error = str(restricted)
        if self.busy:
            self._sync_target_region(target_node)
        else:
            self.read_state()
            if region_error:
                self._set_explicit_status(
                    "这个节点不能用于 Claude", region_error, True)
            else:
                self._clear_explicit_status()
                self.window.tip.show_done(
                    "这是预览，没有真的保存" if self.preview
                    else "节点已更换，请重新切换" if self._needs_reapply()
                    else "设置已保存")
        self.window._schedule_fit_height()
        self._refresh_claude_status()

    def _needs_reapply(self):
        """Overseas mode is set up, but for a node that is no longer chosen."""
        settings = risk_check.load_settings()
        applied = target_region.applied_region(settings).node
        return self.current_mode is None and applied not in (
            "", str(settings.get("targetNode") or "").strip())

    def _sync_target_region(self, node=None):
        """Refresh the overseas card; returns (region, restriction message)."""
        settings = risk_check.load_settings()
        node = str(settings.get("targetNode") if node is None else node or "").strip()
        applied = target_region.applied_region(settings)
        if self.current_mode == "usa":
            region, error = applied, ""
        else:
            try:
                region, error = target_region.predicted_region(node, settings), ""
            except target_region.TargetRegionError as restricted:
                region, error = target_region.DEFAULT_REGION, str(restricted)
        self.window.set_target_region(region, error)
        self._update_clocks()
        return region, error

    def _on_toggle_processes(self, _expanded):
        self._refresh_claude_status()
        self.window._schedule_fit_height()

    def _refresh_process_details(self):
        if self.preview:
            self.window.process_card.set_details({
                "processes": [],
                "service_running": False,
                "firewall_blocked": False,
            })
            return
        if self._process_details_task is not None:
            return
        task = ProcessDetailsTask()
        self._process_details_task = task
        task.done.connect(self._on_process_details_ready)
        task.finished.connect(self._clear_process_details_task)
        task.finished.connect(task.deleteLater)
        task.start()

    def _clear_process_details_task(self):
        self._process_details_task = None

    def _on_process_details_ready(self, snapshot):
        self._firewall_blocked = snapshot["firewall_blocked"]
        card = self.window.claude_card
        self._show_claude_state(card._running, card._count)
        self.window.process_card.set_details(
            snapshot, wfp_isolated=self._wfp_isolated)
        self.window._schedule_fit_height()

    def _on_tick(self):
        self._update_clocks()
        if self.preview:
            return
        self._tick_counter += 1
        if self._tick_counter % 2 == 0:
            self._refresh_claude_status()

    def _refresh_claude_status(self):
        if self.preview:
            self._show_claude_state(False, 0)
            self._hide_stale_status()
            return
        try:
            procs = claude_desktop.list_claude_processes(include_children=True)
            running = bool(procs)
            count = len(procs)
            wfp_isolated = False
            if running and not self.cutoff_triggered:
                import protected_session
                try:
                    protected_session.active_port()
                    wfp_isolated = True
                except RuntimeError:
                    self._trigger_emergency_cutoff("未发现有效的独立保护会话")
                    return
                # A launch in progress checks (and repairs) this itself.
                pids = {process.pid for process in procs}
                if not self.busy and pids != self._verified_pids:
                    if claude_desktop.runs_outside_isolation():
                        self._trigger_emergency_cutoff(
                            "Claude 更新后自己重新打开了，没有经过安全启动")
                        return
                    self._verified_pids = pids
                if self._explicit_status_kind in (
                        "launch_sent", "launch_overdue"):
                    self._has_explicit_status = False
                    self._explicit_status_kind = None
                    self.window.tip.show_done("Claude 已启动")
            claude_just_exited = (
                self._was_claude_running and not running
                and not self.cutoff_triggered and not self.busy)
            if claude_just_exited:
                import protected_session
                try:
                    protected_session.stop()
                except Exception:
                    pass
                self.monitor.set_baseline_ip("")
                self.window.set_endpoint(
                    risk_check.load_settings(), self._active_whitelist_ip())
                if self._explicit_status_kind in (
                        None, "launch_sent", "launch_overdue"):
                    self._has_explicit_status = False
                    self._explicit_status_kind = None
            self._was_claude_running = running
            self._wfp_isolated = wfp_isolated
            self._show_claude_state(running, count)
            self._hide_stale_status()
            if not self.busy and not self.switch_failed:
                self.tray_status = APP_TITLE + " · " + (
                    "已触发紧急保护" if self.cutoff_triggered else
                    "Claude 已运行" if running else "Claude 已关闭")
                self.state_changed.emit()
            if self.window.process_card.is_expanded():
                self._refresh_process_details()
            if claude_just_exited and self._should_auto_switch_china_on_close():
                self.switch_mode("china")
        except Exception:
            pass

    def _should_auto_switch_china_on_close(self):
        if self.preview or self.busy or self.cutoff_triggered:
            return False
        settings = risk_check.load_settings()
        if not bool(settings.get("autoSwitchChinaOnClose", False)):
            return False
        return self.current_mode != "china"

    def _start_ip_guard(self):
        task = IpMonitorTask(self.monitor)
        self._ip_task = task
        task.result_ready.connect(self._on_ip_guard_result)
        task.finished.connect(self._clear_ip_task)
        task.finished.connect(task.deleteLater)
        task.start()

    def _clear_ip_task(self):
        self._ip_task = None

    def _on_ip_guard_result(self, ok, reason):
        if not ok:
            self._trigger_emergency_cutoff(reason)

    def _on_background_cutoff(self, generation, reason, error):
        """Render a cutoff already executed by the background supervisor."""
        if generation is not self._launch_generation:
            return
        with self._cutoff_lock:
            self.cutoff_triggered = True
        if self._launch_task is not None:
            try:
                self._launch_task.requestInterruption()
            except RuntimeError:
                self._launch_task = None
        self.risk_status = None
        self._wfp_isolated = False
        self._was_claude_running = False
        self._firewall_blocked = claude_desktop.is_traffic_blocked()
        self.monitor.set_baseline_ip("")
        self.window.set_endpoint(
            risk_check.load_settings(), self._active_whitelist_ip())
        self.window.hide_status()
        self._show_cutoff(reason)
        self._has_explicit_status = False
        self._explicit_status_kind = None
        if error:
            self._set_explicit_status("断网没有执行成功", str(error), True)
        self.tray_status = APP_TITLE + " · 已触发紧急保护"
        if self.window.process_card.is_expanded():
            self._refresh_process_details()
        self.emergency_cutoff.emit(reason)
        self.state_changed.emit()

    def _trigger_emergency_cutoff(self, reason):
        with self._cutoff_lock:
            if self.cutoff_triggered:
                return
            self.cutoff_triggered = True
        task = getattr(self, "_launch_task", None)
        if task is not None:
            try:
                task.requestInterruption()
            except RuntimeError:
                self._launch_task = None
        self.risk_status = None
        self._wfp_isolated = False
        self._was_claude_running = False
        try:
            claude_desktop.cut_off_claude_traffic(reason)
        except Exception as error:
            self._firewall_blocked = False
            self._show_cutoff(reason)
            self._set_explicit_status("断网没有执行成功", str(error), True)
            raise
        self._firewall_blocked = claude_desktop.is_traffic_blocked()
        self.risk_status = None
        self.window.hide_status()
        self._show_cutoff(reason)
        self._has_explicit_status = False
        self._explicit_status_kind = None
        self.tray_status = APP_TITLE + " · 已触发紧急保护"
        self.read_state()
        self.emergency_cutoff.emit(reason)

    def read_state(self):
        try:
            state = self.service.read()
            settings = risk_check.load_settings()
            applied = target_region.applied_region(settings)
            current = (
                "china" if state.timezone_id.lower() == CHINA_TZ.lower()
                else "usa"
                if _overseas_state_matches(
                    state, applied, settings.get("targetNode"))
                else None)
            self.current_mode = current
            self._sync_target_region()
            if not self.busy and not self.switch_failed:
                self.tray_status = (APP_TITLE + " · 已触发紧急保护"
                                    if self.cutoff_triggered else self.risk_status
                                    or APP_TITLE + " · "
                                    + (RegionProfile.for_mode(current).name + "时区"
                                       if current else "其他时区"))
            self.window.apply_active(current, self._needs_reapply())
            self.target_mode = "china" if current == "usa" else "usa"
            self.window.set_apply_enabled(not self.busy)
            if self._explicit_status_kind == "unreadable":
                self._clear_explicit_status()
            self._hide_stale_status()
        except Exception as error:
            # Every action checks the setup itself, so nothing gets locked.
            self.current_mode = None
            self._set_explicit_status(
                "没能读取当前的时区和语言", ui_text.reason(error), True,
                kind="unreadable")
            self.window.apply_active(None)
            self.window.set_apply_enabled(not self.busy)
            self.tray_status = APP_TITLE + " · 读取失败"
        self.state_changed.emit()

    def request_switch(self, target):
        """User-initiated switch: confirm before China mode closes a running Claude."""
        if (target == "china" and not self.busy and not self.preview
                and self.window.claude_card._running
                and not self.window.confirm(
                    "切回中国模式",
                    "会先关闭正在运行的 Claude，并禁止它联网",
                    "关闭 Claude 并切换")):
            return
        self.switch_mode(target)

    def switch_mode(self, target, force=False):
        if not force and not self.cutoff_triggered and target == self.current_mode:
            return
        self._apply(target)

    def _only_previewing(self):
        if self.preview:
            self.window.tip.show_done("这是预览，不会真的执行")
        return self.preview

    def _refuses_action(self):
        return self.busy or self._only_previewing()

    def safe_launch_claude(self):
        if self._refuses_action():
            return
        try:
            claude_desktop.begin_safe_launch()
        except RuntimeError as error:
            self._set_explicit_status("已拦截 Claude 启动", str(error), True)
            return
        self.busy = True
        self.switch_failed = False
        self._clear_cutoff()
        self._launch_generation = object()
        self.risk_status = None
        self.tray_status = APP_TITLE + " · 正在安全启动"
        self.state_changed.emit()
        self.window.set_apply_enabled(False)
        self.window.risk_card.set_preparing()
        self.window.set_pending_mode("usa")
        self._set_explicit_status(
            "正在启动 Claude", "准备中", False,
            tone="busy")
        task = SafeLaunchTask(self.workflow, self.service, self.proxy)
        generation = self._launch_generation
        task.protection_callback = lambda reason, error: (
            self.background_failure.emit(generation, reason, error))
        self._launch_task = task
        task.progress.connect(self._on_progress)
        task.checking_started.connect(self.window.risk_card.set_checking)
        task.checked.connect(self._on_checked)
        task.risk_ready.connect(self._on_safe_launch_risk_ready)
        task.done.connect(self._on_safe_launch_done)
        task.failed.connect(self._on_safe_launch_failed)
        task.finished.connect(lambda: self._clear_launch_task(task))
        task.finished.connect(task.deleteLater)
        task.start()

    def _clear_launch_task(self, task):
        if self._launch_task is task:
            self._launch_task = None

    def _on_safe_launch_risk_ready(self, report):
        if isinstance(report, dict) and isinstance(report.get("items"), list):
            self.window.set_risk_items(report["items"])

    def _record_baseline_from_report(self, report):
        if not isinstance(report, dict):
            return
        for entry in report.get("items") or []:
            if entry.get("name") == risk_check.ITEM_NAMES[1]:
                if entry.get("status") == "pass":
                    detail = str(entry.get("detail") or "")
                    ip = risk_check._first_ipv4(detail)
                    if ip:
                        self.monitor.set_baseline_ip(ip)
                        self.window.set_endpoint(risk_check.load_settings(), ip)
                elif not self.window.claude_card._running:
                    self.monitor.set_baseline_ip("")
                    self.window.set_endpoint(
                        risk_check.load_settings(), self._active_whitelist_ip())
                break

    def _on_safe_launch_done(self, report):
        if self.cutoff_triggered:
            self._on_safe_launch_failed(
                RuntimeError("启动期间触发紧急保护，请重新检查环境。"), report)
            return
        self.window.set_pending_mode(None)
        self._firewall_blocked = claude_desktop.is_traffic_blocked()
        if isinstance(report, dict) and isinstance(report.get("items"), list):
            self.window.set_risk_items(report["items"])
        self._record_baseline_from_report(report)
        self.risk_status = None
        self.window.hide_status()
        self._has_explicit_status = True
        self._explicit_status_kind = "launch_sent"
        self.window.tip.show_busy("等待 Claude 打开")
        self._launch_wait.start()
        self.busy = False
        self.read_state()
        self._refresh_claude_status()

    def _on_launch_overdue(self):
        if self._explicit_status_kind != "launch_sent":
            return
        self.window.tip.dismiss_busy()
        self._set_explicit_status(
            "等待 Claude 打开", "Claude 还没有打开，可以再启动一次", False,
            kind="launch_overdue")

    def _on_safe_launch_failed(self, error, report):
        write_error(error)
        self.window.set_pending_mode(None)
        self._firewall_blocked = claude_desktop.is_traffic_blocked()
        self.switch_failed = True
        if report and isinstance(report.get("items"), list):
            self.window.set_risk_items(report["items"])
        else:
            self.window.risk_card.set_incomplete()
        self.tray_status = APP_TITLE + " · 启动已拦截"
        rejected = isinstance(error, claude_desktop.ChecksFailedError)
        self._set_explicit_status(
            "已拦截 Claude 启动",
            rejected and ui_text.failed_checks(report)
            or ui_text.reason(error), True)
        self.busy = False
        self.read_state()
        self._refresh_claude_status()

    def close_claude(self):
        if self._refuses_action():
            return
        self.busy = True
        self.switch_failed = False
        self._clear_cutoff()
        self.window.set_apply_enabled(False)
        self._set_explicit_status(
            "正在关闭 Claude", "结束 Claude 进程", False, tone="busy")
        task = CloseClaudeTask()
        self._close_task = task
        task.progress.connect(self._on_progress)
        task.done.connect(self._on_close_claude_done)
        task.failed.connect(self._on_close_claude_failed)
        task.finished.connect(task.deleteLater)
        task.start()

    def _on_close_claude_done(self):
        self._was_claude_running = False
        self._firewall_blocked = claude_desktop.is_traffic_blocked()
        self._clear_cutoff()
        self.risk_status = None
        self.monitor.set_baseline_ip("")
        self.window.set_endpoint(
            risk_check.load_settings(), self._active_whitelist_ip())
        self.busy = False
        self._clear_explicit_status()
        self.read_state()
        self._refresh_claude_status()
        if (not self.window.claude_card._running
                and self._should_auto_switch_china_on_close()):
            self._apply("china", close_claude_first=False)
        else:
            self.window.tip.show_done("Claude 已关闭")

    def _on_close_claude_failed(self, error):
        write_error(error)
        self.switch_failed = True
        self._set_explicit_status("关闭 Claude 没有完成", str(error), True)
        self.busy = False
        self.read_state()
        self._refresh_claude_status()

    def manual_recheck(self):
        if self._refuses_action():
            return
        self.busy = True
        self.window.set_apply_enabled(False)
        self.window.risk_card.set_checking()
        self._set_explicit_status(
            "正在检测", self._checking_step(0), False, tone="busy")
        self._start_risk("")

    def show_startup_error(self, error):
        write_error(error)
        self.switch_failed = True
        self._set_explicit_status("没能设置开机启动", str(error), True)
        self.tray_status = APP_TITLE + " · 开机启动失败"
        self.state_changed.emit()

    def _apply(self, target, close_claude_first=None):
        if self._refuses_action():
            return
        self.busy = True
        self.switch_failed = False
        self._clear_cutoff()
        self.risk_status = None
        self.tray_status = APP_TITLE + " · 正在切换"
        self.state_changed.emit()
        self.window.set_apply_enabled(False)
        self.window.apply_active(None)
        self.window.set_pending_mode(target)
        if target == "usa":
            self.window.risk_card.set_preparing()
        self._set_explicit_status(
            "正在切换到" + ("北京" if target == "china"
                       else self.window.target_region().place),
            "准备中", False, tone="busy")
        self.target_mode = target
        if close_claude_first is None:
            close_claude_first = (target == "china")
        task = ApplyTask(self.workflow, target, close_claude_first)
        self._apply_task = task
        task.progress.connect(self._on_progress)
        task.done.connect(lambda restarted: self._on_apply_done(target, restarted))
        task.failed.connect(self._on_apply_failed)
        task.finished.connect(task.deleteLater)
        task.start()

    def _on_progress(self, message):
        if self.busy:
            self.window.claude_card.set_busy_step(message)

    @staticmethod
    def _checking_step(done):
        total = len(risk_check.ITEM_NAMES)
        return "检测中 {}/{}".format(min(done + 1, total), total)

    def _on_checked(self, done):
        if self.busy:
            self.window.risk_card.set_progress(done)
            self.window.claude_card.set_busy_step(self._checking_step(done))

    def _on_apply_done(self, target, restarted):
        self.window.set_pending_mode(None)
        self.window.apply_active(target)
        if target == "china":
            self._firewall_blocked = claude_desktop.is_traffic_blocked()
            self._wfp_isolated = False
            self._was_claude_running = False
            self.monitor.set_baseline_ip("")
            self.window.set_endpoint(
                risk_check.load_settings(), self._active_whitelist_ip())
            self.window.risk_card.set_expanded(False)
            self.window.clear_risk()
            self.busy = False
            self._clear_explicit_status()
            if getattr(self.workflow, "clash_unreachable", False) is True:
                self._set_explicit_status(
                    "已切到北京", "没有连上 Clash，请自己确认代理已关闭", False)
            self.window.tip.show_done("已切到北京")
            self.read_state()
            self._refresh_claude_status()
        else:
            self.current_mode = target
            self.window.risk_card.set_checking()
            self._sync_target_region()
            place = target_region.applied_region().place
            self._set_explicit_status(
                "已切到{}，正在检测".format(place), self._checking_step(0),
                False, tone="busy")
            self._start_risk("已切到" + place)

    def _on_apply_failed(self, error):
        write_error(error)
        self.window.set_pending_mode(None)
        self.switch_failed = True
        if self.target_mode == "usa":
            self.window.risk_card.set_incomplete()
        self.tray_status = APP_TITLE + " · 切换未完成"
        self._set_explicit_status(
            "切换没有完成", ui_text.reason(error), True)
        self.busy = False
        self.read_state()
        self._refresh_claude_status()

    def _start_risk(self, finished_text):
        self._risk_finished_text = finished_text
        task = RiskTask(after_switch=bool(finished_text))
        task.checked.connect(self._on_checked)
        self._risk_task = task
        task.done.connect(self._on_risk_done)
        task.failed.connect(self._on_risk_failed)
        task.finished.connect(task.deleteLater)
        task.start()

    def _on_risk_done(self, report):
        self._record_baseline_from_report(report)
        self.risk_status = APP_TITLE + " · " + report["title"]
        self.window.set_risk_items(report["items"])
        self.busy = False
        self._clear_explicit_status()
        failed = sum(entry.get("status") != "pass" for entry in report["items"])
        self.window.tip.show_done("，".join(filter(None, (
            self._risk_finished_text or "检测完成",
            "{} 项没有通过".format(failed) if failed else ""))))
        self.read_state()
        self.risk_completed.emit(report)

    def _on_risk_failed(self, error):
        write_error(error)
        items = [{"name": name, "status": "unknown",
                  "detail": "检测程序未能完成，结果待确认"}
                 for name in risk_check.ITEM_NAMES]
        report = risk_check.build_report(items)
        report["title"] = "检测没有完成"
        self.risk_status = APP_TITLE + " · " + report["title"]
        self.window.risk_card.set_incomplete()
        self._set_explicit_status(report["title"], str(error), True)
        self.busy = False
        self.read_state()
        self.risk_completed.emit(report)

    def _update_clocks(self):
        now = datetime.now(timezone.utc)
        self._update_clock("china", "Asia/Shanghai", now)
        self._update_clock(
            "usa", self.window.target_region().iana_timezone, now)

    def _update_clock(self, prefix, name, now):
        try:
            local = now.astimezone(ZoneInfo(name))
            offset = local.utcoffset()
            minutes = int(offset.total_seconds() // 60) if offset else 0
            sign = "+" if minutes >= 0 else "−"
            value = abs(minutes)
            text = "UTC{}{:02d}:{:02d}".format(sign, value // 60, value % 60)
            daylight = bool(local.dst() and local.dst().total_seconds())
            self.window.set_clock(
                prefix, local.strftime("%H:%M"), _date_text(local), text,
                daylight)
        except Exception:
            self.window.set_clock(prefix, "—", "", "—", False)

    @property
    def is_busy(self):
        return self.busy

    @property
    def tray_status_text(self):
        return self.tray_status


class TrayHost(QObject):
    def __init__(self, window, controller):
        super().__init__()
        self.window = window
        self.controller = controller
        self.tray = QSystemTrayIcon(QIcon(str(ICON_PATH)))
        self.tray.setToolTip(APP_TITLE)
        menu = QMenu()
        self.status_action = QAction(APP_TITLE, menu)
        self.status_action.setEnabled(False)
        self.open_action = QAction("打开主窗口", menu)
        self.launch_action = QAction("安全启动 Claude", menu)
        self.kill_action = QAction("关闭 Claude", menu)
        self.china_action = QAction("切回中国模式", menu)
        self.usa_action = QAction("切至海外模式", menu)
        self.quit_action = QAction("退出", menu)

        self.open_action.triggered.connect(self.show_window)
        self.launch_action.triggered.connect(controller.safe_launch_claude)
        self.kill_action.triggered.connect(controller.close_claude)
        self.china_action.setCheckable(True)
        self.usa_action.setCheckable(True)
        self.china_action.triggered.connect(
            lambda: controller.request_switch("china"))
        self.usa_action.triggered.connect(
            lambda: controller.request_switch("usa"))
        self.quit_action.triggered.connect(self.confirm_exit)

        menu.addAction(self.status_action)
        menu.addSeparator()
        menu.addAction(self.open_action)
        menu.addSeparator()
        menu.addAction(self.launch_action)
        menu.addAction(self.kill_action)
        menu.addSeparator()
        menu.addAction(self.china_action)
        menu.addAction(self.usa_action)
        menu.addSeparator()
        menu.addAction(self.quit_action)
        self.menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._activated)
        self.tray.messageClicked.connect(self.show_window)
        self.tray.show()
        controller.state_changed.connect(self.update_state)
        controller.risk_completed.connect(self.on_risk_completed)
        controller.emergency_cutoff.connect(self.on_emergency_cutoff)
        controller.exiting.connect(self._on_exiting)
        self.update_state()

    def _activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show_window()

    def show_window(self):
        self.window.show()
        self.window.setWindowState(
            self.window.windowState() & ~Qt.WindowMinimized)
        self.window.raise_()
        self.window.activateWindow()

    def confirm_exit(self):
        """Tray "退出": warn first, because exiting cuts Claude's network."""
        if self.controller.is_busy:
            return False
        if self.window.claude_card._running and not self.window.confirm(
                "退出 Claude Guard",
                "退出后就没有保护了，正在运行的 Claude 会被断网",
                "退出并切断"):
            return False
        return self.try_exit()

    def _on_exiting(self):
        self.tray.hide()
        QApplication.quit()

    def try_exit(self):
        if self.controller.is_busy:
            return False
        self.window.exit_allowed = True
        self.tray.hide()
        if self.window.isVisible():
            self.window.close()
        else:
            cleanup = getattr(self.controller, "_cleanup_for_exit", None)
            if callable(cleanup):
                cleanup()
        QApplication.quit()
        return True

    def on_risk_completed(self, report):
        self.show_window()
        icon = (QSystemTrayIcon.Warning if report["hasRisk"]
                else QSystemTrayIcon.Information)
        self.tray.showMessage(
            report["title"], "点击查看结果", icon, 8000)

    def on_emergency_cutoff(self, reason):
        self.show_window()
        self.tray.showMessage(
            "已切断 Claude 的网络" if self.window.claude_card._blocked
            else "没能确认 Claude 已断网",
            ui_text.reason(reason),
            QSystemTrayIcon.Critical, 15000)

    def update_state(self):
        enabled = not self.controller.is_busy
        running = bool(self.window.claude_card._running)
        self.launch_action.setText("Claude 已运行" if running else "安全启动 Claude")
        self.launch_action.setEnabled(enabled and not running)
        self.kill_action.setEnabled(enabled)
        self.china_action.setEnabled(enabled)
        self.usa_action.setEnabled(enabled)
        self.quit_action.setEnabled(enabled)
        current = getattr(self.controller, "current_mode", None)
        current = current if isinstance(current, str) else None
        cutoff = getattr(self.controller, "cutoff_triggered", False) is True
        region = self.window.target_region()
        self.usa_action.setText(f"切至{region.country}模式（{region.place}）")
        for mode, action in (("china", self.china_action), ("usa", self.usa_action)):
            action.setChecked(current == mode)
            action.setEnabled(enabled and (current != mode or cutoff))
        text = self.controller.tray_status_text
        self.status_action.setText(text)
        self.tray.setToolTip(text[:63])


class InstanceMessageFilter(QAbstractNativeEventFilter):
    def __init__(self, message, show_callback, exit_callback, is_busy):
        super().__init__()
        self.message = message
        self.show_callback = show_callback
        self.exit_callback = exit_callback
        self.is_busy = is_busy

    def nativeEventFilter(self, event_type, message):
        try:
            msg = wintypes.MSG.from_address(int(message))
        except Exception:
            return False, 0
        if msg.message != self.message:
            return False, 0
        if msg.wParam == 1:
            QTimer.singleShot(0, self.show_callback)
            return True, 1
        if msg.wParam == 2:
            if self.is_busy():
                return True, 0
            QTimer.singleShot(0, self.exit_callback)
            return True, 1
        return False, 0


class InstanceWindow(QWidget):
    def __init__(self, name):
        super().__init__()
        self.setWindowTitle(name)
        self.setAttribute(Qt.WA_DontShowOnScreen, True)
        self.resize(0, 0)
        self.winId()


def _set_dpi_awareness():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _parse_arguments(arguments):
    if arguments[:1] == ["--capture"]:
        if len(arguments) < 2:
            raise ValueError("无法识别的启动参数。")
        scale = 1.0
        if len(arguments) > 2:
            try:
                scale = float(arguments[2])
            except ValueError as error:
                raise ValueError("无效的截图缩放比例。") from error
            if not 0.5 <= scale <= 3:
                raise ValueError("无效的截图缩放比例。")
        if len(arguments) > 3:
            raise ValueError("无法识别的启动参数。")
        return True, scale, False, False, False, None
    startup = False
    preview = False
    exit_flag = False
    expected_sid = None
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        if argument == "--tray-startup" and not startup:
            startup = True
        elif argument == "--preview" and not preview:
            preview = True
        elif (argument == "--expected-sid" and expected_sid is None
              and index + 1 < len(arguments)):
            index += 1
            expected_sid = arguments[index]
        elif argument == "--exit" and len(arguments) == 1:
            exit_flag = True
        else:
            raise ValueError("无法识别的启动参数。")
        index += 1
    return False, 1.0, startup, preview, exit_flag, expected_sid


def _instance_name():
    return (INSTANCE_PREFIX + win32util.current_sid() + "."
            + str(win32util.current_session_id()))


def _create_application():
    """Set the process identity before Qt creates any native windows."""
    if sys.platform == "win32":
        os.environ.setdefault("QT_QPA_PLATFORM", "windows:fontengine=freetype")
        set_app_id = (
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID)
        set_app_id.argtypes = [wintypes.LPCWSTR]
        set_app_id.restype = ctypes.c_long
        result = set_app_id(APP_USER_MODEL_ID)
        if result != 0:
            raise OSError(result, "Unable to set the application identity.")
    app = QApplication(sys.argv)
    _ensure_app_fonts()
    app.setWindowIcon(QIcon(str(ICON_PATH)))
    app.setQuitOnLastWindowClosed(False)
    app.setStyle(GuardStyle())
    app.setFont(QFont("Figtree"))
    if hasattr(app.styleHints(), "setColorScheme"):
        # The palette is light, so title bars and menus must not turn dark.
        app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    app.setStyleSheet(QSS)
    return app


def _run_capture(path, scale, preview):
    app = _create_application()
    window = MainWindow()
    controller = Controller(window, preview=True)
    controller._update_clocks()
    window.set_apply_enabled(True)
    window.show()
    app.processEvents()
    controller._update_clocks()
    app.processEvents()
    image = window.centralWidget().grab()
    if scale != 1.0:
        image = image.scaled(
            int(image.width() * scale), int(image.height() * scale),
            Qt.KeepAspectRatio, Qt.SmoothTransformation)
    if not image.save(str(path), "PNG"):
        raise RuntimeError("无法写入截图文件。")
    window.exit_allowed = True
    window.close()
    return 0


def _run_preview():
    """Show the window without administrator rights or a running instance."""
    _set_dpi_awareness()
    app = _create_application()
    window = MainWindow()
    controller = Controller(window, preview=True)
    # No tray icon in preview: closing the window must really exit.
    window.exit_allowed = True
    app.setQuitOnLastWindowClosed(True)
    controller.show_sample_nodes()
    window.show()
    return app.exec()


def main(arguments=None):
    arguments = list(sys.argv[1:] if arguments is None else arguments)
    capture = False
    preview = False
    startup = False
    exit_flag = False
    expected_sid = None
    try:
        capture, scale, startup, preview, exit_flag, expected_sid = (
            _parse_arguments(arguments))
    except ValueError as error:
        win32util.message_box(str(error), APP_TITLE, True)
        return 1
    try:
        if capture:
            _set_dpi_awareness()
            return _run_capture(arguments[1], scale, preview)
        if preview:
            return _run_preview()
        sid = win32util.current_sid()
        session = win32util.current_session_id()
        instance_name = INSTANCE_PREFIX + sid + "." + str(session)
        command_message = win32util.register_window_message(
            instance_name + ".Command")
        if exit_flag:
            return 0 if win32util.notify_existing_instance(
                instance_name, command_message, True) else 2
        if not win32util.is_admin():
            if startup:
                raise RuntimeError(
                    "开机任务未以所需权限运行，请从桌面打开工具修复开机启动设置。")
            if expected_sid is not None:
                raise RuntimeError("未能获得管理员权限，已停止启动。")
            if win32util.notify_existing_instance(
                    instance_name, command_message, False):
                return 0
            if not win32util.run_elevated(["--expected-sid", sid]):
                win32util.message_box(
                    "已取消管理员授权，未修改任何设置。", APP_TITLE, False)
            return 0
        if expected_sid is not None and sid != expected_sid:
            raise RuntimeError(
                "提升权限时使用了其他账户，已停止。请使用原账户授权，避免修改错误账户的 Edge 语言。")
        _set_dpi_awareness()
        app = _create_application()
        mutex_handle = win32util.create_mutex("Local\\" + instance_name)
        if not win32util.acquire_mutex(mutex_handle, 0):
            notified = win32util.notify_existing_instance(
                instance_name, command_message, False)
            win32util.close_handle(mutex_handle)
            if not notified and not startup:
                win32util.message_box(
                    "检测到工具已在后台运行，但未能自动唤醒其窗口。\n"
                    "请查看右下角系统托盘图标，或在任务管理器中结束旧进程后重试。",
                    APP_TITLE, True)
            return 0
        window = MainWindow()
        controller = Controller(window)
        tray = TrayHost(window, controller)
        message_window = InstanceWindow(instance_name)
        win32util.allow_window_message(
            int(message_window.winId()), command_message)
        message_filter = InstanceMessageFilter(
            command_message, tray.show_window, tray.try_exit,
            lambda: controller.is_busy)
        app.installNativeEventFilter(message_filter)
        if startup:
            QTimer.singleShot(0, lambda: controller.switch_mode("china", force=True))
        else:
            tray.show_window()
        result = app.exec()
        tray.tray.hide()
        win32util.release_mutex(mutex_handle)
        win32util.close_handle(mutex_handle)
        return result
    except Exception as error:
        path = write_error(error)
        if capture:
            print(str(error), file=sys.stderr)
        elif not startup:
            win32util.message_box(
                str(error) + "\n\n错误记录：" + path,
                APP_TITLE + " 未能启动", True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
