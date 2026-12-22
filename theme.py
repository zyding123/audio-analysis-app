#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""主题层：设计 token / QSS 模板 / QPalette / 自绘图标。

方向「测量台 / The Meter Deck」：
  · 中性石墨（暗）/ 雾白（浅）做底，只有一种「信号青」承担强调语义；
  · 红 = 超限/错误，琥珀 = 疑似/告警，青 = 强调；其余一律让位给数据；
  · 颜色 = 注意力，不是装饰。

约定：
  · 单一 QSS_TEMPLATE + string.Template（`$token`）产出浅/深两套（不用 str.format，
    QSS 里的花括号会和 format 冲突）；
  · 不在 QSS 里写 font-family（会破坏 CJK + emoji 回退）；等宽字体只在代码里设；
  · 需要箭头的下拉/微调框用「动态生成的 PNG」而不是 QSS 的 border 三角形 hack；
  · 图标均由 `glyph_pixmap()` 现画（跟随主题色），并按 (kind,w,h,color,dpr) 缓存。
"""
from __future__ import annotations

import os
import tempfile
from string import Template

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor, QFont, QPainter, QPalette, QPen, QPixmap, QPolygonF,
)

# --------------------------------------------------------------------------- #
# 1. Token
# --------------------------------------------------------------------------- #

T_LIGHT = {
    "bg": "#F4F6F8", "surface": "#FFFFFF", "elevated": "#FFFFFF",
    "sunken": "#EDF1F4", "hover": "#EEF2F5", "track": "#D9E1E8",
    "border": "#DCE4EA", "border_strong": "#C6D0D9", "border_hover": "#A6B4C0",
    "divider": "#E9EEF2",
    "text_primary": "#131A21", "text_secondary": "#4C5A64",
    "text_tertiary": "#5E6C77", "text_disabled": "#9DA9B3", "text_inverse": "#FFFFFF",
    "accent": "#0A8077", "accent_hover": "#087066", "accent_pressed": "#065E56",
    "accent_text": "#076E64", "accent_soft": "#E1F5F2", "accent_soft_hover": "#D2F0EA",
    "accent_grad_end": "#12A093", "accent_rgb": "10, 128, 119",
    "success": "#127550", "success_soft": "#E3F6EC",
    "warning": "#8A5A06", "warning_soft": "#FCEFD8",
    "danger": "#C0342B", "danger_soft": "#FCE8E6",
    "shadow": "#0F1E2B",          # 仅 Dock 的 QGraphicsDropShadowEffect 基色（P1）
}

T_DARK = {
    "bg": "#101214", "surface": "#171A1D", "elevated": "#1F2328",
    "sunken": "#0B0D0E", "hover": "#1E2226", "track": "#242A2F",
    "border": "#2A3037", "border_strong": "#3A424B", "border_hover": "#4C5661",
    "divider": "#22272C",
    "text_primary": "#E9EEF3", "text_secondary": "#A3AEBA",
    "text_tertiary": "#808D9A", "text_disabled": "#55616D", "text_inverse": "#0C1214",
    "accent": "#2CCFBF", "accent_hover": "#46DDCD", "accent_pressed": "#1FB3A5",
    "accent_text": "#5FE3D4", "accent_soft": "#1A3334", "accent_soft_hover": "#203C3D",
    "accent_grad_end": "#5FE3D4", "accent_rgb": "44, 207, 191",
    "success": "#3DD68C", "success_soft": "#11301F",
    "warning": "#F5B54A", "warning_soft": "#33270F",
    "danger": "#FF6B5E", "danger_soft": "#3C1B1A",
    "shadow": "#000000",
}

TOKENS = {"light": T_LIGHT, "dark": T_DARK}

# 等宽字体族（只用于数字 / 时间码 / 版本号；不含 CJK，中文自动回退系统字体）
MONO_FAMILIES = ["SF Mono", "Menlo", "JetBrains Mono", "Cascadia Mono",
                 "Consolas", "monospace"]

_FONT_CACHE: dict = {}


def mono_font(pixel_size: int = 12, medium: bool = False) -> QFont:
    """等宽字体（数字列 / 时间码 / 版本号）。"""
    key = (int(pixel_size), bool(medium))
    font = _FONT_CACHE.get(key)
    if font is None:
        font = QFont()
        font.setFamilies(MONO_FAMILIES)
        font.setPixelSize(int(pixel_size))
        font.setWeight(QFont.Weight.Medium if medium else QFont.Weight.Normal)
        _FONT_CACHE[key] = font
    return font


# --------------------------------------------------------------------------- #
# 2. 自绘图标（替代 standardIcon / emoji / QSS 箭头 hack）
# --------------------------------------------------------------------------- #

_GLYPH_CACHE: dict = {}
_ASSET_DIR = os.path.join(tempfile.gettempdir(), "audio_analysis_ui")


def glyph_pixmap(kind: str, width: int, height: int, color: str,
                 dpr: float = 1.0) -> QPixmap:
    """生成矢量图标位图（逻辑尺寸 width×height，按 dpr 超采样）。"""
    try:
        dpr = max(1.0, float(dpr))
    except (TypeError, ValueError):
        dpr = 1.0
    key = (kind, int(width), int(height), str(color), round(dpr, 2))
    cached = _GLYPH_CACHE.get(key)
    if cached is not None:
        return cached
    pm = QPixmap(max(1, int(round(width * dpr))), max(1, int(round(height * dpr))))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    try:
        p.setRenderHint(QPainter.Antialiasing, True)
        _paint_glyph(p, kind, float(width), float(height), QColor(color))
    finally:
        p.end()
    _GLYPH_CACHE[key] = pm
    return pm


def _paint_glyph(p: QPainter, kind: str, w: float, h: float, color: QColor) -> None:
    pen = QPen(color)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    if kind == "play":
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawPolygon(QPolygonF([
            QPointF(w * 0.26, h * 0.12), QPointF(w * 0.26, h * 0.88),
            QPointF(w * 0.88, h * 0.50)]))
    elif kind == "pause":
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        bw = w * 0.26
        p.drawRoundedRect(QRectF(w * 0.20, h * 0.14, bw, h * 0.72), bw / 2, bw / 2)
        p.drawRoundedRect(QRectF(w * 0.54, h * 0.14, bw, h * 0.72), bw / 2, bw / 2)
    elif kind == "search":
        pen.setWidthF(max(1.2, w * 0.11))
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        r = w * 0.29
        cx, cy = w * 0.42, h * 0.42
        p.drawEllipse(QPointF(cx, cy), r, r)
        pen.setWidthF(max(1.4, w * 0.13))
        p.setPen(pen)
        p.drawLine(QPointF(cx + r * 0.74, cy + r * 0.74), QPointF(w * 0.92, h * 0.92))
    elif kind in ("chevron", "chevron_down", "chevron_up"):
        pen.setWidthF(max(1.2, h * 0.24))
        p.setPen(pen)
        if kind == "chevron_up":
            pts = [QPointF(w * 0.12, h * 0.72), QPointF(w * 0.50, h * 0.28),
                   QPointF(w * 0.88, h * 0.72)]
        else:
            pts = [QPointF(w * 0.12, h * 0.28), QPointF(w * 0.50, h * 0.72),
                   QPointF(w * 0.88, h * 0.28)]
        p.drawPolyline(QPolygonF(pts))
    elif kind == "check":
        pen.setWidthF(max(1.6, w * 0.14))
        p.setPen(pen)
        p.drawPolyline(QPolygonF([
            QPointF(w * 0.16, h * 0.52), QPointF(w * 0.40, h * 0.78),
            QPointF(w * 0.86, h * 0.24)]))
    elif kind == "wave":
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        n = 5
        bw = w * 0.11
        gap = (w - n * bw) / (n - 1)
        for i, ratio in enumerate((0.34, 0.68, 1.0, 0.68, 0.34)):
            bh = max(2.0, h * ratio)
            p.drawRoundedRect(
                QRectF(i * (bw + gap), (h - bh) / 2.0, bw, bh), bw / 2, bw / 2)
    elif kind == "sidebar":
        # 圆角竖矩形 + 左侧竖分割线（PageHeader 的 28×28 侧栏开关）
        pen.setWidthF(max(1.3, w * 0.10))
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        pad_x, pad_y = w * 0.125, h * 0.10
        p.drawRoundedRect(QRectF(pad_x, pad_y, w - 2 * pad_x, h - 2 * pad_y),
                          w * 0.16, w * 0.16)
        split_x = pad_x + (w - 2 * pad_x) * 0.34
        p.drawLine(QPointF(split_x, pad_y + 1.2), QPointF(split_x, h - pad_y - 1.2))
    elif kind == "brand":
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        bw = w * 0.114
        gap = w * 0.136
        total = 3 * bw + 2 * gap
        x0 = (w - total) / 2.0
        for i, ratio in enumerate((6.0 / 22.0, 11.0 / 22.0, 8.0 / 22.0)):
            bh = max(2.0, h * ratio)
            p.drawRoundedRect(
                QRectF(x0 + i * (bw + gap), (h - bh) / 2.0, bw, bh), bw / 2, bw / 2)


def _asset_png(kind: str, width: int, height: int, color: str, theme: str) -> str:
    """把图标落成 PNG（供 QSS 的 `image: url()` 使用），返回正斜杠绝对路径。"""
    name = f"{kind}_{theme}_{width}x{height}_{str(color).lstrip('#')}.png"
    path = os.path.join(_ASSET_DIR, name)
    try:
        if not os.path.exists(path):
            os.makedirs(_ASSET_DIR, exist_ok=True)
            pm = glyph_pixmap(kind, width, height, color, dpr=1.0)
            pm.save(path, "PNG")
        return path.replace("\\", "/")
    except Exception:  # noqa: BLE001 —— 资产写不出时退回空路径（QSS 只是不画图）
        return ""


def _asset_tokens(theme: str) -> dict:
    t = TOKENS.get(theme, T_LIGHT)
    key = theme if theme in TOKENS else "light"
    return {
        "chevron_icon": _asset_png("chevron", 10, 6, t["text_secondary"], key),
        "spin_up_icon": _asset_png("chevron_up", 8, 5, t["text_secondary"], key),
        "spin_down_icon": _asset_png("chevron_down", 8, 5, t["text_secondary"], key),
        "check_icon": _asset_png("check", 16, 16, t["text_inverse"], key),
    }


# --------------------------------------------------------------------------- #
# 3. QSS 模板（唯一来源；浅/深通过 token 替换）
# --------------------------------------------------------------------------- #

QSS_TEMPLATE = """
/* ───────────── 基础：只给颜色，不给 background ───────────── */
QWidget { color: $text_primary; }
QMainWindow, QDialog { background: $bg; }
QLabel { font-size: 13px; }
QToolTip {
    background: $elevated; color: $text_primary;
    border: 1px solid $border_strong; border-radius: 6px;
    padding: 6px 8px; font-size: 12px;
}

