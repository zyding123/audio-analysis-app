"""Phase 3 UI / 主题回归测试（离屏 + MemoryConfig + tempdir，不读写 QSettings / 用户数据）。

固化本轮落地的 UI 行为：token/QSS 模板、表格与分隔器属性、状态 tone 属性、
主题切换刷新钩子、dragOver 属性、SeekBar 常量与鼠标语义、双语表与 i18n 一致性。
"""
import os
import re
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QPoint, Qt                              # noqa: E402
from PySide6.QtGui import QPalette                                 # noqa: E402
from PySide6.QtWidgets import QAbstractItemView                    # noqa: E402

REQUIRED_TOKENS = {
    "bg", "surface", "elevated", "sunken", "hover", "track",
    "border", "border_strong", "border_hover", "divider",
    "text_primary", "text_secondary", "text_tertiary", "text_disabled",
    "text_inverse", "accent", "accent_hover", "accent_pressed", "accent_text",
    "accent_soft", "accent_soft_hover", "accent_grad_end", "accent_rgb",
    "success", "success_soft", "warning", "warning_soft", "danger", "danger_soft",
    "shadow",          # v1.5.0：Dock 阴影基色（P1）
}

# 本轮新增 / 还债的 i18n key（zh/en 都必须存在且带值）
NEW_I18N_KEYS = (
    "library_empty_hint", "library_no_match", "status_ffmpeg_missing",
    "stale_need_reanalyze_play", "stale_need_reanalyze_chart", "stale_row_tip",
    "tip_clip_suspect", "tip_bpm_review", "tip_tp_over", "tip_tp_warn",
    # Phase 4：表头 tooltip 全覆盖（c3/c5/c9）+ LUFS 偏差完整值进 tooltip
    "col_lufs_tip", "col_true_peak_tip", "col_clip_detail_tip", "tip_lufs_delta",
    # v1.5.0 App Shell（layout_v2 §13：9 个 P0 + chip_error 备用）
    "page_title_results", "brand_subtitle", "library_section", "tip_library_toggle",
    "drop_rail", "drop_shortcut_hint", "chip_count", "chip_clip", "chip_error",
    "now_playing_none",
)

# 定稿列宽（DD §3.5 / ux_spec §9.5；第 0 列占位值实际由 Stretch 接管）
ZH_WIDTHS = [248, 74, 94, 118, 78, 96, 124, 124, 72, 112, 58]
# en：数据优先 + §7.5 缩写表头（Centroid Mag. / Clip Location）；削波列 120（"Possibly clipped"）
EN_WIDTHS = [248, 72, 94, 118, 70, 112, 100, 106, 120, 108, 58]

_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_PLACEHOLDER = re.compile(r"\{(\w+)\}")


