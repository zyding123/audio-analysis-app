"""v1.5.0（Phase 5）回归：App Shell 骨架 + 动效系统（motion.py）+ 双栏设置 + 三态。

全程 offscreen + MemoryConfig + tempdir；不读写 QSettings / 用户数据。
动作面断言只查「终态」：reduce-motion（env=1）走同步路径；动画路径只做「等待后到终态」。
"""
import os
import sys
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QAbstractAnimation, QCoreApplication, QEvent, \
    QPointF, Qt                                            # noqa: E402
from PySide6.QtGui import QEnterEvent, QPalette             # noqa: E402
from PySide6.QtTest import QTest                            # noqa: E402
from PySide6.QtWidgets import (                             # noqa: E402
    QApplication, QDialog, QHeaderView, QPushButton, QSizePolicy,
)

import motion                                               # noqa: E402
from analyzer import AnalysisResult                          # noqa: E402

V2_I18N_KEYS = (
    "page_title_results", "brand_subtitle", "library_section", "tip_library_toggle",
    "drop_rail", "drop_shortcut_hint", "chip_count", "chip_clip", "chip_error",
    "now_playing_none",
)


def _set_env(value):
    """设/清 AUDIO_ANALYSIS_REDUCE_MOTION 并清 motion 缓存。"""
    if value is None:
        os.environ.pop("AUDIO_ANALYSIS_REDUCE_MOTION", None)
    else:
        os.environ["AUDIO_ANALYSIS_REDUCE_MOTION"] = value
    motion.reset_reduced_motion_cache()


def _fake(i=0, **kw):
    base = dict(path=f"/tmp/v2test-{i}.wav", filename=f"t{i}.wav", duration=1.0,
                integrated_lufs=-14.0, channels=2, sample_rate=48000)
    base.update(kw)
    return AnalysisResult(**base)


class MotionTokenTests(unittest.TestCase):
    """motion.py：token / reduce-motion 探测 / tween 同步与抢占语义。"""

    @classmethod
    def setUpClass(cls):
        # QApplication 必须在整个类生命周期内保持引用（不能在每个测试里临时创建后丢弃）
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self._prev_env = os.environ.get("AUDIO_ANALYSIS_REDUCE_MOTION")
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        _set_env(self._prev_env)

    def test_tokens(self):
        self.assertEqual(motion.DUR_FAST, 140)
        self.assertEqual(motion.DUR_STD, 220)
        self.assertEqual(motion.DUR_SLOW, 320)
        self.assertLessEqual(motion.DUR_FAST, motion.DUR_STD)
        self.assertLessEqual(motion.DUR_STD, motion.DUR_SLOW)
        self.assertEqual(motion.EASE_OUT, motion.QEasingCurve.OutCubic)
        self.assertEqual(motion.EASE_IN_OUT, motion.QEasingCurve.InOutCubic)

    def test_prefers_reduced_motion_env_override(self):
        for raw, expected in (("1", True), ("true", True), ("YES", True),
                              ("on", True), ("0", False), ("false", False),
                              ("no", False), ("off", False)):
            _set_env(raw)
            self.assertIs(motion.prefers_reduced_motion(), expected, raw)
            self.assertEqual(motion.duration(220), 0 if expected else 220, raw)

    def test_reduced_motion_default_is_bool(self):
        _set_env(None)
        self.assertIsInstance(motion.prefers_reduced_motion(), bool)

    def test_tween_reduce_motion_is_synchronous_terminal(self):
        _set_env("1")
        from PySide6.QtCore import QObject
        owner = QObject()
        calls = []
        res = motion.tween(owner, "k", start=0.0, end=10.0, ms=220,
                           apply=calls.append,
                           on_done=lambda: calls.append("done"))
        self.assertIsNone(res)
        self.assertEqual(calls, [10.0, "done"])
        self.assertEqual(getattr(owner, "_motion_anims", {}), {})

    def test_tween_start_equals_end_is_synchronous(self):
        _set_env("0")
        from PySide6.QtCore import QObject
        owner = QObject()
        calls = []
        res = motion.tween(owner, "k", start=3.0, end=3.0, ms=220,
                           apply=calls.append, on_done=lambda: calls.append("done"))
        self.assertIsNone(res)
        self.assertEqual(calls, [3.0, "done"])

    def test_tween_preempt_and_cancel_semantics(self):
        _set_env("0")
        from PySide6.QtCore import QObject
        app = self.app
        owner = QObject()
        self.addCleanup(lambda: (motion.cancel_all(owner), owner.deleteLater()))
        seen = []
        a1 = motion.tween(owner, "k", start=0.0, end=1.0, ms=5000,
                          apply=seen.append, on_done=lambda: seen.append("done1"))
        self.assertIsNotNone(a1)
        self.assertIs(owner._motion_anims["k"], a1)
        a2 = motion.tween(owner, "k", start=0.5, end=1.0, ms=5000,
                          apply=seen.append, on_done=lambda: seen.append("done2"))
        self.assertIsNotNone(a2)
        self.assertIs(owner._motion_anims["k"], a2)
        self.assertNotIn("done1", seen)                 # 抢占不回调旧 on_done
        self.assertEqual(a1.state(), QAbstractAnimation.State.Stopped)
        motion.cancel(owner, "k")
        self.assertEqual(owner._motion_anims, {})
        self.assertNotIn("done2", seen)                 # cancel 也不回调 on_done
        motion.cancel_all(owner)
        self.assertEqual(owner._motion_anims, {})
        app.processEvents()

    def test_tween_reaches_end_and_cleans_up(self):
        _set_env("0")
        from PySide6.QtCore import QObject
        app = self.app
        owner = QObject()
        self.addCleanup(lambda: (motion.cancel_all(owner), owner.deleteLater()))
        vals = []
        done = []
        motion.tween(owner, "k", start=0.0, end=100.0, ms=40,
                     apply=vals.append, on_done=lambda: done.append(1))
        deadline = time.monotonic() + 2.0
        while not done and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.005)
        self.assertEqual(done, [1])
        self.assertEqual(vals[-1], 100.0)
        self.assertEqual(owner._motion_anims, {})