/* ───────────── App Shell：PageHeader（h56）+ 品牌瓦片 + 计数 chips ───────────── */
QFrame#pageHeader { background: transparent; border: none; }
/* 注意 Qt QSS 的 width/height 是 content-box：26 内容 + 1px 边×2 = 28 总尺寸 */
QPushButton#btnLibrary {
    background: transparent; border: 1px solid transparent; border-radius: 8px; padding: 0;
    min-width: 26px; max-width: 26px; min-height: 26px; max-height: 26px;
}
QPushButton#btnLibrary:hover { background: $hover; }
QPushButton#btnLibrary:pressed { background: $sunken; padding-top: 1px; }
QPushButton#btnLibrary:focus { border: 1px solid $accent; }
QPushButton#btnLibrary:checked { background: $accent_soft; border: 1px solid $accent; }
QPushButton#btnLibrary:checked:hover { background: $accent_soft_hover; border-color: $accent; }
QPushButton#btnLibrary:checked:focus { border: 2px solid $accent; }
QPushButton#btnOpen { padding: 0 14px; }          /* 28 内容 + 1px 边 = 30 高（同 Header 档） */
QPushButton#btnSettings { padding: 0 12px; }
QLabel#title { font-size: 20px; font-weight: 700; color: $text_primary; }
QLabel#brandMark {
    background: $accent_soft;
    border: 1px solid rgba($accent_rgb, 0.35);
    border-radius: 7px;
}
QLabel#chip {
    min-height: 20px; max-height: 20px; border-radius: 11px; padding: 0 9px;
    background: $surface; border: 1px solid $border; color: $text_secondary;
    font-size: 11px; font-weight: 600;
}
QLabel#chip[tone="warning"] { background: $warning_soft; border-color: transparent; color: $warning; }
QLabel#chip[tone="danger"]  { background: $danger_soft;  border-color: transparent; color: $danger; }
QFrame#toolbarSep { background: $divider; border: none; max-width: 1px; min-width: 1px; }