class ThemeTokenTests(unittest.TestCase):
    """theme.py：token 表一致 / QSS 模板完整替换 / 调色板。"""

    def test_token_tables_match_and_cover_required_keys(self):
        import theme
        light, dark = theme.TOKENS["light"], theme.TOKENS["dark"]
        self.assertEqual(set(light), set(dark))
        self.assertTrue(REQUIRED_TOKENS <= set(light),
                        f"缺少 token: {sorted(REQUIRED_TOKENS - set(light))}")
        self.assertNotEqual(light["bg"], dark["bg"])

    def test_every_token_is_a_hex_color(self):
        import theme
        for name, table in theme.TOKENS.items():
            for key, value in table.items():
                if key == "accent_rgb":
                    # rgba($accent_rgb, 0.16) 用的 "r, g, b" 三元组
                    self.assertRegex(value, r"^\d{1,3}, \d{1,3}, \d{1,3}$", name)
                    continue
                self.assertRegex(value, _HEX_COLOR, f"{name}.{key} = {value!r}")

    def test_stylesheet_is_fully_substituted(self):
        import theme
        for name, accent in (("light", "#0a8077"), ("dark", "#2ccfbf")):
            qss = theme.stylesheet(name)
            self.assertNotIn("$", qss, f"{name} 仍有未替换的 $token")
            self.assertIn(accent, qss.lower())
            self.assertNotIn("font-family", qss)      # 字体只在代码里设
            self.assertIn("QScrollBar::handle:vertical", qss)   # 滚动条重做已落地
            self.assertIn("QSplitter::handle", qss)
            # v1.5.0 App Shell 规则（PageHeader / chips / Dock / 双栏设置 / dropZone 分态）
            for marker in ("QFrame#pageHeader", "QPushButton#btnLibrary", "QLabel#chip",
                           "QFrame#dropZone[compact=\"true\"]", "QFrame#transportDock",
                           "QLabel#dockTile", "QFrame#settingsNav",
                           "QPushButton#settingsNavItem", "QFrame#settingsCard",
                           "QFrame#actionBar", "QLabel#brandSubtitle"):
                self.assertIn(marker, qss, f"{name} 缺 {marker}")
            self.assertNotIn("QFrame#topBar", qss)           # v1.4 topBar 已删除

    def test_stylesheet_is_cached(self):
        import theme
        self.assertIs(theme.stylesheet("light"), theme.stylesheet("light"))
        self.assertIs(theme.stylesheet("dark"), theme.stylesheet("dark"))
        self.assertIsNot(theme.stylesheet("light"), theme.stylesheet("dark"))

    def test_build_palette_follows_tokens(self):
        import theme
        for name in ("light", "dark"):
            tokens = theme.TOKENS[name]
            pal = theme.build_palette(tokens)
            self.assertEqual(pal.color(QPalette.Window).name(),
                             tokens["bg"].lower())
            self.assertEqual(pal.color(QPalette.Highlight).name(),
                             tokens["accent"].lower())
            self.assertEqual(pal.color(QPalette.PlaceholderText).name(),
                             tokens["text_tertiary"].lower())
            self.assertEqual(pal.color(QPalette.Link).name(),
                             tokens["accent_text"].lower())