class UiV2Tests(unittest.TestCase):
    """MainWindow v2：App Shell 结构 / 三态 / 侧栏动画 / 主题淡入 / 双栏设置 / 进度。"""

    @classmethod
    def setUpClass(cls):
        import main as m
        from PySide6.QtWidgets import QApplication as _QApp
        cls.m = m
        cls.app = _QApp.instance() or _QApp([])
        cls.app.setQuitOnLastWindowClosed(False)
        m._log = lambda *a, **k: None
        cls._saved_state = dict(m._theme_state)
        cls._saved_current = m._CURRENT

    @classmethod
    def tearDownClass(cls):
        cls.m._theme_state.clear()
        cls.m._theme_state.update(cls._saved_state)
        cls.m._CURRENT = cls._saved_current
        cls.m.set_language("zh")
        _set_env(None)

    def setUp(self):
        from smoke_test import MemoryConfig
        self._prev_env = os.environ.get("AUDIO_ANALYSIS_REDUCE_MOTION")
        self.addCleanup(self._restore_env)
        _set_env("1")                           # 默认：终态同步（零异步）
        self.tmp = tempfile.TemporaryDirectory(prefix="ui-v2-test-")
        self.addCleanup(self.tmp.cleanup)
        self.win = self.m.MainWindow(MemoryConfig(self.m), data_dir=self.tmp.name)
        self.win._theme_timer.stop()
        self.addCleanup(self.win.shutdown)
        self.addCleanup(self.m.set_language, "zh")

    def _restore_env(self):
        _set_env(self._prev_env)

    def _show(self, w=1380, h=760):
        self.win.resize(w, h)
        self.win.show()
        self.app.processEvents()
        self.app.processEvents()
        return self.win

    def _wait(self, ms=400):
        QTest.qWait(ms)
        self.app.processEvents()

    # ------------------------------------------------------------ 结构（App Shell）
    def test_app_shell_structure(self):
        win = self.win
        m = self.m
        # 没有 topBar；root 直接放 splitter（全高侧栏 + 主列）
        self.assertFalse(hasattr(win, "top_bar_frame"))
        self.assertEqual(win.centralWidget().layout().count(), 1)
        self.assertIs(win.centralWidget().layout().itemAt(0).widget(), win.splitter)
        # 主卡：drop_host → table（顺序固定，index 0/1）
        cl = win.table_card.layout()
        self.assertEqual(cl.indexOf(win.drop_host), 0)
        self.assertEqual(cl.indexOf(win.table), 1)
        self.assertIs(win.drop_zone.parentWidget(), win.drop_host)
        self.assertEqual(win.table_card.objectName(), "tableCard")
        # PageHeader（h56）+ 开关 28×28 / 标题 20@title / chips / 主按钮 / 设置
        self.assertEqual(win.header_frame.objectName(), "pageHeader")
        self.assertEqual(win.header_frame.height(), 56)
        self.assertEqual(win.btn_library.objectName(), "btnLibrary")
        self.assertEqual((win.btn_library.width(), win.btn_library.height()), (28, 28))
        self.assertTrue(win.btn_library.isCheckable())
        self.assertTrue(win.btn_library.isChecked())
        self.assertEqual(win.btn_library.text(), "")
        self.assertEqual(win.title_label.objectName(), "title")
        self.assertEqual(win.title_label.text(), m.tr("page_title_results"))
        self.assertFalse(win.btn_library.icon().isNull())
        self.assertTrue(win.header_brand.isHidden())   # 展开态不显示折叠品牌
        # 主列边距 16（列宽预算护栏）
        margins = win.analysis_panel.layout().contentsMargins()
        self.assertEqual((margins.left(), margins.right()), (16, 16))
        # ActionBar：S0 隐藏；6 按钮 + 2 分隔线
        self.assertTrue(win.action_bar.isHidden())
        self.assertEqual(win.action_bar.objectName(), "actionBar")
        self.assertEqual(len(win._action_seps), 2)
        # status rail（卡外）+ progress（S0 隐藏）
        self.assertIs(win.status_rail.parentWidget(), win.analysis_panel)
        self.assertTrue(win.progress.isHidden())
        # Dock：h64 / 36 圆钮 / 28 瓦片 / nowPlaying
        self.assertEqual(win.transport_dock.objectName(), "transportDock")
        self.assertEqual(win.transport_dock.height(), 64)
        self.assertEqual((win.btn_play.width(), win.btn_play.height()), (36, 36))
        self.assertEqual((win.btn_pause.width(), win.btn_pause.height()), (36, 36))
        self.assertEqual((win.dock_tile.width(), win.dock_tile.height()), (28, 28))
        self.assertEqual(win.now_playing_label.text(), m.tr("now_playing_none"))
        self.assertTrue(win.seek_slider.isEnabled() is False)

    def test_btn_open_is_the_only_primary_button(self):
        prim = [b for b in self.win.findChildren(QPushButton)
                if b.property("variant") == "primary"]
        self.assertEqual(prim, [self.win.btn_open])
        self.assertEqual(self.win.btn_open.objectName(), "btnOpen")
        self.assertEqual(self.win.btn_settings.objectName(), "btnSettings")

    def test_sidebar_panel_brand_section_footer(self):
        lp = self.win.library_panel
        m = self.m
        self.assertEqual(lp.brand_title.text(), m.tr("app_title"))
        self.assertEqual(lp.brand_sub.text(), m.tr("brand_subtitle"))
        self.assertEqual(lp.section_label.text(), m.tr("library_section"))
        self.assertEqual(lp.count_label.text(), "0")
        self.assertEqual((lp.brand_mark.width(), lp.brand_mark.height()), (26, 26))
        self.assertFalse(lp.brand_mark.pixmap().isNull())
        # 计数跟随条目数
        lp.set_items([m.LibraryItem(path="/tmp/a.wav", filename="a.wav"),
                      m.LibraryItem(path="/tmp/b.wav", filename="b.wav")])
        self.assertEqual(lp.count_label.text(), "2")
        # 列表项高 32
        self.assertEqual(lp.list_widget.item(0).sizeHint().height(), 32)

    # ------------------------------------------------------------ 三态
    def test_s0_hero_and_s2_rail_transitions(self):
        win = self._show()
        m = self.m
        from main import DropZone
        self.assertIs(win._dz_host_compact, False)        # 首次直落静止态
        self.assertFalse(win.table.isVisible())
        self.assertFalse(bool(win.drop_zone.property("compact")))
        self.assertEqual(win.drop_host.minimumHeight(), DropZone.MIN_H_FULL)
        self.assertEqual(win.table_card.layout().stretch(0), 1)
        self.assertEqual(win.table_card.layout().stretch(1), 0)
        self.assertFalse(win.drop_zone.icon.isHidden())
        self.assertFalse(win.drop_zone.shortcut.isHidden())

        win._results = [_fake(1)]
        win._render_all()
        self.assertIs(win._dz_host_compact, True)
        self.assertTrue(win.table.isVisible())
        self.assertTrue(bool(win.drop_zone.property("compact")))
        self.assertEqual(win.drop_host.height(), DropZone.MIN_H_COMPACT)
        self.assertIs(win.drop_zone.icon.isHidden(), True)
        self.assertIs(win.drop_zone.shortcut.isHidden(), True)
        self.assertEqual(win.drop_zone.text.text(), m.tr("drop_rail"))
        self.assertTrue(win.action_bar.isVisible())
        self.assertEqual(win.action_bar.height(), 32)
        self.assertEqual(win.table_card.layout().stretch(0), 0)
        self.assertEqual(win.table_card.layout().stretch(1), 1)
        self.assertTrue(win.progress.isVisible())

        # 清空 → 回 S0（Hero 吃满、ActionBar 隐藏、progress 隐藏）
        win._results = []
        win._render_all()
        self.assertIs(win._dz_host_compact, False)
        self.assertFalse(win.table.isVisible())
        self.assertEqual(win.drop_host.minimumHeight(), DropZone.MIN_H_FULL)
        self.assertEqual(win.drop_host.maximumHeight(), 16777215)
        self.assertEqual(win.drop_zone.text.text(), m.tr("drop_title"))
        self.assertFalse(win.drop_zone.icon.isHidden())
        self.assertTrue(win.action_bar.isHidden())
        self.assertEqual(win.action_bar.height(), 32)
        self.assertTrue(win.progress.isHidden())

    def test_action_bar_and_drop_host_animate_to_terminal(self):
        _set_env("0")                       # 开启动画：等待后必须落到同一终态
        win = self._show()
        win._results = [_fake(1)]
        win._render_all()
        self._wait(420)
        from main import DropZone
        self.assertEqual(win.drop_host.height(), DropZone.MIN_H_COMPACT)
        self.assertEqual(win.action_bar.height(), 32)
        self.assertTrue(win.action_bar.isVisible())
        self.assertTrue(win.table.isVisible())
        win._results = []
        win._render_all()
        self._wait(420)
        self.assertFalse(win.table.isVisible())
        self.assertTrue(win.action_bar.isHidden())
        self.assertEqual(win.action_bar.height(), 32)
        self.assertEqual(win.drop_host.minimumHeight(), DropZone.MIN_H_FULL)
        self.assertEqual(win.drop_host.maximumHeight(), 16777215)
        self.assertEqual(getattr(win, "_motion_anims", {}), {})

    # ------------------------------------------------------------ chips / i18n
    def test_header_chips_count_and_clip_and_language(self):
        win = self._show()
        m = self.m
        win._results = [
            _fake(0),
            _fake(1, clipped=True, true_peak_dbtp=0.3, clip_percent=0.1),
            _fake(2, clipped=False, true_peak_dbtp=0.5),          # true_peak_ok False → 计入
            _fake(3, error="decode failed"),
        ]
        win._render_all()
        self.assertTrue(win.chip_count.isVisible())
        self.assertEqual(win.chip_count.text(), m.tr("chip_count", n="4"))
        self.assertTrue(win.chip_clip.isVisible())
        self.assertEqual(win.chip_clip.text(), m.tr("chip_clip", n="2"))
        self.assertEqual(win.chip_clip.property("tone"), "warning")
        self.assertTrue(win.chip_error.isVisible())
        self.assertEqual(win.chip_error.text(), m.tr("chip_error", n="1"))
        self.assertEqual(win.chip_error.property("tone"), "danger")

        m.set_language("en")
        win.retranslate()
        self.assertEqual(win.chip_count.text(), "4 track(s)")
        self.assertEqual(win.chip_clip.text(), "⚠ 2 clipped")
        self.assertEqual(win.chip_error.text(), "1 issue(s)")
        m.set_language("zh")
        win.retranslate()

        # 无削波/无异部 → 对应 chip 隐藏
        win._results = [_fake(9)]
        win._render_all()
        self.assertEqual(win.chip_count.text(), m.tr("chip_count", n="1"))
        self.assertFalse(win.chip_clip.isVisible())
        self.assertFalse(win.chip_error.isVisible())

    def test_new_i18n_keys_present(self):
        m = self.m
        for key in V2_I18N_KEYS:
            self.assertIn(key, m._T, f"缺少 v2 i18n key: {key}")
        self.assertEqual(m.tr("chip_count", n="6"), "6 首")
        self.assertEqual(m.tr("drop_shortcut_hint", sc="⌘O"), "或按 ⌘O 打开文件")

    def test_retranslate_updates_shell_texts(self):
        win = self.win
        m = self.m
        win._results = [_fake(0)]
        win._render_all()
        m.set_language("en")
        win.retranslate()
        self.assertEqual(win.title_label.text(), "Analysis Results")
        self.assertEqual(win.btn_settings.text(), "⚙ Settings")
        self.assertIn("Settings", win.btn_settings.text())
        self.assertEqual(win.btn_library.toolTip(), "Show / hide library")
        self.assertEqual(win.drop_zone.text.text(), "Drop files or folders to append")
        self.assertEqual(win.library_panel.section_label.text(), "Library")
        self.assertEqual(win.library_panel.brand_sub.text(), "Loudness · Peak · Spectrum")
        m.set_language("zh")
        win.retranslate()
        self.assertEqual(win.title_label.text(), "分析结果")
        self.assertEqual(win.drop_zone.text.text(), "拖入文件或文件夹以追加")
        # 无残留 v1.4 文案（topBar 时代的「☰ 曲库」/「🎵 曲库」不再出现在界面）
        self.assertNotIn("曲库", win.btn_library.text())
        self.assertNotIn("🎵", win.library_panel.brand_title.text())

    def test_drop_shortcut_uses_native_shortcut_text(self):
        from main import _open_shortcut_text
        text = _open_shortcut_text()
        if sys.platform == "darwin":
            self.assertEqual(text, "⌘O")
        else:
            self.assertIn("Ctrl", text)
        self.assertIn(text, self.win.drop_zone.shortcut.text())

    # ------------------------------------------------------------ 侧栏动画 M-01
    def test_toggle_library_collapse_and_expand_terminal_states(self):
        win = self._show()
        lp = win.library_panel
        win.library_panel.search_box.setFocus()
        self.app.processEvents()
        win.btn_library.setChecked(False)
        win.toggle_library()
        self.app.processEvents()
        self.assertFalse(lp.isVisible())
        self.assertEqual(win.splitter.sizes()[0], 0)
        self.assertEqual(lp.minimumWidth(), 230)
        self.assertEqual(lp.maximumWidth(), 380)
        self.assertEqual(lp.sizePolicy().horizontalPolicy(), QSizePolicy.Preferred)
        self.assertIsNone(lp.graphicsEffect())
        self.assertTrue(win.header_brand.isVisible())       # 折叠态显示 22 品牌瓦片
        self.assertIs(QApplication.focusWidget(), win.btn_library)   # 焦点归还开关
        self.assertEqual(getattr(win, "_motion_anims", {}), {})

        win.btn_library.setChecked(True)
        win.toggle_library()
        self.app.processEvents()
        self.assertTrue(lp.isVisible())
        self.assertEqual(lp.width(), 244)                   # 默认 last_w
        self.assertEqual(lp.minimumWidth(), 230)
        self.assertEqual(lp.maximumWidth(), 380)
        self.assertEqual(lp.sizePolicy().horizontalPolicy(), QSizePolicy.Preferred)
        self.assertIsNone(lp.graphicsEffect())
        self.assertFalse(win.header_brand.isVisible())
        self.assertEqual(getattr(win, "_motion_anims", {}), {})

    def test_toggle_library_remembers_last_visible_width(self):
        win = self._show()
        win.splitter.setSizes([300, 1072])
        win._on_splitter_moved(300, 1)
        self.app.processEvents()
        win.btn_library.setChecked(False)
        win.toggle_library()
        self.app.processEvents()
        self.assertEqual(win._lib_last_w, 300)
        win.btn_library.setChecked(True)
        win.toggle_library()
        self.app.processEvents()
        self.assertEqual(win.library_panel.width(), 300)

    def test_rapid_toggle_lands_on_final_intent(self):
        _set_env("0")
        win = self._show()
        for _ in range(5):                    # 奇数 → 最终收起
            win.btn_library.setChecked(not win.btn_library.isChecked())
            win.toggle_library()
            self._wait(30)
        self.assertFalse(win.btn_library.isChecked())
        self._wait(400)
        self.assertFalse(win.library_panel.isVisible())
        self.assertEqual(win.splitter.sizes()[0], 0)
        self.assertEqual(win.library_panel.minimumWidth(), 230)
        self.assertIsNone(win.library_panel.graphicsEffect())
        self.assertEqual(getattr(win, "_motion_anims", {}), {})
        # 再展开一次仍到终态
        win.btn_library.setChecked(True)
        win.toggle_library()
        self._wait(400)
        self.assertTrue(win.library_panel.isVisible())
        self.assertEqual(win.library_panel.width(), 244)
        self.assertEqual(win.library_panel.minimumWidth(), 230)

    def test_shutdown_aborts_inflight_motion(self):
        _set_env("0")
        win = self._show()
        win.btn_library.setChecked(False)
        win.toggle_library()                  # 动画在飞
        self.assertIn("sidebar", win._motion_anims)
        win.shutdown()                        # 立即关闭 → 落终态并清理
        self.assertFalse(win.library_panel.isVisible())
        self.assertEqual(win.library_panel.minimumWidth(), 230)
        self.assertEqual(getattr(win, "_motion_anims", {}), {})

    # ------------------------------------------------------------ 主题淡入 M-03
    def test_apply_theme_with_fade_overlay_cleanup(self):
        _set_env("0")
        win = self._show()
        m = self.m
        m._theme_state["last"] = None
        m.apply_theme(self.app, m.THEME_LIGHT)
        win.refresh_theme()
        win._drop_theme_overlay()
        # 真切换 → 有 overlay，结束后清理干净
        changed = win.apply_theme_with_fade(m.THEME_DARK)
        self.assertTrue(changed)
        win.refresh_theme()
        win.end_theme_fade()
        self.assertIsNotNone(win._theme_overlay)
        self._wait(400)
        self.assertIsNone(win._theme_overlay)
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertEqual(win.centralWidget().findChildren(m._ThemeFadeOverlay), [])
        self.assertEqual(win.table.item(0, 5) if win.table.rowCount() else None, None)
        self.assertEqual(m._CURRENT["bg"], m.ui_theme.TOKENS["dark"]["bg"])
        # 同主题再调 → 不淡入
        self.assertFalse(win.apply_theme_with_fade(m.THEME_DARK))
        self.assertIsNone(win._theme_overlay)

    def test_theme_overlay_dropped_on_resize(self):
        _set_env("0")
        win = self._show()
        m = self.m
        m._theme_state["last"] = None
        m.apply_theme(self.app, m.THEME_LIGHT)
        win.refresh_theme()
        win.begin_theme_fade()
        m.apply_theme(self.app, m.THEME_DARK)
        win.refresh_theme()
        win.end_theme_fade()
        self.assertIsNotNone(win._theme_overlay)
        win.resize(1300, 740)                 # 缩放 → 立刻丢弃旧快照
        self.app.processEvents()
        self.assertIsNone(win._theme_overlay)

    def test_reduced_motion_theme_fade_is_noop(self):
        _set_env("1")
        win = self._show()
        m = self.m
        m._theme_state["last"] = None
        m.apply_theme(self.app, m.THEME_LIGHT)
        win.refresh_theme()
        changed = win.apply_theme_with_fade(m.THEME_DARK)
        self.assertTrue(changed)
        win.refresh_theme()
        win.end_theme_fade()
        self.assertIsNone(win._theme_overlay)
        self.assertIsNone(win._theme_fade_pm)
        self.assertEqual(m._CURRENT["bg"], m.ui_theme.TOKENS["dark"]["bg"])

    # ------------------------------------------------------------ 进度 M-05
    def test_progress_reduce_motion_sync_and_reset(self):
        _set_env("1")
        win = self.win
        win._set_progress(42)
        self.assertEqual(win.progress.value(), 42)
        self.assertEqual(win._shown_progress, 42.0)
        win._set_progress(0)                  # 复位瞬时
        self.assertEqual(win.progress.value(), 0)
        self.assertEqual(win._shown_progress, 0.0)

    def test_progress_animation_trends_and_reset_is_instant(self):
        _set_env("0")
        win = self.win
        win._set_progress(0)
        win._set_progress(80)
        self.assertLess(win.progress.value(), 80)     # 起点仍在旧值附近（不是跳变）
        self._wait(360)
        self.assertEqual(win.progress.value(), 80)
        win._set_progress(0)                          # 清空/新批次：立即归 0
        self.assertEqual(win.progress.value(), 0)

    # ------------------------------------------------------------ SeekBar 光晕
    def test_seek_hover_tween_reduces_synchronously(self):
        _set_env("1")
        sb = self.m.SeekBar()
        self.addCleanup(sb.deleteLater)
        self.assertEqual(sb._hover_t, 0.0)
        ev = QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5))
        sb.enterEvent(ev)
        self.assertEqual(sb._hover_t, 1.0)
        sb.leaveEvent(QEvent(QEvent.Leave))
        self.assertEqual(sb._hover_t, 0.0)
        sb._set_hover_t(2.0)
        self.assertEqual(sb._hover_t, 1.0)            # clamp
        self.assertEqual(self.m.SeekBar.HIT_R, 7.0)   # 常量与语义未动

    # ------------------------------------------------------------ 双栏设置
    def test_settings_two_pane_structure(self):
        m = self.m
        from smoke_test import MemoryConfig
        cfg = MemoryConfig(m)
        dlg = m.SettingsDialog(cfg, self.win)
        self.addCleanup(dlg.deleteLater)
        self.assertEqual((dlg.width(), dlg.height()), (720, 520))
        self.assertEqual(dlg.minimumSize().width(), 640)
        self.assertEqual(dlg.minimumSize().height(), 460)
        self.assertEqual(dlg.nav_frame.width(), 184)
        self.assertEqual(dlg.nav_frame.objectName(), "settingsNav")
        self.assertEqual(len(dlg.nav_buttons), 5)
        self.assertEqual(dlg.nav_group.buttons(), dlg.nav_buttons)
        self.assertTrue(dlg.nav_group.exclusive())
        self.assertEqual(dlg.stack.count(), 5)
        self.assertEqual([b.text() for b in dlg.nav_buttons],
                         [m.tr(k) for k in dlg.NAV_KEYS])
        # 默认第一页 + 第 0 项选中
        self.assertEqual(dlg.stack.currentIndex(), 0)
        self.assertTrue(dlg.nav_buttons[0].isChecked())
        self.assertFalse(dlg.nav_buttons[4].isChecked())
        # 所有测试/逻辑依赖字段都在（含更新页）
        for attr in ("update_status", "update_progress", "update_progress_label",
                     "btn_download_install", "btn_view_release", "btn_cancel_download",
                     "btn_check_update", "auto_check_update", "btn_about", "btn_cancel",
                     "btn_save", "theme_combo", "lang_combo", "target_lufs", "tp_warn",
                     "append_check", "clear_start_check", "auto_add_library_check",
                     "label_theme", "label_language", "label_target_lufs", "label_tp_warn",
                     "theme_hint", "lufs_hint", "label_current_version", "version_label"):
            self.assertTrue(hasattr(dlg, attr), attr)
        self.assertTrue(dlg.update_progress.isHidden())
        self.assertTrue(dlg.update_progress_label.isHidden())
        self.assertTrue(dlg.btn_download_install.isHidden())
        self.assertTrue(dlg.btn_view_release.isHidden())
        self.assertTrue(dlg.btn_cancel_download.isHidden())
        self.assertFalse(dlg.btn_check_update.isHidden())
        self.assertFalse(dlg.btn_about.isHidden())
        self.assertTrue(dlg.auto_check_update.isChecked())
        self.assertTrue(dlg.btn_save.isDefault())
        self.assertFalse(dlg.btn_about.isDefault())
        self.assertFalse(dlg.btn_cancel.isDefault())
        # 点导航切页
        dlg.nav_buttons[4].click()
        self.app.processEvents()
        self.assertEqual(dlg.stack.currentIndex(), 4)
        self.assertTrue(dlg.nav_buttons[4].isChecked())
        self.assertFalse(dlg.nav_buttons[0].isChecked())
        dlg.nav_buttons[2].click()
        self.app.processEvents()
        self.assertEqual(dlg.stack.currentIndex(), 2)
        dlg.reject()

    def test_settings_retranslate_switches_nav_and_labels(self):
        m = self.m
        from smoke_test import MemoryConfig
        dlg = m.SettingsDialog(MemoryConfig(m), self.win)
        self.addCleanup(dlg.deleteLater)
        zh = [b.text() for b in dlg.nav_buttons]
        m.set_language("en")
        dlg.retranslate()
        en = [b.text() for b in dlg.nav_buttons]
        self.assertNotEqual(zh, en)
        self.assertEqual(en, [m.tr(k) for k in dlg.NAV_KEYS])
        self.assertIn("Appearance", en)
        self.assertEqual(dlg.btn_save.text(), "Save")
        self.assertEqual(dlg.btn_cancel.text(), "Cancel")
        m.set_language("zh")
        dlg.retranslate()
        self.assertEqual([b.text() for b in dlg.nav_buttons], zh)
        dlg.reject()

    def test_settings_save_writes_all_five_pages(self):
        m = self.m
        from smoke_test import MemoryConfig
        cfg = MemoryConfig(m)
        dlg = m.SettingsDialog(cfg, self.win)
        self.addCleanup(dlg.deleteLater)
        dlg.theme_combo.setCurrentIndex(1)          # THEME_DARK
        dlg.lang_combo.setCurrentIndex(1)           # en
        dlg.target_lufs.setValue(-16.0)
        dlg.tp_warn.setValue(-2.0)
        dlg.append_check.setChecked(False)
        dlg.clear_start_check.setChecked(True)
        dlg.auto_add_library_check.setChecked(True)
        dlg.auto_check_update.setChecked(False)
        dlg._save()
        K = m.AppConfig
        self.assertEqual(dlg.result(), QDialog.Accepted)
        self.assertEqual(cfg.get(K.KEY_THEME), m.THEME_DARK)
        self.assertEqual(cfg.get(K.KEY_LANGUAGE), "en")
        self.assertAlmostEqual(cfg.get(K.KEY_TARGET_LUFS), -16.0)
        self.assertAlmostEqual(cfg.get(K.KEY_TRUE_PEAK_WARN), -2.0)
        self.assertIs(cfg.get(K.KEY_APPEND_ON_DROP), False)
        self.assertIs(cfg.get(K.KEY_CLEAR_ON_START), True)
        self.assertIs(cfg.get(K.KEY_AUTO_ADD_LIBRARY), True)
        self.assertIs(cfg.get(K.KEY_AUTO_CHECK_UPDATE), False)

    def test_settings_update_flow_fields_still_work(self):
        """更新流程仍可走：检出 → 进度 → 暂存（字段/方法都在）。"""
        m = self.m
        import updater
        from smoke_test import MemoryConfig
        dlg = m.SettingsDialog(MemoryConfig(m), self.win)
        self.addCleanup(dlg.deleteLater)
        info = updater.UpdateInfo(version="99.0.0", page_url="https://x",
                                  asset_name="a.dmg", asset_url="https://a",
                                  sha256_url="https://a.sha256")
        dlg._on_checked(info, "", "")
        self.assertIn("99.0.0", dlg.update_status.text())
        self.assertFalse(dlg.btn_download_install.isHidden())
        dlg._on_dl_progress(50, 100)
        self.assertEqual(dlg.update_progress.value(), 50)
        self.assertIn("50%", dlg.update_progress_label.text())
        dlg._confirm_install = lambda: None
        dlg._on_prepared("/tmp/fake.app", "", "")
        self.assertEqual(dlg._staged_path, "/tmp/fake.app")
        self.assertEqual(dlg.btn_download_install.text(), m.tr("btn_install_now"))
        # begin_update_download → 自动切到更新页（第 5 页）
        dlg2 = m.SettingsDialog(MemoryConfig(m), self.win)
        self.addCleanup(dlg2.deleteLater)
        dlg2._update_info = info
        dlg2._show_page(dlg2.stack.count() - 1, animate=False)
        self.assertEqual(dlg2.stack.currentIndex(), 4)
        self.assertEqual(dlg2.stack.currentWidget(), dlg2.stack.widget(4))

    # ------------------------------------------------------------ 窄窗降级 D1–D3
    def test_degrade_on_narrow_main_column(self):
        win = self._show(960, 580)
        win.splitter.setSizes([380, 572])
        self.app.processEvents()
        win._on_splitter_moved(380, 1)
        self.app.processEvents()
        self.assertEqual(win._degrade_state, (True, True, False))
        win._results = [_fake(0, clipped=True)]
        win._render_all()
        self.assertFalse(win.chip_count.isVisible())        # D1 隐藏计数 chip
        self.assertFalse(win.chip_clip.isVisible())         # D2 隐藏削波 chip
        self.assertTrue(win.dock_tile.isHidden())           # D2 隐藏 Dock 瓦片
        self.assertEqual(win.now_playing_label.maximumWidth(), 150)
        for sep in win._action_seps:
            self.assertFalse(sep.isHidden())                # 仍在 D3 之上
        # 回到默认宽 → 降级解除、chips 恢复
        self._show(1380, 760)
        win.splitter.setSizes([244, 1128])
        self.app.processEvents()
        win._update_degrade()
        self.assertEqual(win._degrade_state, (False, False, False))
        self.assertTrue(win.chip_count.isVisible())
        self.assertTrue(win.chip_clip.isVisible())
        self.assertFalse(win.dock_tile.isHidden())
        self.assertEqual(win.now_playing_label.maximumWidth(), 220)


if __name__ == "__main__":
    unittest.main()