/* ───────────── 按钮：secondary 基础 + variant 增量 ───────────── */
QPushButton {
    color: $text_primary; background: $surface;
    border: 1px solid $border_strong; border-radius: 8px;
    padding: 0 12px; min-height: 28px; max-height: 28px;
    font-size: 13px; font-weight: 500;
}
QPushButton:hover { background: $hover; border-color: $border_hover; }
QPushButton:pressed { background: $sunken; padding-top: 1px; }
QPushButton:disabled { color: $text_disabled; background: $sunken; border-color: $divider; }
QPushButton:focus { border: 1px solid $accent; }

QPushButton[variant="primary"] {
    background: $accent; color: $text_inverse; border: 1px solid $accent; font-weight: 600;
}
QPushButton[variant="primary"]:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton[variant="primary"]:pressed { background: $accent_pressed; border-color: $accent_pressed; }
QPushButton[variant="primary"]:disabled { background: $sunken; color: $text_disabled; border-color: $divider; }

QPushButton[variant="ghost"] { background: transparent; border-color: transparent; color: $text_secondary; }
QPushButton[variant="ghost"]:hover { background: $hover; color: $text_primary; border-color: transparent; }
QPushButton[variant="ghost"]:pressed { background: $sunken; padding-top: 1px; }
QPushButton[variant="ghost"]:disabled { color: $text_disabled; background: transparent; border-color: transparent; }