class UiBehaviourTests(unittest.TestCase):
    """MainWindow：本轮落地的属性 / 钩子 / 语义。"""

    @classmethod
    def setUpClass(cls):
        import main as m
        from PySide6.QtWidgets import QApplication
        cls.m = m
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        m._log = lambda *a, **k: None
        # apply_theme 会改模块级状态：整类前后保存/还原，避免污染其它测试
        cls._saved_state = dict(m._theme_state)
        cls._saved_current = m._CURRENT

    @classmethod
    def tearDownClass(cls):
        cls.m._theme_state.clear()
        cls.m._theme_state.update(cls._saved_state)
        cls.m._CURRENT = cls._saved_current
        cls.m.set_language("zh")

    def setUp(self):
        from smoke_test import MemoryConfig
        self.tmp = tempfile.TemporaryDirectory(prefix="ui-theme-test-")
        self.addCleanup(self.tmp.cleanup)
        self.win = self.m.MainWindow(MemoryConfig(self.m), data_dir=self.tmp.name)
        self.win._theme_timer.stop()
        self.addCleanup(self.win.shutdown)
        self.addCleanup(self.m.set_language, "zh")

    def test_glyph_pixmap_kinds_are_rendered_and_cached(self):
        """需要 QApplication（QPixmap）：图标现画 + 缓存（play/pause/…/chevron）。"""
        import theme
        for kind in ("play", "pause", "wave", "brand", "sidebar", "search", "check",
                     "chevron", "chevron_up", "chevron_down"):
            pm = theme.glyph_pixmap(kind, 16, 16, "#FF0000")
            self.assertFalse(pm.isNull(), kind)
            self.assertEqual((pm.width(), pm.height()), (16, 16), kind)
            img = pm.toImage()
            painted = sum(1 for x in range(img.width()) for y in range(img.height())
                          if img.pixelColor(x, y).alpha() > 0)
            self.assertGreater(painted, 0, f"{kind} 没有画出任何像素")
        self.assertIs(theme.glyph_pixmap("play", 16, 16, "#FF0000"),
                      theme.glyph_pixmap("play", 16, 16, "#FF0000"))

    # ------------------------------------------------------------ 表格 / 分隔器
    def test_table_scroll_and_header_flags(self):
        t = self.win.table
        self.assertEqual(t.verticalScrollMode(), QAbstractItemView.ScrollPerPixel)
        self.assertEqual(t.horizontalScrollMode(), QAbstractItemView.ScrollPerPixel)
        self.assertFalse(t.tabKeyNavigation())              # Tab = 离开表格
        self.assertTrue(t.hasMouseTracking())
        self.assertTrue(t.viewport().hasMouseTracking())    # 行 hover 需要
        self.assertFalse(t.alternatingRowColors())          # 去斑马
        self.assertFalse(t.showGrid())                      # 去网格线
        self.assertFalse(t.isCornerButtonEnabled())        # 右下角无小方钮
        self.assertEqual(t.verticalHeader().defaultSectionSize(), 30)

        header = t.horizontalHeader()
        self.assertFalse(header.sectionsClickable())        # 无排序就不装可点
        self.assertFalse(header.highlightSections())
        self.assertFalse(header.isSortIndicatorShown())
        self.assertFalse(header.stretchLastSection())
        self.assertEqual(header.minimumHeight(), 32)        # setFixedHeight(32)
        self.assertEqual(header.maximumHeight(), 32)
        self.assertEqual(header.textElideMode(), Qt.ElideRight)
        self.assertGreaterEqual(header.minimumSectionSize(), 56)

    def test_column_widths_follow_language(self):
        """列宽按语言下发（定稿）：zh / en 各自一套；第 0 列 Stretch、第 9 列固定。

        只断言"数值表 + 关键列下限"（稳定、不做字体像素度量，避免 Windows 字体差）。
        """
        from PySide6.QtWidgets import QHeaderView
        m = self.m
        zh = m._widths_for_lang("zh")
        en = m._widths_for_lang("en")
        self.assertEqual(zh, ZH_WIDTHS)
        self.assertEqual(len(en), 11)
        # 关键下限：削波列 en 必须放得下 "Possibly clipped"（实测 117 省略 / 118 完整 → 取 120）；
        # zh 削波列保持 72（中文 "可能削波" 更短）；数值列不得低于各自的实测临界值。
        self.assertEqual(zh[8], 72)
        self.assertEqual(en[8], 120)
        for col, floor in ((1, 70), (2, 91), (3, 116), (4, 65),
                           (5, 109), (6, 97), (7, 104), (10, 56)):
            self.assertGreaterEqual(en[col], floor, f"en c{col} 低于实测临界值")
        for col, floor in ((1, 66), (2, 91), (3, 116), (4, 65),
                           (5, 88), (6, 114), (7, 114), (10, 40)):
            self.assertGreaterEqual(zh[col], floor, f"zh c{col} 低于实测临界值")
        self.assertEqual(m._widths_for_lang("unknown"), zh)   # 未知语言回落 zh
        self.assertEqual(m._widths_for_lang("en"), list(m._COLUMN_WIDTHS["en"]))

        tv = self.win.table
        m.set_language("zh")
        self.win.retranslate()
        self.assertEqual([tv.columnWidth(c) for c in range(1, 11)], ZH_WIDTHS[1:])

        m.set_language("en")
        self.win.retranslate()
        self.assertEqual([tv.columnWidth(c) for c in range(1, 11)], EN_WIDTHS[1:])
        self.assertEqual(tv.columnWidth(8), 120)

        m.set_language("zh")
        self.win.retranslate()
        self.assertEqual(tv.columnWidth(8), 72)           # 切回来能还原
        self.assertEqual(tv.horizontalHeader().sectionResizeMode(0), QHeaderView.Stretch)
        self.assertNotEqual(tv.horizontalHeader().sectionResizeMode(9), QHeaderView.Stretch)

    def test_header_tooltips_cover_all_columns(self):
        """11 列表头都有 tooltip（c3/c5/c9 用专用说明）；英文缩写列的头靠 tooltip 给全称。"""
        m = self.m
        tv = self.win.table
        m.set_language("zh")
        self.win.retranslate()
        for c in range(11):
            item = tv.horizontalHeaderItem(c)
            self.assertTrue((item.toolTip() or "").strip(), f"c{c} 缺表头 tooltip")
        self.assertEqual(tv.horizontalHeaderItem(3).toolTip(), m.tr("col_lufs_tip"))
        self.assertEqual(tv.horizontalHeaderItem(5).toolTip(), m.tr("col_true_peak_tip"))
        self.assertEqual(tv.horizontalHeaderItem(9).toolTip(), m.tr("col_clip_detail_tip"))
        self.assertEqual(tv.horizontalHeaderItem(0).toolTip(), m.tr("col_filename"))

        m.set_language("en")
        self.win.retranslate()
        self.assertEqual(tv.horizontalHeaderItem(6).text(), "Centroid Mag.")
        self.assertEqual(tv.horizontalHeaderItem(9).text(), "Clip Location")
        self.assertIn("Magnitude", tv.horizontalHeaderItem(6).toolTip())
        self.assertIn("ratio", tv.horizontalHeaderItem(9).toolTip().lower())
        self.assertIn("Settings", tv.horizontalHeaderItem(3).toolTip())   # 目标值可在设置改

    def test_splitter_cannot_collapse_and_is_grabbable(self):
        sp = self.win.splitter
        self.assertEqual(sp.handleWidth(), 8)
        self.assertFalse(sp.isCollapsible(0))
        self.assertFalse(sp.isCollapsible(1))               # 分析区不能拖成 0 宽
        self.assertFalse(sp.childrenCollapsible())
        self.assertGreaterEqual(self.win.analysis_panel.minimumWidth(), 560)
        self.assertEqual(self.win.minimumWidth(), 960)
        self.assertEqual(self.win.minimumHeight(), 580)

    def test_table_card_carries_row_hover_delegate(self):
        from main import _RowHoverDelegate
        self.assertIsInstance(self.win.table.itemDelegate(), _RowHoverDelegate)
        self.win._set_hover_row(3)
        self.assertEqual(self.win._hover_row, 3)
        self.win._set_hover_row(-1)
        self.assertEqual(self.win._hover_row, -1)

    def test_table_key_focus_flag_toggles_card_property(self):
        self.assertFalse(bool(self.win.table_card.property("keyFocus")))
        self.win._set_table_key_focus(True)
        self.assertIs(bool(self.win.table_card.property("keyFocus")), True)
        self.win._set_table_key_focus(False)
        self.assertIs(bool(self.win.table_card.property("keyFocus")), False)

    # ------------------------------------------------------------------ 状态行
    def test_status_tone_is_a_dynamic_property(self):
        status = self.win.status
        self.win._set_status("boom", "danger")
        self.assertEqual(status.property("tone"), "danger")
        self.assertEqual(status.text(), "boom")
        self.assertEqual(status.toolTip(), "boom")          # 全文进 tooltip
        self.win._set_status("就绪")
        self.assertEqual(status.property("tone"), "")
        self.assertTrue(bool(status.alignment() & Qt.AlignRight))
        self.assertEqual(status.minimumWidth(), 180)
        self.assertEqual(status.maximumWidth(), 420)
        self.assertFalse(self.win.progress.isTextVisible())  # 6px 胶囊，不画文字

    def test_ffmpeg_missing_warning_survives_idle_refresh(self):
        self.win._ffmpeg_missing = True
        self.win._refresh_idle_status()
        self.assertEqual(self.win.status.property("tone"), "danger")
        self.win._ffmpeg_missing = False
        self.win._refresh_idle_status()
        self.assertEqual(self.win.status.property("tone"), "")
        self.assertEqual(self.win.status.text(), self.m.tr("status_ready"))

    # ------------------------------------------------------------------ 主题刷新
    def _fake_rows(self, n=3):
        from analyzer import AnalysisResult
        return [AnalysisResult(
            path=f"/tmp/ui-theme-{i}.wav", filename=f"f{i}.wav",
            duration=1.0, integrated_lufs=-14.0, channels=2, sample_rate=48000,
            true_peak_dbtp=1.0, clipped=False) for i in range(n)]

    def _apply(self, theme_name):
        """强制真正 apply（绕开 _theme_state['last'] 的跳过逻辑）。"""
        self.m._theme_state["last"] = None
        self.m.apply_theme(self.app, theme_name)

    def test_refresh_theme_rerenders_semantic_colors(self):
        import theme
        self.win._results = self._fake_rows()
        self.win._render_all()
        self.assertEqual(self.win.table.rowCount(), 3)
        for name in (self.m.THEME_LIGHT, self.m.THEME_DARK):
            tokens = theme.TOKENS[name]
            self._apply(name)
            self.win.refresh_theme()          # 不应抛异常，且重刷内联色
            tp = self.win.table.item(0, 5).foreground().color().name()
            clip = self.win.table.item(0, 8).foreground().color().name()
            self.assertEqual(tp, tokens["danger"].lower())     # tp > 0 dBTP
            self.assertEqual(clip, tokens["warning"].lower())  # 可能削波
        self.assertEqual(self.win.table.rowCount(), 3)

    def test_poll_system_theme_triggers_refresh(self):
        """跟随系统：检测到切换后必须重渲染表格（否则表内仍是旧主题色）。"""
        import theme
        from unittest import mock
        self.win._results = self._fake_rows(1)
        self.win._render_all()
        self.win.config.set(self.m.AppConfig.KEY_THEME, self.m.THEME_AUTO)
        self._apply(self.m.THEME_LIGHT)
        self.win.refresh_theme()
        self.assertEqual(self.win.table.item(0, 5).foreground().color().name(),
                         theme.TOKENS["light"]["danger"].lower())
        with mock.patch.object(self.m, "detect_system_dark", return_value=True):
            self.win._poll_system_theme()
        self.assertEqual(self.m._theme_state["last"], self.m.THEME_DARK)
        self.assertEqual(self.win.table.item(0, 5).foreground().color().name(),
                         theme.TOKENS["dark"]["danger"].lower())

    # ------------------------------------------------------------------ dragOver
    def test_dropzone_drag_over_property_and_compact_state(self):
        dz = self.win.drop_zone
        self.assertTrue(dz.acceptDrops())
        self.assertFalse(bool(dz.property("dragOver")))
        dz._set_drag_over(True)
        self.assertIs(bool(dz.property("dragOver")), True)
        dz._set_drag_over(False)
        self.assertIs(bool(dz.property("dragOver")), False)

        # 紧凑态 132 ↔ 56（有结果时压成横条）
        self.assertEqual(dz.minimumHeight(), dz.MIN_H_FULL)
        self.assertFalse(dz.icon.isHidden())
        dz.set_compact(True)
        self.assertEqual(dz.minimumHeight(), dz.MIN_H_COMPACT)
        self.assertEqual(dz.MIN_H_COMPACT, 56)
        self.assertTrue(dz.icon.isHidden())
        self.assertTrue(dz.hint.isHidden())
        dz.set_compact(False)
        self.assertFalse(dz.icon.isHidden())
        self.assertFalse(dz.hint.isHidden())

    def test_library_panel_styled_background_and_drag_over(self):
        lp = self.win.library_panel
        self.assertEqual(lp.objectName(), "libraryPanel")
        # 自定义 QWidget 子类必须开 WA_StyledBackground，否则 QSS 面片画不出来
        self.assertTrue(lp.testAttribute(Qt.WA_StyledBackground))
        self.assertFalse(bool(lp.property("dragOver")))
        lp._set_drag_over(True)
        self.assertIs(bool(lp.property("dragOver")), True)
        lp._set_drag_over(False)
        self.assertIs(bool(lp.property("dragOver")), False)
        self.assertEqual(lp.list_widget.verticalScrollMode(),
                         QAbstractItemView.ScrollPerPixel)

    # ------------------------------------------------------------------ SeekBar
    def test_seekbar_constants_unchanged(self):
        from main import SeekBar
        self.assertEqual(SeekBar.HIT_R, 7.0)         # 抓取热区半径：严禁改
        self.assertEqual(SeekBar.HEAD_W, 3.0)        # 播放头细竖条
        self.assertEqual(SeekBar.HEAD_H, 18.0)
        self.assertEqual(SeekBar.MARK_W, 2.0)        # 削波标记线宽
        self.assertEqual(SeekBar.TRACK_H, 6)
        self.assertGreaterEqual(SeekBar.MARK_H, 15)
        self.assertFalse(self.win.seek_slider.isEnabled())   # 未装载音频时禁用

    def test_seekbar_click_and_handle_drag_semantics(self):
        from PySide6.QtTest import QTest
        sb = self.win.seek_slider
        sb.setRange(0, 1000)
        sb.setValue(0)
        sb.setEnabled(True)
        sb.resize(300, 26)
        finished = []
        sb.seekFinished.connect(finished.append)

        # 热区外点击 = 直接跳转
        QTest.mouseClick(sb, Qt.LeftButton, Qt.NoModifier, QPoint(250, 13))
        self.assertEqual(len(finished), 1)
        self.assertGreater(finished[-1], 700)

        # 播放头 ±HIT_R 内按下 = 抓住拖动（保持相对偏移）
        sb.setValue(500)
        finished.clear()
        hx = int(sb._value_to_x(500))
        QTest.mousePress(sb, Qt.LeftButton, Qt.NoModifier, QPoint(hx + 3, 13))
        QTest.mouseMove(sb, QPoint(hx + 43, 13))
        QTest.mouseRelease(sb, Qt.LeftButton, Qt.NoModifier, QPoint(hx + 43, 13))
        self.assertEqual(len(finished), 1)
        # 相对偏移 3px 被保留 → 结果明显小于"点哪跳哪"的 hx+43
        self.assertLess(finished[-1], sb._x_to_value(hx + 43))
        self.assertGreater(finished[-1], 500)

    # ------------------------------------------------------------- i18n 与文案
    def test_language_roundtrip_switches_texts(self):
        m = self.m
        m.set_language("zh")
        self.win.retranslate()
        zh_btn = self.win.btn_settings.text()
        zh_hdr = self.win.table.horizontalHeaderItem(0).text()
        self.assertEqual(zh_hdr, "文件名")

        m.set_language("en")
        self.win.retranslate()
        self.assertNotEqual(self.win.btn_settings.text(), zh_btn)
        self.assertIn("Settings", self.win.btn_settings.text())
        self.assertEqual(self.win.table.horizontalHeaderItem(0).text(), "Filename")

        m.set_language("zh")
        self.win.retranslate()
        self.assertEqual(self.win.btn_settings.text(), zh_btn)
        self.assertEqual(self.win.table.horizontalHeaderItem(0).text(), "文件名")

    def test_shortcuts_registered(self):
        """⌘O / ⌘,（源里写 Ctrl+O / Ctrl+,，macOS 上 Qt 自动映射为 ⌘）。
        注意：offscreen 平台不会派发快捷键激活，这里只锁"注册正确"，
        真实按下由真机手测覆盖。
        """
        from PySide6.QtGui import QKeySequence
        self.assertFalse(self.win.btn_open.shortcut().isEmpty())
        self.assertEqual(self.win.btn_open.shortcut(),
                         QKeySequence(QKeySequence.Open))
        self.assertEqual(self.win.btn_settings.shortcut(),
                         QKeySequence("Ctrl+,"))

    def test_i18n_table_is_consistent_and_new_keys_present(self):
        m = self.m
        for key in NEW_I18N_KEYS:
            self.assertIn(key, m._T, f"缺少 i18n key: {key}")
            self.assertNotEqual(m._T[key][0], m._T[key][1], key)   # 必须双语
        for key, pair in m._T.items():
            self.assertIsInstance(pair, tuple, key)
            self.assertEqual(len(pair), 2, key)
            zh, en = pair
            self.assertTrue(zh and en, f"{key} 有空文案")
            self.assertEqual(sorted(_PLACEHOLDER.findall(zh)),
                             sorted(_PLACEHOLDER.findall(en)),
                             f"{key} 的占位符在 zh/en 不一致")
        # 用占位符实际格式化后不应残留花括号
        for lang in ("zh", "en"):
            m.set_language(lang)
            for key, pair in m._T.items():
                names = _PLACEHOLDER.findall(pair[0])
                text = m.tr(key, **{n: "X" for n in names}) if names else m.tr(key)
                self.assertNotIn("{", text, f"{lang}:{key} -> {text!r}")
                self.assertNotIn("}", text, f"{lang}:{key} -> {text!r}")
        self.assertIn("X", m.tr("tip_tp_warn", thr="X"))

    def test_no_legacy_hardcoded_colors_left_in_main(self):
        """旧主题硬编码色 / 内联 setStyleSheet 应清零（DD §7 颜色纪律）。"""
        import main as m
        with open(m.__file__, encoding="utf-8") as f:
            src = f.read()
        for legacy in ("#d9534f", "#e6a23c", "#888888", "#4a90d9", "#2c5d8f"):
            self.assertNotIn(legacy, src, f"main.py 仍残留旧色 {legacy}")
        self.assertEqual(src.count(".setStyleSheet("), 1,
                         "只允许 apply_theme 里的 app.setStyleSheet 一处")
        # 语义色一律从 token 取（_render_row 里 t = _CURRENT）
        self.assertIn('QColor(t["danger"])', src)
        self.assertIn('t["warning"]', src)
        self.assertIn('t["text_tertiary"]', src)


if __name__ == '__main__':
    unittest.main()
