#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""motion.py —— 动效常量 + 补间助手（v1.5.0 · Phase 5）。

原则：无业务逻辑、无 QSS；可中断（同 key 抢占，永远从当前值继续）；
reduce-motion 下同步落到终态；只用 Qt6 / PySide6 原生机制（跨平台）。

Token（全应用只此三档 + 两条曲线；调用点不写魔法数）：
  · DUR_FAST  = 140ms  内容淡入淡出 / 设置切页 / 对话框入场 / SeekBar hover 光晕
  · DUR_STD   = 220ms  曲库侧栏开合 / Hero↔rail 让位 + ActionBar 联动 /
                       主窗口进度趋近 / 主题交叉淡入
  · DUR_SLOW  = 320ms  上限保留（本轮不分配；任何新动画超过 320ms 直接否决）
  · EASE_OUT    = OutCubic   所有展开/收起/淡入/数值趋近
  · EASE_IN_OUT = InOutCubic 仅主题交叉淡入（对称淡出）

禁用：Bounce / Elastic / Back、循环动画、QScroller、逐按钮 QPropertyAnimation。
"""
from __future__ import annotations

import functools
import os
import sys

from PySide6.QtCore import QEasingCurve, QVariantAnimation

# ---- token（定稿，别在调用点写魔法数） ----
DUR_FAST = 140
DUR_STD = 220
DUR_SLOW = 320
EASE_OUT = QEasingCurve.OutCubic
EASE_IN_OUT = QEasingCurve.InOutCubic

_ENV_VAR = "AUDIO_ANALYSIS_REDUCE_MOTION"
_TRUTHY = ("1", "true", "yes", "on")
_FALSY = ("0", "false", "no", "off")


def _system_reduced_motion() -> bool:
    """读系统「减弱动态效果」（仅 macOS 有免依赖的 plist；其它平台 False）。

    读 `~/Library/Preferences/com.apple.universalaccess.plist` 的 `reduceMotion`
    （plistlib，不启子进程、不 import PyObjC）；文件/键不存在或读失败 → False。
    """
    if sys.platform != "darwin":
        return False
    try:
        import plistlib
        path = os.path.expanduser(
            "~/Library/Preferences/com.apple.universalaccess.plist")
        with open(path, "rb") as f:
            data = plistlib.load(f)
        return bool(data.get("reduceMotion", False))
    except Exception:  # noqa: BLE001 —— 权限/文件缺失/格式异常都按 False
        return False


@functools.lru_cache(maxsize=1)
def prefers_reduced_motion() -> bool:
    """True = 全部动效降级为瞬时终态。

    优先级：环境变量 `AUDIO_ANALYSIS_REDUCE_MOTION` > macOS 系统设置 > False。
    环境变量取 1/true/yes/on 或 0/false/no/off（测试 / 录屏 / CI 固定用；不设 = 跟随系统）。
    结果进程级缓存；系统设置改动下次启动生效（测试改 env 后调
    `reset_reduced_motion_cache()`）。
    """
    raw = os.environ.get(_ENV_VAR)
    if raw is not None:
        val = raw.strip().lower()
        if val in _TRUTHY:
            return True
        if val in _FALSY:
            return False
    return _system_reduced_motion()


def reset_reduced_motion_cache() -> None:
    """清缓存（测试 / 需要重新探测时用）。"""
    prefers_reduced_motion.cache_clear()


# 兼容别名
reset_cache = reset_reduced_motion_cache


def duration(ms: int) -> int:
    """reduce-motion 下时长按 0 处理；否则原值。"""
    if prefers_reduced_motion():
        return 0
    try:
        return max(0, int(ms))
    except (TypeError, ValueError):
        return 0


# --------------------------------------------------------------------------- #
# 动画存储（强引用防 GC；挂在 owner 上，owner 销毁时 Qt 一并回收）
# --------------------------------------------------------------------------- #

def _store(owner) -> dict:
    d = getattr(owner, "_motion_anims", None)
    if d is None:
        d = {}
        setattr(owner, "_motion_anims", d)
    return d


def cancel(owner, key: str) -> None:
    """停止并释放同 key 的动画（不触发 on_done —— 终态还原由调用方决定）。"""
    d = getattr(owner, "_motion_anims", None)
    if not d:
        return
    anim = d.pop(key, None)
    if anim is not None:
        try:
            anim.stop()
            anim.deleteLater()
        except RuntimeError:
            pass  # C++ 对象已销毁


def cancel_all(owner) -> None:
    """停止该 owner 上所有在跑动画（窗口隐藏 / 退出前调用）。"""
    d = getattr(owner, "_motion_anims", None)
    if not d:
        return
    for key in list(d):
        cancel(owner, key)


def tween(owner, key: str, *, start: float, end: float, apply, ms: int,
          easing=None, on_done=None):
    """数值补间（float 插值；逐帧 apply(value)）。

    · 同 key 抢占：旧动画 stop + deleteLater（不回调旧 on_done）；
    · reduce-motion / 零时长 / start==end：同步 `apply(end)` + `on_done()`，返回 None；
    · 正常：创建 QVariantAnimation（parent=owner，存强引用），结束 apply(end) 兜底
      + on_done() + deleteLater；返回动画对象。
    """
    cancel(owner, key)
    s = float(start)
    e = float(end)
    dur = duration(ms)
    if dur <= 0 or s == e or abs(s - e) < 1e-9:
        apply(e)
        if on_done is not None:
            on_done()
        return None

    anim = QVariantAnimation(owner)
    anim.setStartValue(s)
    anim.setEndValue(e)
    anim.setDuration(dur)
    anim.setEasingCurve(easing if easing is not None else EASE_OUT)
    anim.valueChanged.connect(lambda v: apply(float(v)))

    def _fin():
        d = getattr(owner, "_motion_anims", None)
        if d is not None and d.get(key) is anim:
            d.pop(key, None)
        try:
            apply(e)            # 末值兜底（round 误差）
            if on_done is not None:
                on_done()
        finally:
            anim.deleteLater()

    anim.finished.connect(_fin)
    _store(owner)[key] = anim
    anim.start()
    return anim