QPushButton[variant="danger"] { background: transparent; border-color: transparent; color: $danger; }
QPushButton[variant="danger"]:hover { background: $danger_soft; border-color: transparent; }
QPushButton[variant="danger"]:pressed { background: $danger_soft; color: $danger; padding-top: 1px; }
QPushButton[variant="danger"]:disabled { color: $text_disabled; background: transparent; border-color: transparent; }

/* 可切换按钮：checked = 软底 + 强调色文字；checked 已占 1px 边 → 焦点加粗到 2px */
QPushButton:checked { background: $accent_soft; color: $accent_text; border: 1px solid $accent; }
QPushButton:checked:hover { background: $accent_soft_hover; color: $accent_text; border-color: $accent; }
QPushButton:checked:focus { border: 2px solid $accent; padding: 0 11px; }
QPushButton[variant="ghost"]:checked { background: $accent_soft; color: $accent_text; border: 1px solid $accent; }
QPushButton[variant="ghost"]:checked:hover { background: $accent_soft_hover; color: $accent_text; border-color: $accent; }
QPushButton[variant="ghost"]:checked:pressed { background: $accent_soft_hover; padding-top: 1px; }
QPushButton[variant="ghost"]:checked:focus { border: 2px solid $accent; padding: 0 11px; }

/* 播放 / 暂停：36px 圆形按钮（Transport Dock） */
QPushButton#btnPlay {
    background: $accent; border: 1px solid $accent; border-radius: 18px; padding: 0;
    min-width: 34px; max-width: 34px; min-height: 34px; max-height: 34px;  /* 34+2边 = 36 圆钮 */
}
QPushButton#btnPlay:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton#btnPlay:pressed { background: $accent_pressed; border-color: $accent_pressed; padding-top: 1px; }
QPushButton#btnPlay:focus { border: 2px solid $text_primary; padding: 0; }
QPushButton#btnPlay:disabled { background: $sunken; border-color: $divider; }
QPushButton#btnPause {
    background: $surface; border: 1px solid $border_strong; border-radius: 18px; padding: 0;
    min-width: 34px; max-width: 34px; min-height: 34px; max-height: 34px;
}
QPushButton#btnPause:hover { background: $hover; border-color: $border_hover; }
QPushButton#btnPause:pressed { background: $sunken; padding-top: 1px; }
QPushButton#btnPause:focus { border: 2px solid $accent; padding: 0; }
QPushButton#btnPause:disabled { background: $sunken; border-color: $divider; }

/* ───────────── 侧栏曲库墙（全高 App Shell 侧栏；QWidget 子类 → 纯 id + WA_StyledBackground） ───────────── */
#libraryPanel { background: $surface; border: none; border-right: 1px solid $divider; }
#libraryPanel[dragOver="true"] { border-right: 1px solid $accent; }
QFrame#brandBlock { background: transparent; border: none; }
QLabel#brandTitle { font-size: 15px; font-weight: 700; color: $text_primary; }
QLabel#brandSubtitle { font-size: 11px; font-weight: 500; color: $text_secondary; }
QLabel#librarySection { font-size: 11px; font-weight: 600; color: $text_secondary; }
QLabel#libraryCount { font-size: 11px; color: $text_tertiary; }
QFrame#sidebarSep { background: $divider; border: none; min-height: 1px; max-height: 1px; }
QLabel#libraryTitle { font-size: 13px; font-weight: 600; color: $text_primary; }

/* ───────────── 主卡内 DropZone：Hero（compact=false）↔ rail（compact=true） ───────────── */
QFrame#dropZone[compact="false"] {
    background: transparent; border: 1px solid transparent; border-radius: 13px;
}
QFrame#dropZone[compact="false"][dragOver="true"] {
    background: $accent_soft; border: 1px solid $accent;
}
QFrame#dropZone[compact="true"] {
    background: transparent; border: none; border-bottom: 1px solid $divider; border-radius: 0;
}
QFrame#dropZone[compact="true"][dragOver="true"] { background: $accent_soft; }
QLabel#dropIcon {
    background: $accent_soft;
    border: 1px solid rgba($accent_rgb, 0.25);
    border-radius: 16px;
}
QLabel#dropText { font-size: 15px; font-weight: 600; color: $text_primary; }
QLabel#dropText[compact="true"] { font-size: 12px; font-weight: 400; color: $text_tertiary; }
QLabel#dropText[dragOver="true"] { color: $accent_text; }
QLabel#dropHint { font-size: 12px; color: $text_tertiary; }
QLabel#dropShortcut { font-size: 12px; color: $text_tertiary; }

/* ───────────── 结果表（外层 #tableCard 负责圆角边框） ───────────── */
QFrame#tableCard { background: $surface; border: 1px solid $border; border-radius: 14px; }
QFrame#tableCard[keyFocus="true"] { border: 1px solid $accent; }
QTableWidget {
    background: transparent; border: none; outline: 0;
    font-size: 12px; color: $text_primary;
    selection-background-color: $accent_soft; selection-color: $text_primary;
    gridline-color: $divider;
}
QTableWidget::item { padding: 0 8px; border: none; border-bottom: 1px solid $divider; }
QTableWidget::item:selected { background: $accent_soft; color: $text_primary; }
QHeaderView { background: transparent; border: none; }
QHeaderView::section {
    background: transparent; color: $text_secondary;
    font-size: 11px; font-weight: 600;
    border: none; border-bottom: 1px solid $border;
    padding: 0 8px;
}
QTableCornerButton::section { background: transparent; border: none; }

/* ───────────── 列表（曲库） ───────────── */
QListWidget {
    background: transparent; border: none; outline: 0;
    font-size: 13px; color: $text_primary;
}
QListWidget::item { height: 32px; padding: 0 10px; margin: 1px 0; border-radius: 8px; color: $text_primary; }
QListWidget::item:hover { background: $hover; }
QListWidget::item:selected { background: $accent_soft; color: $accent_text; }
QListWidget::item:selected:hover { background: $accent_soft_hover; color: $accent_text; }

/* ───────────── 输入控件 ───────────── */
QLineEdit {
    background: $sunken; color: $text_primary;
    border: 1px solid $border_strong; border-radius: 8px;
    padding: 0 10px; min-height: 30px; font-size: 13px;
    selection-background-color: $accent; selection-color: $text_inverse;
}
QLineEdit:hover { border-color: $border_hover; }
QLineEdit:focus { border: 2px solid $accent; padding: 0 9px; }
QLineEdit:disabled { color: $text_disabled; background: $sunken; border-color: $divider; }
QLineEdit#librarySearch { padding-left: 28px; }
QLineEdit#librarySearch:focus { padding-left: 27px; }

QComboBox, QDoubleSpinBox, QSpinBox, QAbstractSpinBox {
    background: $sunken; color: $text_primary;
    border: 1px solid $border_strong; border-radius: 8px;
    padding: 0 10px; min-height: 28px; font-size: 13px;
    selection-background-color: $accent; selection-color: $text_inverse;
}
QComboBox:hover, QDoubleSpinBox:hover, QSpinBox:hover { border-color: $border_hover; }
QComboBox:focus, QDoubleSpinBox:focus, QSpinBox:focus { border: 2px solid $accent; padding: 0 9px; }
QComboBox:disabled, QDoubleSpinBox:disabled, QSpinBox:disabled { color: $text_disabled; }
QComboBox::drop-down {
    subcontrol-origin: padding; subcontrol-position: top right;
    width: 24px; border: none; background: transparent;
}
QComboBox::down-arrow { image: url($chevron_icon); width: 10px; height: 6px; }
QComboBox QAbstractItemView {
    background: $elevated; color: $text_primary;
    border: 1px solid $border_strong; border-radius: 6px; padding: 4px; outline: 0;
    selection-background-color: $accent_soft; selection-color: $accent_text;
}
QComboBox QAbstractItemView::item { min-height: 26px; padding: 0 8px; }

QDoubleSpinBox::up-button, QSpinBox::up-button {
    subcontrol-origin: border; subcontrol-position: top right;
    width: 18px; background: transparent; border: none;
    border-left: 1px solid $divider; border-top-right-radius: 8px;
}
QDoubleSpinBox::down-button, QSpinBox::down-button {
    subcontrol-origin: border; subcontrol-position: bottom right;
    width: 18px; background: transparent; border: none;
    border-left: 1px solid $divider; border-bottom-right-radius: 8px;
}
QDoubleSpinBox::up-button:hover, QSpinBox::up-button:hover,
QDoubleSpinBox::down-button:hover, QSpinBox::down-button:hover { background: $hover; }
QDoubleSpinBox::up-arrow, QSpinBox::up-arrow { image: url($spin_up_icon); width: 8px; height: 5px; }
QDoubleSpinBox::down-arrow, QSpinBox::down-arrow { image: url($spin_down_icon); width: 8px; height: 5px; }

/* ───────────── 复选框 ───────────── */
QCheckBox {
    color: $text_primary; spacing: 8px; font-size: 13px;
    border: 1px solid transparent; border-radius: 6px; padding: 2px 4px;
    background: transparent;
}
QCheckBox:focus { border-color: $accent; }
QCheckBox:disabled { color: $text_disabled; }
QCheckBox::indicator {
    width: 16px; height: 16px; border-radius: 4px;
    border: 1px solid $border_strong; background: $surface;
}
QCheckBox::indicator:hover { border-color: $accent; }
QCheckBox::indicator:checked { background: $accent; border-color: $accent; image: url($check_icon); }
QCheckBox::indicator:disabled { background: $sunken; border-color: $divider; }

/* ───────────── 分组卡片（标题在卡片外上方） ───────────── */
QGroupBox {
    background: $surface; border: 1px solid $border; border-radius: 12px;
    margin-top: 26px; padding: 14px 14px 12px 14px;
    font-size: 13px;
}
QGroupBox::title {
    subcontrol-origin: margin; subcontrol-position: top left;
    left: 2px; top: 4px; padding: 0;
    font-size: 13px; font-weight: 600; color: $text_secondary;
    background: $bg;
}
QGroupBox > QLabel { color: $text_secondary; }

/* ───────────── 进度 / 状态 ───────────── */
QProgressBar {
    background: $track; border: none; border-radius: 3px;
    min-height: 6px; max-height: 6px;
    text-align: center; color: transparent; font-size: 11px;
}
QProgressBar::chunk {
    border-radius: 3px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 $accent, stop:1 $accent_grad_end);
}
QLabel#status { font-size: 12px; color: $text_secondary; }
QLabel#status[tone="success"] { color: $success; }
QLabel#status[tone="warning"] { color: $warning; }
QLabel#status[tone="danger"] { color: $danger; }
QLabel#dropHint[tone="danger"] { color: $danger; }
QLabel#dropHint[tone="warning"] { color: $warning; }
QLabel#dropHint[tone="success"] { color: $success; }

/* ───────────── 播放栏 ───────────── */
QLabel#nowPlaying { font-size: 13px; color: $text_secondary; font-weight: 400; }
QLabel#nowPlaying[playing="true"] { color: $text_primary; font-weight: 600; }
QLabel#timeLabel { font-size: 12px; color: $text_secondary; }

/* ───────────── 对话框 ───────────── */
QDialog QPushButton { min-height: 32px; max-height: 32px; padding: 0 16px; }
QDialog QPushButton:pressed { padding-top: 1px; }
QPushButton#dlgPrimary {
    background: $accent; color: $text_inverse; border: 1px solid $accent;
    font-weight: 600; padding: 0 18px;
}
QPushButton#dlgPrimary:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton#dlgPrimary:pressed { background: $accent_pressed; border-color: $accent_pressed; padding-top: 1px; }
QPushButton#dlgPrimary:disabled { background: $sunken; color: $text_disabled; border-color: $divider; }

QLabel#dialogTitle { font-size: 20px; font-weight: 700; color: $text_primary; }
QLabel#chartTitle { font-size: 13px; font-weight: 600; color: $text_primary; }
QLabel#chartStatus { font-size: 12px; color: $text_secondary; }
QLabel#chartStatus[tone="success"] { color: $success; }
QLabel#chartStatus[tone="warning"] { color: $warning; }
QLabel#chartStatus[tone="danger"] { color: $danger; }
QLabel#chartCaption { font-size: 12px; color: $text_secondary; }

QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }

QMessageBox { background: $elevated; }
QMessageBox QLabel { color: $text_primary; font-size: 13px; }

/* ───────────── 滚动条：10px 命中 / 6px 滑块 / 无箭头 ───────────── */
QScrollBar:vertical {
    background: transparent; width: 10px; margin: 0; border: none;
}
QScrollBar::handle:vertical {
    background: $border_hover; border-radius: 3px;
    min-height: 32px; margin: 2px 2px 2px 3px;
}
QScrollBar::handle:vertical:hover { background: $text_tertiary; }
QScrollBar::handle:vertical:pressed { background: $text_secondary; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0; width: 0; border: none; background: none;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }

QScrollBar:horizontal {
    background: transparent; height: 10px; margin: 0; border: none;
}
QScrollBar::handle:horizontal {
    background: $border_hover; border-radius: 3px;
    min-width: 32px; margin: 3px 2px 2px 2px;
}
QScrollBar::handle:horizontal:hover { background: $text_tertiary; }
QScrollBar::handle:horizontal:pressed { background: $text_secondary; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    height: 0; width: 0; border: none; background: none;
}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }

/* ───────────── 分隔条 ───────────── */
QSplitter::handle { background: transparent; }
QSplitter::handle:hover { background: $divider; }
QSplitter::handle:pressed { background: $accent_soft; }

/* ───────────── ActionBar（h 32，仅 S1/S2 显示） ───────────── */
QFrame#actionBar { background: transparent; border: none; }

/* ───────────── Transport Dock（悬浮圆角卡 h 64） ───────────── */
QFrame#transportDock { background: $surface; border: 1px solid $border; border-radius: 16px; }
QLabel#dockTile {
    background: $accent_soft;
    border: 1px solid rgba($accent_rgb, 0.25);
    border-radius: 8px;
}

/* ───────────── 设置对话框（左导航 184 + 右 QStackedWidget 五页） ───────────── */
QFrame#settingsNav { background: $surface; border: none; border-right: 1px solid $divider; }
QPushButton#settingsNavItem {
    color: $text_primary; background: transparent; border: 1px solid transparent;
    border-radius: 8px; padding: 0 10px; min-height: 32px; max-height: 32px;
    font-size: 13px; font-weight: 500; text-align: left;
}
QPushButton#settingsNavItem:hover { background: $hover; }
QPushButton#settingsNavItem:pressed { background: $sunken; padding-top: 1px; }
QPushButton#settingsNavItem:focus { border: 1px solid $accent; }
QPushButton#settingsNavItem:checked {
    background: $accent_soft; color: $accent_text; border: 1px solid $accent; font-weight: 600;
}
QPushButton#settingsNavItem:checked:hover { background: $accent_soft_hover; }
QPushButton#settingsNavItem:checked:focus { border: 2px solid $accent; padding: 0 9px; }
QWidget#settingsContent { background: $bg; }
QFrame#settingsCard { background: $surface; border: 1px solid $border; border-radius: 12px; }
QFrame#settingsRowSep { background: $divider; border: none; min-height: 1px; max-height: 1px; }
QLabel#sectionCaption { font-size: 11px; font-weight: 600; color: $text_secondary; }
"""

_QSS_CACHE: dict = {}


def stylesheet(theme: str) -> str:
    """返回（并缓存）给定主题的完整 QSS。"""
    key = theme if theme in TOKENS else "light"
    if key not in _QSS_CACHE:
        tokens = dict(TOKENS[key])
        tokens.update(_asset_tokens(key))
        _QSS_CACHE[key] = Template(QSS_TEMPLATE).substitute(tokens)
    return _QSS_CACHE[key]


# --------------------------------------------------------------------------- #
# 4. QPalette（浅色也换：占位符 / 链接 / 文本选中色不再停在系统默认蓝）
# --------------------------------------------------------------------------- #

def build_palette(t: dict) -> QPalette:
    p = QPalette()
    pairs = (
        (QPalette.Window, "bg"),
        (QPalette.WindowText, "text_primary"),
        (QPalette.Base, "surface"),
        (QPalette.AlternateBase, "surface"),
        (QPalette.Text, "text_primary"),
        (QPalette.Button, "surface"),
        (QPalette.ButtonText, "text_primary"),
        (QPalette.Highlight, "accent"),
        (QPalette.HighlightedText, "text_inverse"),
        (QPalette.PlaceholderText, "text_tertiary"),
        (QPalette.Link, "accent_text"),
        (QPalette.LinkVisited, "accent_text"),
        (QPalette.BrightText, "danger"),
        (QPalette.ToolTipBase, "elevated"),
        (QPalette.ToolTipText, "text_primary"),
        (QPalette.Mid, "border"),
        (QPalette.Midlight, "divider"),
        (QPalette.Dark, "border_hover"),
        (QPalette.Shadow, "border"),
        (QPalette.Light, "hover"),
    )
    for role, name in pairs:
        p.setColor(role, QColor(t[name]))
    # 禁用态（避免 Fusion 默认把禁用文字画成系统灰）
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor(t["text_disabled"]))
    p.setColor(QPalette.Disabled, QPalette.Base, QColor(t["sunken"]))
    p.setColor(QPalette.Disabled, QPalette.Button, QColor(t["sunken"]))
    p.setColor(QPalette.Disabled, QPalette.Highlight, QColor(t["border_strong"]))
    p.setColor(QPalette.Disabled, QPalette.HighlightedText, QColor(t["text_disabled"]))
    return p


# --------------------------------------------------------------------------- #
# 5. 小工具
# --------------------------------------------------------------------------- #

def repolish(widget) -> None:
    """动态属性（variant / tone / dragOver / checked 等）改变后重算 QSS。"""
    if widget is None:
        return
    style = widget.style()
    if style is None:
        return
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def style_variant(widget, variant: str) -> None:
    """给按钮贴 variant 属性（primary / secondary / ghost / danger）。"""
    if widget is None:
        return
    widget.setProperty("variant", variant)
    repolish(widget)
