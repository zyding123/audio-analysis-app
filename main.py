#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
音频分析 — macOS / Windows 桌面 GUI。

特性：
  · 拖入音频文件/文件夹，后台自动分析，无需实时播放
  · 逐文件测量：积分响度 LUFS / 响度范围 LRA / 真峰值 / 频谱质心 / 满幅削波 / 速度 BPM
  · 表格展示结果，可导出 CSV / JSON
  · 选中记录即可试听（播放 / 暂停按钮，空格键控制）
  · 支持浅色 / 深色 / 跟随系统主题，内置设置对话框
"""

import csv
import json
import math
import os
import sys
import tempfile
from dataclasses import dataclass, field

from PySide6.QtCore import (
    Qt, QThread, QEvent, QObject, QSettings, QTimer, QSize, QUrl,
    QPointF, QRectF, Signal, Slot,
)
from PySide6.QtGui import (
    QColor, QDragEnterEvent, QDropEvent, QIcon, QKeySequence,
    QLinearGradient, QPainter, QPalette, QPen, QPixmap, QDesktopServices,
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QFrame, QTableWidget, QTableWidgetItem,
    QHeaderView, QProgressBar, QFileDialog, QAbstractItemView, QMessageBox,
    QDialog, QFormLayout, QGroupBox, QComboBox, QDoubleSpinBox, QCheckBox,
    QSplitter, QListWidget, QListWidgetItem, QLineEdit, QStyle, QAbstractSpinBox,
    QSizePolicy, QScrollArea, QStyledItemDelegate, QAbstractButton,
)

# 主题层（token / QSS 模板 / QPalette / 自绘图标）
import theme as ui_theme
from theme import glyph_pixmap, mono_font, repolish, style_variant

# 播放引擎（QtMultimedia）：不可用时其余功能仍正常工作，播放按钮自动禁用
try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    _PLAYER_AVAILABLE = True
except Exception:  # noqa: BLE001
    QAudioOutput = None  # type: ignore
    QMediaPlayer = None  # type: ignore
    _PLAYER_AVAILABLE = False

from analyzer import (
    AnalysisCancelled, AnalysisResult, analyze_file, clip_summary, ensure_ffmpeg, file_signature,
)
import updater


# --------------------------------------------------------------------------- #
# 平台相关（macOS / Windows）
# --------------------------------------------------------------------------- #

IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform == "win32"


def _app_data_dir() -> str:
    """用户数据目录（曲库、分析结果）。"""
    if IS_WIN:
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(base, "AudioBatchAnalyzer")
    return os.path.join(os.path.expanduser("~"), "Library",
                        "Application Support", "AudioBatchAnalyzer")


def _log_dir() -> str:
    """诊断日志目录。"""
    if IS_WIN:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "AudioAnalysis", "Logs")
    return os.path.join(os.path.expanduser("~"), "Library", "Logs")


def _log(msg: str):
    """写诊断日志（append + 立即落盘，崩溃时也能保留最后执行到哪一步）。"""
    try:
        import time
        folder = _log_dir()
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "AudioAnalysis.log")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%H:%M:%S')}] {msg}\n")
    except Exception:
        pass


# =========================================================================
# 应用版本
# =========================================================================

from version import APP_VERSION, APP_BUILD


# =========================================================================
# 国际化（中文 / 英语）
# =========================================================================

_LANG = "zh"

_T = {
    "app_title": ("音频分析", "Audio Analysis"),
    "main_title": ("音频分析", "Audio Analysis"),
    "btn_library": ("☰ 曲库", "☰ Library"),
    "library_title": ("🎵 曲库", "🎵 Library"),
    "library_search_ph": ("搜索歌曲…", "Search songs…"),
    "btn_add": ("添加", "Add"),
    "btn_multi": ("多选", "Select"),
    "btn_delete": ("删除", "Delete"),
    "library_hint": ("双击歌曲开始分析", "Double-click a song to analyze"),
    "library_empty_hint": ("点「添加」或把音频文件拖到这里",
                           "Click Add or drop audio files here"),
    "library_no_match": ("没有匹配的歌曲", "No matching songs"),
    "btn_open": ("打开文件…", "Open Files…"),
    "btn_clear": ("清空列表", "Clear List"),
    "btn_stop": ("停止", "Stop"),
    "btn_play": ("播放", "Play"),
    "btn_pause": ("暂停", "Pause"),
    "tip_play": ("播放选中的音频（空格键）", "Play selected audio (Space)"),
    "tip_pause": ("暂停播放（空格键）", "Pause playback (Space)"),
    "seek_tip": ("拖动可定位播放位置；红色竖线 = 满幅削波位置",
                 "Drag to seek; red line = full-scale clipping position"),
    "status_need_select": ("请先在表格中选择一条记录", "Select a record in the table first"),
    "status_play_failed": ("播放失败：", "Playback failed: "),
    "status_player_unavailable": ("播放组件不可用（缺少 QtMultimedia）",
                                  "Player unavailable (QtMultimedia missing)"),
    # ── 图表窗口 ──
    "tip_table_dblclick": ("双击任意记录可打开频谱图表（声谱图 + 平均频谱曲线）",
                           "Double-click a record to open charts (spectrogram + spectrum)"),
    "chart_generating": ("正在生成图表（首次约需几秒）…", "Generating charts…"),
    "chart_step_curve": ("频谱图完成，正在绘制平均频谱曲线…",
                         "Spectrogram done, rendering spectrum curve…"),
    "chart_done": ("生成完成", "Done"),
    "chart_spec_caption": ("频谱图（时频能量分布，对数频率刻度）",
                           "Spectrogram (time–frequency, log frequency)"),
    "chart_curve_caption": ("平均频谱曲线（Welch PSD）",
                            "Average Spectrum Curve (Welch PSD)"),
    "chart_save_spec": ("保存频谱图…", "Save Spectrogram…"),
    "chart_save_curve": ("保存频谱曲线…", "Save Spectrum…"),
    "chart_saved_to": ("已保存到：", "Saved to: "),
    "chart_gen_failed": ("图表生成失败：", "Chart generation failed: "),
    "chart_close": ("关闭", "Close"),
    "btn_select": ("多选", "Select"),
    "btn_delete_selected": ("删除选中", "Delete Selected"),
    "btn_export_csv": ("导出 CSV", "Export CSV"),
    "btn_export_json": ("导出 JSON", "Export JSON"),
    "btn_settings": ("⚙ 设置", "⚙ Settings"),
    "col_filename": ("文件名", "Filename"),
    "col_duration": ("时长", "Duration"),
    "col_channels": ("声道/采样率", "Ch/SR"),
    "col_lufs": ("LUFS 积分响度", "LUFS Integrated"),
    "col_lra": ("LRA (LU)", "LRA (LU)"),
    "col_true_peak": ("真峰值 dBTP", "True Peak dBTP"),
    "col_centroid_mag": ("频谱质心 幅度加权", "Centroid Mag."),
    "col_centroid_pow": ("频谱质心 功率加权", "Centroid Power"),
    "col_centroid_mag_tip": ("幅度加权（行业标准口径）：Σf·|X| / Σ|X|，单位 Hz。"
                             "逐帧质心的时间算术平均，与 librosa / 教科书定义一致。",
                             "Magnitude-weighted centroid (industry standard): "
                             "Σf·|X|/Σ|X| Hz, time-averaged over frames."),
    "col_centroid_pow_tip": ("功率加权（旧版口径）：Σf·|X|² / Σ|X|²，单位 Hz。"
                             "逐帧质心的时间算术平均；数值通常明显低于幅度加权。",
                             "Power-weighted centroid (legacy): Σf·|X|²/Σ|X|² Hz, "
                             "time-averaged over frames."),
    "col_bpm": ("BPM", "BPM"),
    "col_bpm_tip": ("自动检测速度（BPM，整数显示）；受节拍强弱影响，可能出现半速/倍速歧义",
                    "Auto-detected tempo (integer); may be ambiguous by ×2/÷2"),
    "col_true_peak_tip": (
        "真峰值 dBTP：重建波形的峰值；>0 dBTP 显示红（满幅），"
        "超过告警阈值显示琥珀（阈值可在设置修改）",
        "True peak dBTP: peak of the reconstructed waveform; red above 0 dBTP "
        "(full scale), amber above the warning threshold (adjustable in Settings)."),
    "col_clip_detail_tip": (
        "削波位置与占比：满幅平台出现的时间段 + 占样本比例（疑似提示，不代表听感失真判决）",
        "Clip location & ratio: full-scale plateau time ranges + share of samples "
        "(heuristic hint, not a distortion verdict)."),
    "col_lufs_tip": (
        "LUFS 积分响度；偏差绝对值 >2 LU 时格内追加紧凑的 (Δ-4.6) = "
        "相对目标参考值（设置，默认 -14 LUFS）的偏差；完整偏差见 tooltip",
        "Integrated loudness; when |Δ| > 2 LU a compact (Δ-4.6) suffix shows the "
        "offset from the target (Settings, default −14 LUFS); full value in the tooltip."),
    "tip_lufs_delta": ("响度偏差 {delta} LU（目标参考值 {target} LU）",
                        "Loudness offset {delta} LU (target {target} LU)"),
    "col_clip": ("削波", "Clipping"),
    "col_clip_detail": ("削波位置/占比", "Clip Location"),
    "settings_title": ("设置", "Settings"),
    "group_appearance": ("外观", "Appearance"),
    "label_theme": ("主题：", "Theme:"),
    "theme_light": ("浅色", "Light"),
    "theme_dark": ("深色", "Dark"),
    "theme_auto": ("跟随系统", "Follow System"),
    "group_language": ("语言", "Language"),
    "label_language": ("语言：", "Language:"),
    "lang_zh": ("中文", "中文"),
    "lang_en": ("English", "English"),
    "theme_hint": ("「跟随系统」会在系统切换深浅色时自动跟随。",
                    "Follow System auto-tracks the OS light/dark mode."),
    "group_analysis": ("分析", "Analysis"),
    "label_target_lufs": ("目标 LUFS 参考值：", "Target LUFS:"),
    "label_tp_warn": ("真峰值警告阈值：", "True Peak Warning Threshold:"),
    "lufs_hint": ("常见平台：QQ 音乐/网易云约 -14，Spotify -14，YouTube -14，Apple Music -16，广播 -23。",
                   "Common targets: Spotify/YouTube -14, Apple Music -16, broadcast -23."),
    "group_behavior": ("行为", "Behavior"),
    "label_append_on_drop": ("拖入新文件时追加到当前列表（取消勾选则清空再分析）",
                             "Append when dropping new files (clear otherwise)"),
    "label_clear_on_start": ("启动时自动清空上次结果列表", "Clear results on startup"),
    "label_auto_add_library": ("拖入分析界面时自动加入曲库",
                               "Auto-add to library when dropped into analysis"),
    "btn_save": ("保存", "Save"),
    "btn_cancel": ("取消", "Cancel"),
    "status_ready": ("就绪", "Ready"),
    "status_analyzing": ("分析中…", "Analyzing…"),
    "status_progress": ("分析中… {done}/{total}", "Analyzing… {done}/{total}"),
    "status_done": ("完成，共 {n} 个结果", "Done, {n} result(s)"),
    "status_cleared": ("已清空列表", "List cleared"),
    "status_deleted": ("已删除 {n} 条记录", "Deleted {n} record(s)"),
    "status_multi_on": ("多选模式：点按选择，点「删除选中」移除",
                        "Selection mode: click to select, then Delete Selected"),
    "status_multi_off": ("已退出多选", "Exited selection mode"),
    "status_none_selected": ("未选择任何记录", "No record selected"),
    "status_no_audio": ("未找到可分析的音频文件", "No analyzable audio files found"),
    "status_file_missing": ("文件不存在：", "File not found: "),
    "status_stopping": ("正在停止…", "Stopping…"),
    "status_stopped": ("已停止（保留 {n} 个结果）", "Stopped ({n} result(s) kept)"),
    "status_exported": ("已导出：", "Exported: "),
    "status_ffmpeg_missing": ("⚠ 未检测到 ffmpeg，请先安装（brew install ffmpeg）",
                              "⚠ ffmpeg not found — install it first (brew install ffmpeg)"),
    "stale_need_reanalyze_play": ("源文件已更新，请重新分析后试听",
                                  "Source changed — analyze again before playing"),
    "stale_need_reanalyze_chart": ("源文件已更新，请重新分析后查看图表",
                                   "Source changed — analyze again before viewing charts"),
    "stale_row_tip": ("源文件已更新或不存在，请重新分析",
                      "Source changed or missing — analyze again"),
    "tip_clip_suspect": ("满幅平台/样本越界检测属于疑似提示，不代表听感失真判决",
                         "Full-scale plateau / out-of-range samples are a heuristic hint, "
                         "not a distortion verdict"),
    "tip_bpm_review": ("自动节拍估计，仍需人工复核", "Auto tempo estimate; review manually"),
    "tip_tp_over": ("真峰值超过 0 dBTP（满幅）", "True peak exceeds 0 dBTP (full scale)"),
    "tip_tp_warn": ("真峰值超过告警阈值 {thr} dBTP",
                    "True peak exceeds warning threshold {thr} dBTP"),
    "export_failed": ("导出失败", "Export failed"),
    "clip_yes": ("⚠ 疑似", "⚠ Suspected"),
    "clip_maybe": ("可能削波", "Possibly clipped"),
    "clip_ok": ("未检出", "Not detected"),
    "no_clip": ("无满幅削波", "No full-scale clipping"),
    "drop_title": ("将音频文件或文件夹拖到这里", "Drop audio files or folders here"),
    "drop_hint": ("支持 WAV / AIFF / FLAC / MP3 / M4A / AAC / OGG 等 · 后台自动分析，无需播放",
                   "Supports WAV / AIFF / FLAC / MP3 / M4A / AAC / OGG · auto-analyzes in background"),
    # ── 更新与关于 ──
    "group_update": ("更新与关于", "Update & About"),
    "label_current_version": ("当前版本：", "Current version:"),
    "btn_check_update": ("检查更新", "Check for Updates"),
    "btn_download_install": ("下载并安装", "Download & Install"),
    "btn_install_now": ("立即安装", "Install Now"),
    "btn_view_release": ("查看发布说明", "View Release Notes"),
    "btn_cancel_download": ("取消下载", "Cancel Download"),
    "btn_about": ("关于…", "About…"),
    "label_auto_check_update": ("启动时自动检查更新（每天最多一次）",
                                "Auto-check for updates on startup (once a day at most)"),
    "update_checking": ("正在检查更新…", "Checking for updates…"),
    "update_latest": ("已是最新版本（v{ver}）", "You're up to date (v{ver})"),
    "update_found": ("发现新版本 v{new}（当前 v{cur}）",
                     "New version v{new} available (current v{cur})"),
    "update_no_platform_asset": ("v{ver} 暂无适配本平台的安装包，当前 v{cur} 可继续使用",
                                 "v{ver} has no installer for this platform; v{cur} remains the latest here"),
    "update_downloading": ("正在下载 v{ver}…", "Downloading v{ver}…"),
    "update_download_cancelled": ("已取消下载", "Download cancelled"),
    "update_verifying": ("下载完成，正在校验 SHA-256…", "Download complete, verifying SHA-256…"),
    "update_preparing": ("校验通过，正在准备安装…", "Verified, preparing installation…"),
    "update_staged": ("更新已就绪，点「立即安装」完成更新",
                      "Update ready — click Install Now to finish"),
    "update_ready_title": ("更新已就绪", "Update Ready"),
    "update_ready_body_mac": ("新版本 v{ver} 已下载并校验。\n应用即将退出，自动完成安装后会重新打开。",
                              "Version v{ver} has been downloaded and verified.\nThe app will quit, install automatically, then reopen."),
    "update_ready_body_win": ("新版本 v{ver} 已下载并校验。\n即将启动安装向导并退出本程序，请按向导提示完成安装。",
                              "Version v{ver} has been downloaded and verified.\nThe setup wizard will start and this app will quit. Follow the wizard to finish."),
    "update_err_network": ("网络错误：{detail}", "Network error: {detail}"),
    "update_check_failed": ("检查更新失败，请检查网络后重试",
                            "Update check failed — check your network and retry"),
    "update_download_failed": ("下载失败：{detail}", "Download failed: {detail}"),
    "update_err_sha256": ("校验失败：安装包与 SHA-256 不一致，已放弃安装",
                          "Verification failed: installer does not match its SHA-256; install aborted"),
    "update_err_dev_mode": ("当前为源码运行模式，无法自动安装，已打开下载页面",
                            "Running from source — auto-install unavailable; download page opened"),
    "update_err_no_asset": ("该版本没有适配本平台的安装包，已打开下载页面",
                            "No installer for this platform in that release; download page opened"),
    "update_err_mount": ("挂载安装镜像失败：{detail}", "Failed to mount the installer image: {detail}"),
    "update_err_no_app": ("安装镜像里没有找到 App", "No app found inside the installer image"),
    "update_err_version": ("安装包内的版本/标识与预期不符，已放弃安装",
                            "Installer bundle version/identifier mismatch; install aborted"),
    "update_err_copy": ("复制新版本失败：{detail}", "Failed to copy the new version: {detail}"),
    "update_err_launch": ("无法启动安装程序", "Could not launch the installer"),
    "update_prompt_title": ("发现新版本", "Update Available"),
    "update_prompt_body": ("发现新版本 v{new}（当前 v{cur}）。\n下载与安装都在应用内完成。",
                           "Version v{new} is available (current v{cur}).\nDownload and install happen inside the app."),
    "btn_later": ("稍后", "Later"),
    "btn_skip_version": ("跳过此版本", "Skip This Version"),
    "about_title": ("关于 音频分析", "About Audio Analysis"),
    "about_desc": ("批量音频测量工具：积分响度 LUFS / 响度范围 LRA / 真峰值 / 频谱质心 / 满幅削波 / BPM，内置频谱图与平均频谱曲线。",
                    "Batch audio measurement: integrated LUFS / LRA / true peak / spectral centroid / full-scale clipping / BPM, with built-in spectrogram and spectrum charts."),
    "about_github": ("GitHub 项目主页：", "GitHub project home:"),
    "btn_ok": ("好", "OK"),
}


def tr(key: str, **kwargs) -> str:
    idx = 0 if _LANG == "zh" else 1
    text = _T.get(key, (key, key))[idx]
    if kwargs:
        return text.format(**kwargs)
    return text


def set_language(lang: str):
    global _LANG
    _LANG = "zh" if lang == "zh" else "en"


# CSV 导出表头（按当前语言）
_CSV_HEADERS = {
    "zh": ["文件名", "路径", "时长(s)", "声道", "采样率", "LUFS积分响度",
           "LRA(LU)", "真峰值(dBTP)", "样本峰值(dBFS)",
           "频谱质心·幅度加权(Hz)", "频谱质心·功率加权(Hz)",
           "是否削波", "削波样本数", "削波占比(%)", "削波位置", "BPM", "错误"],
    "en": ["Filename", "Path", "Duration(s)", "Channels", "Sample Rate",
           "Integrated LUFS", "LRA(LU)", "True Peak(dBTP)", "Sample Peak(dBFS)",
           "Centroid Mag.(Hz)", "Centroid Pow.(Hz)",
           "Clipped", "Clipped Samples", "Clip Percent(%)", "Clip Positions",
           "BPM", "Error"],
}

# 结果表列宽（按语言；index 0 是占位值，第 0 列由 QHeaderView.Stretch 接管，第 9 列固定）。
# 口径（Phase 4 定稿，DD §3.5 / ux_spec §9.5）：11 个表头 + 全部数据都不省略
# （仅第 0 列的超长文件名、第 9 列削波详情长文按设计截断，全文在 tooltip）；永不为表头压数据列。
# padding 0 8px（两侧 16）+ delegate 文本边距 ~7 → 数据列需「文本宽 + 23」。
# 实测（离屏逐格渲染宽度 vs 不省略宽度，二分找"首次不省略"的临界列宽）：
#   zh 临界：c1 66 · c2 91 · c3 116 · c4 65 · c5 88 · c6 114 · c7 114 · c8 70 · c9 头 68 · c10 40
#   en 临界：c1 66 · c2 91 · c3 116 · c4 65 · c5 109 · c6 97 · c7 104 · c8 118 · c9 头 71 · c10 40
#   （en 的 c5 由表头 "True Peak dBTP" 决定；c8 由数据 "Possibly clipped"(95.2px) 决定：
#     117 仍省略、118 起完整 → 取 120；c6/c9 靠 §7.5 的 en 缩写表头 "Centroid Mag."/
#     "Clip Location" 省宽；表头全称与口径说明都在表头 tooltip 里）
# 以下 = 临界 + 2~18px 余量；1380 窗（表格 viewport 1092）下文件名列 zh ≈142 / en ≈134。
# 注：设计侧按 sectionSizeHint 给的 en c2=86 / c3=114 实测会省略（"2ch · 48.0k" 需 91、
#     "−18.6 (Δ−4.6)" 需 116；sectionSizeHint/sizeHintForColumn 未含 QSS padding 16 +
#     delegate 边距 7），故 c2 取 94、c3 取 118。
_COLUMN_WIDTHS = {
    "zh": (248, 74, 94, 118, 78, 96, 124, 124, 72, 112, 58),
    "en": (248, 72, 94, 118, 70, 112, 100, 106, 120, 108, 58),
}


def _widths_for_lang(lang: str):
    """结果表 11 列宽度（第 0 列为占位值，实际由 Stretch 决定）。"""
    return list(_COLUMN_WIDTHS.get(lang, _COLUMN_WIDTHS["zh"]))


# 表头 tooltip：全部 11 列都挂（列头被省略/缩写时 hover 看全称与口径；无专用说明的用列名本身）
_HEADER_TIP_KEYS = (
    "col_filename", "col_duration", "col_channels", "col_lufs_tip",
    "col_lra", "col_true_peak_tip", "col_centroid_mag_tip",
    "col_centroid_pow_tip", "col_clip", "col_clip_detail_tip", "col_bpm_tip",
)


AUDIO_EXTS = {
    # 音频格式
    ".wav", ".aiff", ".aif", ".flac", ".mp3", ".m4a", ".aac", ".ogg", ".oga",
    ".opus", ".wma", ".caf", ".ape",
    # 视频格式（只分析其中的音频轨）
    ".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".flv", ".wmv",
    ".mpg", ".mpeg", ".ts", ".mts", ".m2ts", ".3gp", ".vob",
}

# 文件对话框过滤器中展示的音频/视频格式
MEDIA_FILE_FILTER = (
    "音频/视频文件 (*.wav *.aiff *.aif *.flac *.mp3 *.m4a *.aac *.ogg *.opus "
    "*.mp4 *.mov *.m4v *.mkv *.webm *.avi *.wmv *.ts *.mpg *.mpeg);;所有文件 (*)"
)


def collect_audio_files(paths):
    result = []
    seen = set()
    for p in paths:
        if os.path.isdir(p):
            for root, _dirs, files in os.walk(p):
                for f in sorted(files):
                    full = os.path.join(root, f)
                    if os.path.splitext(f)[1].lower() in AUDIO_EXTS:
                        if full not in seen:
                            seen.add(full)
                            result.append(full)
        elif os.path.isfile(p):
            if p not in seen:
                seen.add(p)
                result.append(p)
    return result


# =========================================================================
# 曲库
# =========================================================================

@dataclass
class LibraryItem:
    path: str = ""
    filename: str = ""

    def to_dict(self) -> dict:
        return {"path": self.path, "filename": self.filename}

    @classmethod
    def from_dict(cls, d: dict) -> "LibraryItem":
        return cls(path=d.get("path", ""), filename=d.get("filename", ""))


class LibraryPanel(QWidget):
    """左侧曲库边栏：暂存歌曲（不立即分析），双击才进入右侧分析界面。"""

    activate_requested = Signal(str)   # 双击条目 → 文件路径
    data_changed = Signal()            # 增删后发射（用于持久化）

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("libraryPanel")
        # 自定义 QWidget 子类默认不画 QSS 背景 → 侧栏面片 / dragOver 边都靠这一行
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAcceptDrops(True)
        self._items = []            # list[LibraryItem]
        self._selection_mode = False
        self.setMinimumWidth(230)
        self.setMaximumWidth(380)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self.title_label = QLabel(tr("library_title"))
        self.title_label.setObjectName("libraryTitle")
        layout.addWidget(self.title_label)

        self.search_box = QLineEdit()
        self.search_box.setObjectName("librarySearch")
        self.search_box.setPlaceholderText(tr("library_search_ph"))
        self.search_box.setClearButtonEnabled(True)
        self.search_box.textChanged.connect(self._refresh)
        # 前置放大镜（自绘图标，跟随主题色）
        self._search_action = self.search_box.addAction(
            QIcon(), QLineEdit.ActionPosition.LeadingPosition)
        layout.addWidget(self.search_box)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.btn_add = QPushButton(tr("btn_add"))
        self.btn_add.setToolTip(tr("btn_add"))
        style_variant(self.btn_add, "secondary")
        self.btn_add.clicked.connect(self._open_add_dialog)
        self.btn_multi = QPushButton(tr("btn_multi"))
        self.btn_multi.setCheckable(True)
        style_variant(self.btn_multi, "ghost")
        self.btn_multi.clicked.connect(self._toggle_selection)
        self.btn_delete = QPushButton(tr("btn_delete"))
        style_variant(self.btn_delete, "danger")
        self.btn_delete.setEnabled(False)
        self.btn_delete.clicked.connect(self._delete_selected)
        btn_row.addWidget(self.btn_add, 1)
        btn_row.addWidget(self.btn_multi)
        btn_row.addWidget(self.btn_delete)
        layout.addLayout(btn_row)

        self.hint_label = QLabel(tr("library_hint"))
        self.hint_label.setObjectName("dropHint")
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)

        self.list_widget = QListWidget()
        self.list_widget.setSelectionMode(QAbstractItemView.SingleSelection)
        # 像素级滚动（默认 ScrollPerItem 会让滚轮一格一格跳，「生硬」的主因）
        self.list_widget.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list_widget.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list_widget.setMouseTracking(True)                 # ::item:hover 需要
        self.list_widget.viewport().setMouseTracking(True)
        self.list_widget.setTabKeyNavigation(False)
        self.list_widget.itemDoubleClicked.connect(self._on_double_click)
        self.list_widget.itemSelectionChanged.connect(self._update_delete_btn)
        layout.addWidget(self.list_widget, stretch=1)

        self.refresh_assets()

    # ---- 主题资产 ----
    def refresh_assets(self):
        """主题切换后重生成搜索框前置图标。"""
        if self._search_action is None:
            return
        self._search_action.setIcon(QIcon(glyph_pixmap(
            "search", 14, 14, _CURRENT["text_tertiary"], self.devicePixelRatioF())))

    def retranslate(self):
        self.title_label.setText(tr("library_title"))
        self.search_box.setPlaceholderText(tr("library_search_ph"))
        self.search_box.setAccessibleName(tr("library_search_ph"))
        self.btn_add.setText(tr("btn_add"))
        self.btn_multi.setText(tr("btn_multi"))
        self.btn_delete.setText(tr("btn_delete"))
        self._set_hint_state()

    # ---- 数据访问 ----
    def set_items(self, items):
        self._items = list(items)
        self._refresh()

    def get_items(self):
        return list(self._items)

    def add_paths(self, paths):
        existing = {it.path for it in self._items}
        added = 0
        for p in paths:
            if p and p not in existing:
                self._items.append(LibraryItem(path=p, filename=os.path.basename(p)))
                existing.add(p)
                added += 1
        if added:
            self._refresh()
            self.data_changed.emit()

    # ---- 内部 ----
    def _set_hint_state(self):
        """提示文案三态：空库 / 搜索无匹配 / 默认可双击。"""
        query = self.search_box.text().strip()
        if query:
            key = "library_hint" if self.list_widget.count() else "library_no_match"
        else:
            key = "library_hint" if self._items else "library_empty_hint"
        self.hint_label.setText(tr(key))

    def _refresh(self):
        query = self.search_box.text().strip().lower()
        self.list_widget.clear()
        for it in self._items:
            if query and query not in it.filename.lower():
                continue
            item = QListWidgetItem(it.filename)
            item.setData(Qt.UserRole, it.path)
            item.setToolTip(it.path)
            item.setSizeHint(QSize(0, 30))      # 行高 30（QSS height 兜底）
            self.list_widget.addItem(item)
        self._set_hint_state()

    def _on_double_click(self, item):
        path = item.data(Qt.UserRole)
        if path:
            self.activate_requested.emit(path)

    def _update_delete_btn(self):
        has = len(self.list_widget.selectedItems()) > 0
        self.btn_delete.setEnabled(has and self._selection_mode)

    def _toggle_selection(self):
        self._selection_mode = self.btn_multi.isChecked()
        self.list_widget.setSelectionMode(
            QAbstractItemView.MultiSelection if self._selection_mode
            else QAbstractItemView.SingleSelection)
        if not self._selection_mode:
            self.list_widget.clearSelection()
        self._update_delete_btn()

    def _delete_selected(self):
        paths = {it.data(Qt.UserRole) for it in self.list_widget.selectedItems()}
        if not paths:
            return
        self._items = [it for it in self._items if it.path not in paths]
        self._refresh()
        self._update_delete_btn()
        self.data_changed.emit()

    def _open_add_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "添加歌曲到曲库", "", MEDIA_FILE_FILTER)
        if files:
            self.add_paths(files)

    # ---- 拖拽 ----
    def _set_drag_over(self, on: bool):
        on = bool(on)
        if bool(self.property("dragOver")) == on:
            return
        self.setProperty("dragOver", on)
        repolish(self)

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.setDropAction(Qt.CopyAction)
            event.accept()
            self._set_drag_over(True)
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._set_drag_over(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent):
        self._set_drag_over(False)
        urls = event.mimeData().urls()
        paths = [u.toLocalFile() for u in urls if u.isLocalFile()]
        if paths:
            event.setDropAction(Qt.CopyAction)
            event.accept()
            self.add_paths(collect_audio_files(paths))
        else:
            event.ignore()


# =========================================================================
# 配置（持久化到 QSettings，macOS 下存到 ~/Library/Preferences/）
# =========================================================================

THEME_LIGHT = "light"
THEME_DARK = "dark"
THEME_AUTO = "auto"


class AppConfig:
    KEY_THEME = "ui/theme"                       # light / dark / auto
    KEY_LANGUAGE = "ui/language"                 # zh / en
    KEY_TARGET_LUFS = "analysis/target_lufs"     # float, 用于显示偏差
    KEY_TRUE_PEAK_WARN = "analysis/tp_warn_db"   # float, 真峰值警告阈值
    KEY_APPEND_ON_DROP = "behavior/append_on_drop"     # bool
    KEY_CLEAR_ON_START = "behavior/clear_on_start"     # bool
    KEY_AUTO_ADD_LIBRARY = "behavior/auto_add_library"  # bool
    KEY_AUTO_CHECK_UPDATE = "update/auto_check"         # bool, 启动时自动检查更新
    KEY_UPDATE_LAST_CHECK = "update/last_check"         # float, 上次检查时间戳
    KEY_UPDATE_SKIPPED = "update/skipped_version"       # str, 用户跳过的版本

    DEFAULTS = {
        KEY_THEME: THEME_AUTO,
        KEY_LANGUAGE: "zh",
        KEY_TARGET_LUFS: -14.0,
        KEY_TRUE_PEAK_WARN: -1.0,
        KEY_APPEND_ON_DROP: True,
        KEY_CLEAR_ON_START: False,
        KEY_AUTO_ADD_LIBRARY: False,
        KEY_AUTO_CHECK_UPDATE: True,
        KEY_UPDATE_LAST_CHECK: 0.0,
        KEY_UPDATE_SKIPPED: "",
    }

    def __init__(self):
        self.s = QSettings("WorkBuddy", "AudioBatchAnalyzer")

    def get(self, key):
        default = self.DEFAULTS.get(key)
        v = self.s.value(key, default)
        # 类型修正
        if isinstance(default, bool):
            if isinstance(v, str):
                return v.lower() in ("1", "true", "yes", "on")
            return bool(v)
        if isinstance(default, int) and isinstance(v, str):
            try:
                return int(v)
            except ValueError:
                return default
        if isinstance(default, float) and isinstance(v, str):
            try:
                return float(v)
            except ValueError:
                return default
        return v

    def set(self, key, value):
        self.s.setValue(key, value)
        self.s.sync()


# =========================================================================
# 主题
# =========================================================================

# 当前生效主题的 token 表（apply_theme 时更新；供 _render_row / SeekBar / 图标取色）
_CURRENT = ui_theme.T_LIGHT


def detect_system_dark() -> bool:
    """检测系统深浅色（纯 Python，不依赖 Qt 接口）。"""
    if IS_WIN:
        # Windows：注册表 AppsUseLightTheme（0 = 深色，1 = 浅色）
        try:
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
            try:
                value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            finally:
                winreg.CloseKey(key)
            return value == 0
        except Exception as e:  # noqa: BLE001
            _log(f"detect_system_dark(win): 异常 {e!r}")
            return False
    try:
        import plistlib
        path = os.path.expanduser("~/Library/Preferences/.GlobalPreferences.plist")
        with open(path, "rb") as f:
            data = plistlib.load(f)
        style = data.get("AppleInterfaceStyle", "")
        dark = "Dark" in str(style)
        return dark
    except Exception as e:
        _log(f"detect_system_dark: 异常 {e!r}")
        return False


def resolve_theme(theme_setting: str) -> str:
    """配置值 → 实际生效主题（auto 解析为 light/dark）。"""
    if theme_setting == THEME_AUTO:
        return THEME_DARK if detect_system_dark() else THEME_LIGHT
    return theme_setting


_theme_state = {"applying": False, "last": None}


def apply_theme(app: QApplication, theme: str):
    """theme: THEME_LIGHT / THEME_DARK。设置全局样式 + 调色板 + 样式表。

    注意：setStyle / setPalette 会触发 StyleChange / PaletteChange 事件，
    进而回调 MainWindow.changeEvent；若无重入保护会无限递归导致崩溃。
    浅色也用 build_palette（不再吃 standardPalette），否则占位符 / 链接 /
    文本选中色永远停在系统默认蓝。
    """
    global _CURRENT
    if theme not in (THEME_LIGHT, THEME_DARK):
        theme = THEME_LIGHT
    if _theme_state["applying"]:
        _log(f"apply_theme({theme}): 重入保护触发，跳过")
        return  # 重入保护：打断 setStyle→StyleChange→changeEvent→apply_theme 递归
    if _theme_state["last"] == theme:
        _log(f"apply_theme({theme}): 主题未变，跳过")
        return  # 主题未变化，跳过

    _theme_state["applying"] = True
    try:
        key = THEME_DARK if theme == THEME_DARK else THEME_LIGHT
        tokens = ui_theme.TOKENS[key]
        _log(f"apply_theme({theme}): setStyle Fusion 前")
        app.setStyle("Fusion")
        _log(f"apply_theme({theme}): setStyle 完成")
        app.setPalette(ui_theme.build_palette(tokens))
        app.setStyleSheet(ui_theme.stylesheet(key))
        _CURRENT = tokens
        _theme_state["last"] = theme
        _log(f"apply_theme({theme}): 完成")
    finally:
        _theme_state["applying"] = False


# =========================================================================
# 设置对话框
# =========================================================================

class SettingsDialog(QDialog):
    def __init__(self, config: AppConfig, parent=None):
        super().__init__(parent)
        self.config = config
        self.setWindowTitle(f"{tr('settings_title')} · v{APP_VERSION}")
        self.setMinimumWidth(460)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 18)
        root.setSpacing(12)

        # ── 外观 ──
        self.gb_appearance = QGroupBox(tr("group_appearance"))
        form_a = QFormLayout(self.gb_appearance)
        self._style_form(form_a)
        self.theme_combo = QComboBox()
        self.theme_combo.addItem(tr("theme_light"), THEME_LIGHT)
        self.theme_combo.addItem(tr("theme_dark"), THEME_DARK)
        self.theme_combo.addItem(tr("theme_auto"), THEME_AUTO)
        cur = self.config.get(AppConfig.KEY_THEME)
        idx_map = {THEME_LIGHT: 0, THEME_DARK: 1, THEME_AUTO: 2}
        self.theme_combo.setCurrentIndex(idx_map.get(cur, 2))
        self.label_theme = QLabel(tr("label_theme"))
        form_a.addRow(self.label_theme, self.theme_combo)
        self.theme_hint = QLabel(tr("theme_hint"))
        self.theme_hint.setWordWrap(True)
        self.theme_hint.setObjectName("dropHint")
        form_a.addRow("", self.theme_hint)
        root.addWidget(self.gb_appearance)

        # ── 语言 ──
        self.gb_language = QGroupBox(tr("group_language"))
        form_lang = QFormLayout(self.gb_language)
        self._style_form(form_lang)
        self.lang_combo = QComboBox()
        self.lang_combo.addItem(tr("lang_zh"), "zh")
        self.lang_combo.addItem(tr("lang_en"), "en")
        cur_lang = self.config.get(AppConfig.KEY_LANGUAGE)
        self.lang_combo.setCurrentIndex(0 if cur_lang == "zh" else 1)
        self.label_language = QLabel(tr("label_language"))
        form_lang.addRow(self.label_language, self.lang_combo)
        root.addWidget(self.gb_language)

        # ── 分析 ──
        self.gb_analysis = QGroupBox(tr("group_analysis"))
        form_an = QFormLayout(self.gb_analysis)
        self._style_form(form_an)
        self.target_lufs = QDoubleSpinBox()
        self.target_lufs.setRange(-30.0, -6.0)
        self.target_lufs.setSingleStep(0.5)
        self.target_lufs.setSuffix(" LUFS")
        self.target_lufs.setValue(float(self.config.get(AppConfig.KEY_TARGET_LUFS)))
        self.label_target_lufs = QLabel(tr("label_target_lufs"))
        form_an.addRow(self.label_target_lufs, self.target_lufs)
        self.tp_warn = QDoubleSpinBox()
        self.tp_warn.setRange(-6.0, 6.0)
        self.tp_warn.setSingleStep(0.5)
        self.tp_warn.setSuffix(" dBTP")
        self.tp_warn.setValue(float(self.config.get(AppConfig.KEY_TRUE_PEAK_WARN)))
        self.label_tp_warn = QLabel(tr("label_tp_warn"))
        form_an.addRow(self.label_tp_warn, self.tp_warn)
        self.lufs_hint = QLabel(tr("lufs_hint"))
        self.lufs_hint.setWordWrap(True)
        self.lufs_hint.setObjectName("dropHint")
        form_an.addRow("", self.lufs_hint)
        root.addWidget(self.gb_analysis)

        # ── 行为 ──
        self.gb_behavior = QGroupBox(tr("group_behavior"))
        v_b = QVBoxLayout(self.gb_behavior)
        self.append_check = QCheckBox(tr("label_append_on_drop"))
        self.append_check.setChecked(bool(self.config.get(AppConfig.KEY_APPEND_ON_DROP)))
        v_b.addWidget(self.append_check)
        self.clear_start_check = QCheckBox(tr("label_clear_on_start"))
        self.clear_start_check.setChecked(bool(self.config.get(AppConfig.KEY_CLEAR_ON_START)))
        v_b.addWidget(self.clear_start_check)
        self.auto_add_library_check = QCheckBox(tr("label_auto_add_library"))
        self.auto_add_library_check.setChecked(bool(self.config.get(AppConfig.KEY_AUTO_ADD_LIBRARY)))
        v_b.addWidget(self.auto_add_library_check)
        root.addWidget(self.gb_behavior)

        # ── 更新与关于 ──
        self.gb_update = QGroupBox(tr("group_update"))
        v_u = QVBoxLayout(self.gb_update)
        v_u.setSpacing(8)
        row_ver = QHBoxLayout()
        self.label_current_version = QLabel(tr("label_current_version"))
        self.version_label = QLabel(f"v{APP_VERSION}")
        self.version_label.setFont(mono_font(12))
        row_ver.addWidget(self.label_current_version)
        row_ver.addWidget(self.version_label)
        row_ver.addStretch(1)
        self.btn_about = QPushButton(tr("btn_about"))
        style_variant(self.btn_about, "secondary")
        self.btn_about.clicked.connect(self._open_about)
        row_ver.addWidget(self.btn_about)
        v_u.addLayout(row_ver)

        row_check = QHBoxLayout()
        self.update_status = QLabel("")
        self.update_status.setWordWrap(True)
        self.update_status.setObjectName("dropHint")
        row_check.addWidget(self.update_status, 1)
        self.btn_check_update = QPushButton(tr("btn_check_update"))
        style_variant(self.btn_check_update, "secondary")
        self.btn_check_update.clicked.connect(lambda: self._check_update(manual=True))
        row_check.addWidget(self.btn_check_update)
        v_u.addLayout(row_check)

        self.update_progress = QProgressBar()
        self.update_progress.setObjectName("updateProgress")
        self.update_progress.setRange(0, 100)
        self.update_progress.setValue(0)
        self.update_progress.setTextVisible(False)   # 6px 胶囊条，百分比由下方文案承担
        self.update_progress.hide()
        v_u.addWidget(self.update_progress)
        self.update_progress_label = QLabel("")
        self.update_progress_label.setObjectName("dropHint")
        self.update_progress_label.hide()
        v_u.addWidget(self.update_progress_label)

        row_act = QHBoxLayout()
        row_act.addStretch(1)
        self.btn_view_release = QPushButton(tr("btn_view_release"))
        style_variant(self.btn_view_release, "ghost")
        self.btn_view_release.clicked.connect(self._view_release)
        self.btn_view_release.hide()
        row_act.addWidget(self.btn_view_release)
        self.btn_cancel_download = QPushButton(tr("btn_cancel_download"))
        style_variant(self.btn_cancel_download, "secondary")
        self.btn_cancel_download.clicked.connect(self._cancel_download)
        self.btn_cancel_download.hide()
        row_act.addWidget(self.btn_cancel_download)
        self.btn_download_install = QPushButton(tr("btn_download_install"))
        style_variant(self.btn_download_install, "primary")
        self.btn_download_install.clicked.connect(self._download_or_install)
        self.btn_download_install.hide()
        row_act.addWidget(self.btn_download_install)
        v_u.addLayout(row_act)

        self.auto_check_update = QCheckBox(tr("label_auto_check_update"))
        self.auto_check_update.setChecked(bool(self.config.get(AppConfig.KEY_AUTO_CHECK_UPDATE)))
        v_u.addWidget(self.auto_check_update)
        root.addWidget(self.gb_update)

        # 更新流程状态
        self._update_info = None        # 检查到的新版本
        self._check_worker = None
        self._dl_worker = None
        self._prep_worker = None
        self._staged_path = ""          # 已下载/暂存、等待安装的包
        self._dl_dest = ""

        # ── 按钮 ──
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_cancel = QPushButton(tr("btn_cancel"))
        style_variant(self.btn_cancel, "secondary")
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_save = QPushButton(tr("btn_save"))
        style_variant(self.btn_save, "primary")
        self.btn_save.setObjectName("dlgPrimary")
        repolish(self.btn_save)
        self.btn_save.clicked.connect(self._save)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_save)
        root.addLayout(btn_row)

        # 默认按钮必须是「保存」：否则 Qt 会把创建顺序里第一个 autoDefault 按钮
        # （btn_about）当成默认按钮，回车弹出「关于…」。
        for b in (self.btn_about, self.btn_check_update, self.btn_view_release,
                  self.btn_cancel_download, self.btn_download_install, self.btn_cancel):
            b.setAutoDefault(False)
        self.btn_save.setDefault(True)
        QWidget.setTabOrder(self.btn_cancel, self.btn_save)

    @staticmethod
    def _style_form(form: QFormLayout):
        """表单行：行距 10、标签右对齐（与 GroupBox 卡片内边距对齐）。"""
        form.setContentsMargins(0, 4, 0, 0)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

    def _set_update_status(self, text: str, tone: str = ""):
        """更新区状态文字（`#dropHint` + tone；失败用 danger，不内联颜色）。"""
        self.update_status.setText(text)
        if self.update_status.property("tone") != (tone or ""):
            self.update_status.setProperty("tone", tone or "")
            repolish(self.update_status)

    def retranslate(self):
        self.setWindowTitle(f"{tr('settings_title')} · v{APP_VERSION}")
        self.gb_appearance.setTitle(tr("group_appearance"))
        self.gb_language.setTitle(tr("group_language"))
        self.gb_analysis.setTitle(tr("group_analysis"))
        self.gb_behavior.setTitle(tr("group_behavior"))
        self.theme_combo.setItemText(0, tr("theme_light"))
        self.theme_combo.setItemText(1, tr("theme_dark"))
        self.theme_combo.setItemText(2, tr("theme_auto"))
        self.label_theme.setText(tr("label_theme"))
        self.label_language.setText(tr("label_language"))
        self.label_target_lufs.setText(tr("label_target_lufs"))
        self.label_tp_warn.setText(tr("label_tp_warn"))
        self.theme_hint.setText(tr("theme_hint"))
        self.lufs_hint.setText(tr("lufs_hint"))
        self.append_check.setText(tr("label_append_on_drop"))
        self.clear_start_check.setText(tr("label_clear_on_start"))
        self.auto_add_library_check.setText(tr("label_auto_add_library"))
        self.gb_update.setTitle(tr("group_update"))
        self.label_current_version.setText(tr("label_current_version"))
        self.btn_about.setText(tr("btn_about"))
        self.btn_check_update.setText(tr("btn_check_update"))
        self.btn_view_release.setText(tr("btn_view_release"))
        self.btn_cancel_download.setText(tr("btn_cancel_download"))
        self.btn_download_install.setText(
            tr("btn_install_now") if self._staged_path else tr("btn_download_install"))
        self.auto_check_update.setText(tr("label_auto_check_update"))
        self.btn_cancel.setText(tr("btn_cancel"))
        self.btn_save.setText(tr("btn_save"))

    def _save(self):
        _log("_save: 开始")
        idx_map = {0: THEME_LIGHT, 1: THEME_DARK, 2: THEME_AUTO}
        theme = idx_map[self.theme_combo.currentIndex()]
        _log(f"_save: 主题={theme}")
        self.config.set(AppConfig.KEY_THEME, theme)
        self.config.set(AppConfig.KEY_LANGUAGE,
                        "zh" if self.lang_combo.currentIndex() == 0 else "en")
        self.config.set(AppConfig.KEY_TARGET_LUFS, float(self.target_lufs.value()))
        self.config.set(AppConfig.KEY_TRUE_PEAK_WARN, float(self.tp_warn.value()))
        self.config.set(AppConfig.KEY_APPEND_ON_DROP, bool(self.append_check.isChecked()))
        self.config.set(AppConfig.KEY_CLEAR_ON_START, bool(self.clear_start_check.isChecked()))
        self.config.set(AppConfig.KEY_AUTO_ADD_LIBRARY, bool(self.auto_add_library_check.isChecked()))
        self.config.set(AppConfig.KEY_AUTO_CHECK_UPDATE, bool(self.auto_check_update.isChecked()))
        _log("_save: 其余设置已保存，即将 accept")
        self.accept()
        _log("_save: accept 完成")

    # ------------------------------------------------------- 更新与关于
    def _open_about(self):
        dlg = AboutDialog(self)
        dlg.exec()

    def _view_release(self):
        url = self._update_info.page_url if self._update_info else \
            f"{updater.REPO_HOME}/releases/latest"
        QDesktopServices.openUrl(QUrl(url))

    def _check_update(self, manual: bool):
        """检查更新（manual=True 时无论结果都给出状态反馈）。"""
        if self._check_worker is not None or self._dl_worker is not None:
            return
        import time
        self.config.set(AppConfig.KEY_UPDATE_LAST_CHECK, time.time())
        self.btn_check_update.setEnabled(False)
        self._set_update_status(tr("update_checking"))
        self._check_worker = updater.UpdateCheckWorker(self)
        self._check_worker.checked.connect(self._on_checked)
        self._check_worker.start()

    def _on_checked(self, info, err, detail):
        self._check_worker = None
        self.btn_check_update.setEnabled(True)
        if err or info is None:
            _log(f"检查更新失败: {err} {detail}")
            self._set_update_status(tr("update_check_failed"), "danger")
            return
        if updater.is_newer(info.version, APP_VERSION):
            if not getattr(info, "asset_url", ""):
                # 该版本没有本平台的安装包（例如只发布了 macOS 的版本）：不算可更新
                self._update_info = None
                self._set_update_status(
                    tr("update_no_platform_asset", ver=info.version, cur=APP_VERSION))
                self.btn_download_install.hide()
                self.btn_view_release.show()
                _log(f"新版本 {info.version} 无本平台安装包，不提示可更新")
                return
            self._update_info = info
            self._staged_path = ""
            self._set_update_status(
                tr("update_found", new=info.version, cur=APP_VERSION))
            self.btn_download_install.setText(tr("btn_download_install"))
            self.btn_download_install.show()
            self.btn_view_release.show()
            _log(f"发现新版本 {info.version}（当前 {APP_VERSION}）")
        else:
            self._update_info = None
            self._set_update_status(tr("update_latest", ver=APP_VERSION), "success")
            self.btn_download_install.hide()
            self.btn_view_release.hide()

    def begin_update_download(self, info):
        """供主窗口自动检查后调用：打开设置即开始下载指定版本。"""
        self._update_info = info
        self._set_update_status(tr("update_found", new=info.version, cur=APP_VERSION))
        self.btn_view_release.show()
        self._start_download()

    def _download_or_install(self):
        if self._staged_path:
            self._confirm_install()
        else:
            self._start_download()

    def _start_download(self):
        info = self._update_info
        if info is None or self._dl_worker is not None:
            return
        if not info.asset_url:
            self._set_update_status(tr("update_err_no_asset"), "warning")
            QDesktopServices.openUrl(QUrl(info.page_url))
            return
        # 源码运行模式无法自动替换安装，直接打开下载页面
        if updater.IS_MAC and updater.current_app_bundle() is None:
            self._set_update_status(tr("update_err_dev_mode"), "warning")
            QDesktopServices.openUrl(QUrl(info.page_url))
            return
        if updater.IS_WIN and not getattr(sys, "frozen", False):
            self._set_update_status(tr("update_err_dev_mode"), "warning")
            QDesktopServices.openUrl(QUrl(info.page_url))
            return
        work = tempfile.mkdtemp(prefix="audio-analysis-update-dl-")
        self._dl_dest = os.path.join(work, info.asset_name)
        self.btn_download_install.hide()
        self.btn_check_update.setEnabled(False)
        self.btn_cancel_download.show()
        self.update_progress.setValue(0)
        self.update_progress.setFormat("%p%")
        self.update_progress.show()
        self.update_progress_label.setText("0%")
        self.update_progress_label.show()
        self._set_update_status(tr("update_downloading", ver=info.version))
        _log(f"开始下载更新 {info.version}: {info.asset_url}")
        self._dl_worker = updater.DownloadWorker(info.asset_url, self._dl_dest, self)
        self._dl_worker.progress.connect(self._on_dl_progress)
        self._dl_worker.done.connect(self._on_dl_done)
        self._dl_worker.failed.connect(self._on_dl_failed)
        self._dl_worker.start()

    def _on_dl_progress(self, received, total):
        if total > 0:
            pct = min(100, int(received * 100 / total))
            self.update_progress.setValue(pct)
            self.update_progress_label.setText(
                f"{pct}%  ·  {updater.format_bytes(received)} / {updater.format_bytes(total)}")
        else:
            self.update_progress_label.setText(updater.format_bytes(received))

    def _on_dl_done(self, path):
        self._dl_worker = None
        self.btn_cancel_download.hide()
        self.update_progress.setValue(100)
        self._set_update_status(tr("update_verifying"))
        _log(f"更新下载完成: {path}")
        self._prep_worker = updater.InstallPrepWorker(self._update_info, path, self)
        self._prep_worker.prepared.connect(self._on_prepared)
        self._prep_worker.start()

    def _on_dl_failed(self, err, detail):
        self._dl_worker = None
        self.btn_cancel_download.hide()
        self.update_progress.hide()
        self.update_progress_label.hide()
        self.btn_check_update.setEnabled(True)
        if err == updater.ERR_CANCELLED:
            self._set_update_status(tr("update_download_cancelled"), "warning")
            if self._update_info is not None:
                self.btn_download_install.show()
        else:
            _log(f"更新下载失败: {err} {detail}")
            self._set_update_status(
                tr("update_download_failed", detail=detail or err), "danger")
            if self._update_info is not None:
                self.btn_download_install.show()

    def _cancel_download(self):
        if self._dl_worker is not None:
            self._dl_worker.cancel()

    def _on_prepared(self, path, err, detail):
        self._prep_worker = None
        self.update_progress.hide()
        self.update_progress_label.hide()
        self.btn_check_update.setEnabled(True)
        if err:
            _log(f"更新准备失败: {err} {detail}")
            key = {
                updater.ERR_SHA256: "update_err_sha256",
                updater.ERR_MOUNT: "update_err_mount",
                updater.ERR_NO_APP: "update_err_no_app",
                updater.ERR_VERSION: "update_err_version",
                updater.ERR_COPY: "update_err_copy",
            }.get(err, "update_download_failed")
            self._set_update_status(tr(key, detail=detail or err), "danger")
            if self._update_info is not None:
                self.btn_download_install.show()
            return
        self._staged_path = path
        self._set_update_status(tr("update_staged"), "success")
        self.btn_download_install.setText(tr("btn_install_now"))
        self.btn_download_install.show()
        self._confirm_install()

    def _confirm_install(self):
        info = self._update_info
        if info is None or not self._staged_path:
            return
        body = tr("update_ready_body_mac" if updater.IS_MAC else "update_ready_body_win",
                  ver=info.version)
        box = QMessageBox(self)
        box.setWindowTitle(tr("update_ready_title"))
        box.setText(body)
        box.setIcon(QMessageBox.Information)
        btn_go = box.addButton(tr("btn_install_now"), QMessageBox.AcceptRole)
        btn_go.setObjectName("dlgPrimary")   # 主按钮上强调色（DD §3.11）
        repolish(btn_go)                     # objectName 变了要重新匹配 QSS
        box.addButton(tr("btn_later"), QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is btn_go:
            self._do_install()

    def _do_install(self):
        info = self._update_info
        path = self._staged_path
        if info is None or not path:
            return
        if updater.IS_MAC:
            bundle = updater.current_app_bundle()
            if not bundle:
                self._set_update_status(tr("update_err_dev_mode"), "warning")
                QDesktopServices.openUrl(QUrl(info.page_url))
                return
            script = updater.make_apply_script(os.getpid(), bundle, path)
            script_path = os.path.join(os.path.dirname(path), "apply-update.sh")
            try:
                with open(script_path, "w", encoding="utf-8") as f:
                    f.write(script)
            except OSError as e:
                self._set_update_status(tr("update_err_copy", detail=str(e)), "danger")
                return
            if not updater.launch_apply_script(script_path):
                self._set_update_status(tr("update_err_launch"), "danger")
                return
            _log(f"更新 {info.version} 已就绪，退出以完成安装")
            self.accept()
            QApplication.instance().quit()
        else:
            if not updater.launch_windows_installer(path):
                self._set_update_status(tr("update_err_launch"), "danger")
                return
            _log(f"更新 {info.version} 安装向导已启动，退出本程序")
            self.accept()
            QApplication.instance().quit()

    def reject(self):
        # 下载进行中关闭对话框 = 取消下载（与守夜的进度面板行为一致）
        if self._dl_worker is not None:
            self._dl_worker.cancel()
            self._dl_worker.wait(3000)
            self._dl_worker = None
        super().reject()

    def cancel_workers(self):
        """应用退出前取消/等待所有更新线程，避免 QThread 运行中被销毁。"""
        if self._dl_worker is not None:
            self._dl_worker.cancel()
        for w in (self._dl_worker, self._prep_worker, self._check_worker):
            if w is not None:
                w.wait(3000)
        self._dl_worker = self._prep_worker = self._check_worker = None


# =========================================================================
# 关于对话框
# =========================================================================

class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("about_title"))
        self.setModal(True)
        self.setMinimumWidth(440)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 18)
        root.setSpacing(12)

        title = QLabel(tr("app_title"))
        title.setObjectName("dialogTitle")       # 20px / 700（QSS）
        root.addWidget(title)

        ver = QLabel(f"v{APP_VERSION} (build {APP_BUILD})")
        ver.setObjectName("dropHint")
        ver.setFont(mono_font(12))               # 版本号等宽
        root.addWidget(ver)

        desc = QLabel(tr("about_desc"))
        desc.setWordWrap(True)
        root.addWidget(desc)

        cap = QLabel(tr("about_github"))
        cap.setObjectName("dropHint")
        root.addWidget(cap)
        link = QLabel(f'<a href="{updater.REPO_HOME}">{updater.REPO_HOME}</a>')
        link.setOpenExternalLinks(True)
        link.setTextInteractionFlags(Qt.TextBrowserInteraction)
        root.addWidget(link)

        row = QHBoxLayout()
        row.addStretch(1)
        ok = QPushButton(tr("btn_ok"))
        style_variant(ok, "primary")
        ok.setDefault(True)                      # 回车 = 好
        ok.clicked.connect(self.accept)
        row.addWidget(ok)
        root.addLayout(row)


# =========================================================================
# 播放进度条
# =========================================================================

class SeekBar(QWidget):
    """播放进度条（自绘）：轨道 + 进度 + 竖条播放头 + 削波位置红色标记。

    交互约定：
      · 点击 / 拖动任意位置直接定位（按下即发出 seekStarted，松开发出 seekFinished）
      · 拖动中 valueChanged 实时发出（外部做时间预览）
      · 播放头视觉为细竖条（3×18px，精准感），但抓取热区仍为半径 7px（与旧版
        圆形手柄一致，共 14px 宽）——在热区内按下为"抓住拖动"（保持相对偏移，
        适合微调），热区外按下为"点击跳转"（播放头先跳到该处再跟随拖动）
      · set_marks() 设置削波位置（毫秒列表），绘制为红色竖线（可多处）；
        标记、播放头与鼠标交互共用同一套坐标映射，保证所见即所得。
    """

    seekStarted = Signal()
    seekFinished = Signal(int)
    valueChanged = Signal(int)

    TRACK_H = 6      # 轨道高度（半径 3 圆角）
    HEAD_W = 3.0     # 播放头竖条宽度（细，显精准）
    HEAD_H = 18.0    # 播放头竖条高度
    HIT_R = 7.0      # 播放头抓取命中半径（触摸面积与旧圆形手柄一致）—— 严禁改
    MARK_H = 16      # 削波标记线高度（保证肉眼可见）
    MARK_W = 2.0     # 削波标记线宽

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(26)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)       # hover 时播放头光晕变大
        self._minimum = 0
        self._maximum = 0
        self._value = 0
        self._marks = []          # 削波位置（毫秒，float）
        self._dragging = False
        self._grab_offset = 0.0   # 抓住播放头时的相对偏移（像素）
        self._hovering = False    # 指针悬停在控件上（P1：光晕增强）

    # ---- 数据接口（与 QSlider 保持同名，便于调用方统一）----
    def setRange(self, lo, hi):
        lo, hi = int(lo), int(hi)
        self._minimum = lo
        self._maximum = max(hi, lo)
        self._value = max(self._minimum, min(self._maximum, self._value))
        self.update()

    def minimum(self):
        return self._minimum

    def maximum(self):
        return self._maximum

    def setValue(self, v):
        v = max(self._minimum, min(self._maximum, int(v)))
        if v != self._value:
            self._value = v
            self.valueChanged.emit(v)
            self.update()

    def value(self):
        return self._value

    def set_marks(self, marks_ms):
        """设置削波标记（毫秒位置列表）。"""
        self._marks = sorted(float(m) for m in marks_ms)
        self.update()

    # ---- 坐标映射（标记 / 播放头 / 交互共用，保证三者对齐）----
    def _track_span(self):
        left = self.HIT_R + 1.0
        right = max(left + 1.0, self.width() - self.HIT_R - 1.0)
        return left, right

    def _value_to_x(self, v):
        left, right = self._track_span()
        if self._maximum <= self._minimum:
            return left
        frac = (float(v) - self._minimum) / (self._maximum - self._minimum)
        return left + frac * (right - left)

    def _x_to_value(self, x):
        left, right = self._track_span()
        if self._maximum <= self._minimum:
            return self._minimum
        frac = (float(x) - left) / (right - left)
        frac = max(0.0, min(1.0, frac))
        return int(round(self._minimum + frac * (self._maximum - self._minimum)))

    # ---- 鼠标交互 ----
    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton or not self.isEnabled():
            return
        x = event.position().x()
        handle_x = self._value_to_x(self._value)
        if abs(x - handle_x) <= self.HIT_R:
            # 按在播放头热区内（±HIT_R）：抓住拖动，保持相对偏移（精准微调）
            self._grab_offset = x - handle_x
        else:
            # 按在热区外：播放头先跳到该位置，再跟随拖动
            self._grab_offset = 0.0
            self.setValue(self._x_to_value(x))
        self._dragging = True
        self.setCursor(Qt.ClosedHandCursor)
        self.seekStarted.emit()
        event.accept()

    def mouseMoveEvent(self, event):
        if self._dragging:
            self.setValue(
                self._x_to_value(event.position().x() - self._grab_offset))
            event.accept()

    def mouseReleaseEvent(self, event):
        if self._dragging and event.button() == Qt.LeftButton:
            x = event.position().x() - self._grab_offset
            self._dragging = False
            self._grab_offset = 0.0
            self.setValue(self._x_to_value(x))
            self.seekFinished.emit(self.value())
            self.setCursor(Qt.PointingHandCursor)
            event.accept()

    # ---- hover（P1：光晕变亮 + 拖动光标切换；不改任何定位/信号逻辑）----
    def enterEvent(self, event):
        self._hovering = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovering = False
        self.update()
        super().leaveEvent(event)

    # ---- 绘制 ----
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        mid = self.height() / 2.0
        left, right = self._track_span()
        dark = self.palette().color(QPalette.Window).lightness() < 128
        enabled = self.isEnabled()
        t = _CURRENT

        if enabled:
            track_col = QColor(t["track"])
            prog_head = QColor(t["accent"])
            prog_tail = QColor(t["accent_grad_end"])
            # 播放头：暗色主题浅墨白 / 浅色主题深青——在轨道与进度条上都保持高对比
            handle_col = QColor(t["text_primary"] if dark else t["accent_text"])
            mark_col = QColor(t["danger"])
            glow_col = QColor(t["accent"])
            glow_alpha = 0.22 if self._hovering or self._dragging else 0.16
            glow_r = 11.0 if self._hovering or self._dragging else 9.0
        else:
            track_col = QColor(t["track"])
            prog_head = prog_tail = QColor(t["border_strong"])
            handle_col = QColor(t["border_hover"])
            mark_col = QColor(t["danger"])
            mark_col.setAlphaF(0.40)          # 禁用时淡化
            glow_col = None
            glow_alpha, glow_r = 0.0, 0.0

        r = self.TRACK_H / 2.0
        # 1) 轨道
        p.setPen(Qt.NoPen)
        p.setBrush(track_col)
        p.drawRoundedRect(QRectF(left, mid - r, right - left, self.TRACK_H), r, r)

        # 2) 已播放进度（青色水平渐变；很窄时把半径钳到半宽，避免变水滴）
        if self._maximum > self._minimum:
            px = self._value_to_x(self._value)
            w = px - left
            if w > 0.5:
                grad = QLinearGradient(left, 0.0, max(left + 1.0, px), 0.0)
                grad.setColorAt(0.0, prog_head)
                grad.setColorAt(1.0, prog_tail)
                p.setBrush(grad)
                rr = min(r, w / 2.0)
                p.drawRoundedRect(QRectF(left, mid - r, w, self.TRACK_H), rr, rr)

        # 3) 播放头光晕（先画光晕再画竖条：让 7px 热区"看得见"）
        cx = self._value_to_x(self._value)
        if glow_col is not None:
            halo = QColor(glow_col)
            halo.setAlphaF(glow_alpha)
            p.setPen(Qt.NoPen)
            p.setBrush(halo)
            p.drawEllipse(QPointF(cx, mid), glow_r, glow_r)

        # 4) 播放头（细竖条：视觉精准；抓取热区仍为 HIT_R 半径，方便点按拖动）
        p.setPen(QPen(handle_col, self.HEAD_W, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(cx, mid - self.HEAD_H / 2.0),
                   QPointF(cx, mid + self.HEAD_H / 2.0))

        # 5) 削波标记（最上层）：先画对比打底描边，再画 danger 竖线
        if self._marks and self._maximum > self._minimum:
            top = mid - self.MARK_H / 2.0
            bottom = mid + self.MARK_H / 2.0
            under = QColor(0, 0, 0, 70) if dark else QColor(255, 255, 255, 150)
            p.setPen(QPen(under, self.MARK_W + 2.0, Qt.SolidLine, Qt.FlatCap))
            for m in self._marks:
                mx = self._value_to_x(m)
                if left - 1.0 <= mx <= right + 1.0:
                    p.drawLine(QPointF(mx, top), QPointF(mx, bottom))
            p.setPen(QPen(mark_col, self.MARK_W, Qt.SolidLine, Qt.FlatCap))
            for m in self._marks:
                mx = self._value_to_x(m)
                if left - 1.0 <= mx <= right + 1.0:
                    p.drawLine(QPointF(mx, top), QPointF(mx, bottom))


# =========================================================================
# 拖拽区
# =========================================================================

class DropZone(QFrame):
    files_dropped = Signal(list)

    MIN_H_FULL = 132      # 空态 / 常规高度
    MIN_H_COMPACT = 56    # 有结果后的紧凑横条

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setObjectName("dropZone")
        self.setMinimumHeight(self.MIN_H_FULL)
        self.setMaximumHeight(16777215)
        self.setProperty("compact", False)

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignCenter)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)

        # 44×44 圆角图标瓦片 + 24×24 自绘波形（跟随主题色；不再是 emoji）
        self.icon = QLabel()
        self.icon.setObjectName("dropIcon")
        self.icon.setAlignment(Qt.AlignCenter)
        self.icon.setFixedSize(44, 44)
        self.icon.setAccessibleName("")
        self.text = QLabel(tr("drop_title"))
        self.text.setAlignment(Qt.AlignCenter)
        self.text.setObjectName("dropText")
        self.hint = QLabel(tr("drop_hint"))
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setObjectName("dropHint")
        layout.addWidget(self.icon, 0, Qt.AlignCenter)
        layout.addWidget(self.text)
        layout.addWidget(self.hint)

        self.refresh_assets()

    def refresh_assets(self):
        """主题切换后重生成图标瓦片里的波形。"""
        self.icon.setPixmap(glyph_pixmap(
            "wave", 24, 24, _CURRENT["accent_text"], self.devicePixelRatioF()))

    def retranslate(self):
        self.text.setText(tr("drop_title"))
        self.hint.setText(tr("drop_hint"))

    # ---- 紧凑态（有结果时压成 56px 横条，给表格让出 ~76px）----
    def set_compact(self, compact: bool):
        compact = bool(compact)
        if bool(self.property("compact")) == compact:
            return
        self.setProperty("compact", compact)
        self.icon.setVisible(not compact)
        self.hint.setVisible(not compact)
        self.setMinimumHeight(self.MIN_H_COMPACT if compact else self.MIN_H_FULL)
        self.setMaximumHeight(self.MIN_H_COMPACT if compact else 16777215)
        repolish(self)

    # ---- 拖放反馈 ----
    def _set_drag_over(self, on: bool):
        on = bool(on)
        if bool(self.property("dragOver")) == on:
            return
        self.setProperty("dragOver", on)
        repolish(self)

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.setDropAction(Qt.CopyAction)
            event.accept()
            self._set_drag_over(True)
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._set_drag_over(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent):
        self._set_drag_over(False)        # 拖放完成不会再来 dragLeave → 必须在这里复位
        urls = event.mimeData().urls()
        paths = [u.toLocalFile() for u in urls if u.isLocalFile()]
        if paths:
            event.setDropAction(Qt.CopyAction)
            event.accept()
            self.files_dropped.emit(paths)
        else:
            event.ignore()


# =========================================================================
# 后台分析线程
# =========================================================================

class AnalyzeWorker(QThread):
    result_ready = Signal(object, int)
    progress = Signal(int, int, int)

    def __init__(self, files, batch_id=0, parent=None):
        super().__init__(parent)
        self.batch_id = batch_id
        self.files = list(files)
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        total = len(self.files)
        for i, f in enumerate(self.files):
            if self._stop:
                break
            try:
                res = analyze_file(f, cancel=lambda: self._stop)
            except AnalysisCancelled:
                break  # 用户取消：不产出该文件结果
            except Exception as e:  # noqa: BLE001
                res = AnalysisResult(path=f, filename=os.path.basename(f),
                                     error=str(e))
            if self._stop:
                break
            self.result_ready.emit(res, self.batch_id)
            self.progress.emit(self.batch_id, i + 1, total)


# =========================================================================
# 图表窗口（频谱图 + 平均频谱曲线）
# =========================================================================

class ChartWorker(QThread):
    """后台生成音频图表（首次运行会加载 matplotlib，约需数秒）。"""

    chart_ready = Signal(str, str)   # (kind, png_path)
    failed = Signal(str)

    def __init__(self, audio_path, out_dir, display_name, lang="zh", parent=None):
        super().__init__(parent)
        self.audio_path = audio_path
        self.out_dir = out_dir
        self.display_name = display_name
        self.lang = lang
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        try:
            from charts import generate_charts  # 延迟导入（matplotlib 较重）
            generate_charts(
                self.audio_path, self.out_dir, self.display_name,
                on_chart=lambda kind, path: self.chart_ready.emit(kind, path),
                lang=self.lang, cancel=lambda: self._stop)
        except AnalysisCancelled:
            pass
        except Exception as e:  # noqa: BLE001
            _log(f"ChartWorker 失败: {e!r}")
            self.failed.emit(f"{type(e).__name__}: {e}")


class ChartDialog(QDialog):
    """图表详情窗口（非模态）：频谱图 + 平均频谱曲线，可保存为 PNG。

    · 打开后自动在后台生成两张图，边生成边显示；
    · 生成结果写入共享 cache（key = 文件路径 + 修改时间），重复打开秒显示；
    · 引例由主窗口持有（关闭只是隐藏），避免生成线程与销毁竞争。
    """

    def __init__(self, res: AnalysisResult, cache: dict = None, parent=None):
        super().__init__(parent)
        self.res = res
        self._cache = cache if cache is not None else {}
        self._worker = None
        self._paths = {}       # kind -> png 路径
        self._pixmaps = {}     # kind -> 原始尺寸 QPixmap

        self.setWindowTitle(f"{tr('app_title')} · {res.filename}")
        # 初始尺寸按可用屏 clamp（13" 屏可用高约 780–800，840 会超出屏幕底边）
        w, h = 1180, 840
        scr = QApplication.primaryScreen()
        if scr is not None:
            try:
                avail = scr.availableGeometry()
                if avail.width() > 0 and avail.height() > 0:
                    w = min(w, max(640, avail.width() - 80))
                    h = min(h, max(480, avail.height() - 80))
            except Exception:  # noqa: BLE001
                pass
        self.resize(w, h)
        self.setMinimumWidth(640)
        self.setWindowFlags(self.windowFlags() | Qt.WindowMinimizeButtonHint)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 18)
        root.setSpacing(10)

        # 顶部：文件名 + 状态
        head = QHBoxLayout()
        head.setSpacing(12)
        self.title_label = QLabel(res.filename)
        self.title_label.setObjectName("chartTitle")     # 13px / 600（QSS）
        head.addWidget(self.title_label)
        head.addStretch(1)
        self.status_label = QLabel(tr("chart_generating"))
        self.status_label.setObjectName("chartStatus")   # 12px secondary（可带 tone）
        head.addWidget(self.status_label)
        root.addLayout(head)

        # 图区（可滚动）
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.verticalScrollBar().setSingleStep(24)      # 滚轮一格≈一行，不"整块跳"
        self.scroll.horizontalScrollBar().setSingleStep(24)
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(8)

        self.spec_caption = QLabel(tr("chart_spec_caption"))
        self.spec_caption.setObjectName("chartCaption")
        self.spec_label = QLabel(tr("chart_generating"))
        self.spec_label.setAlignment(Qt.AlignCenter)
        self.spec_label.setMinimumHeight(230)
        bl.addWidget(self.spec_caption)
        bl.addWidget(self.spec_label)

        self.curve_caption = QLabel(tr("chart_curve_caption"))
        self.curve_caption.setObjectName("chartCaption")
        self.curve_label = QLabel(tr("chart_generating"))
        self.curve_label.setAlignment(Qt.AlignCenter)
        self.curve_label.setMinimumHeight(230)
        bl.addWidget(self.curve_caption)
        bl.addWidget(self.curve_label)
        bl.addStretch(1)
        self.scroll.setWidget(body)
        root.addWidget(self.scroll, stretch=1)

        # 底部按钮
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.btn_save_spec = QPushButton(tr("chart_save_spec"))
        self.btn_save_spec.setEnabled(False)
        self.btn_save_spec.clicked.connect(lambda: self._save("spectrogram"))
        self.btn_save_curve = QPushButton(tr("chart_save_curve"))
        self.btn_save_curve.setEnabled(False)
        self.btn_save_curve.clicked.connect(lambda: self._save("spectrum"))
        btn_row.addWidget(self.btn_save_spec)
        btn_row.addWidget(self.btn_save_curve)
        btn_row.addStretch(1)
        self.btn_close = QPushButton(tr("chart_close"))
        self.btn_close.clicked.connect(self.close)
        btn_row.addWidget(self.btn_close)
        root.addLayout(btn_row)

        # 非模态查看窗：不要任何"默认动作"（否则回车在图表窗里会弹保存对话框）
        for b in (self.btn_save_spec, self.btn_save_curve, self.btn_close):
            b.setAutoDefault(False)
        style_variant(self.btn_save_spec, "ghost")
        style_variant(self.btn_save_curve, "ghost")
        style_variant(self.btn_close, "secondary")

        self._file_mtime = None
        self._generation_key = None
        self._refresh_pending = False
        self._user_closed = False   # 用户是否已关闭过本窗口（供主窗口 LRU 清理）
        self._start()

    def _set_status(self, text: str, tone: str = ""):
        """图表状态文字（`#chartStatus` + tone，不内联颜色）。"""
        self.status_label.setText(text)
        if self.status_label.property("tone") != (tone or ""):
            self.status_label.setProperty("tone", tone or "")
            repolish(self.status_label)

    def reject(self):
        """Esc / 关闭都走 close()：与点关闭同一路径（closeEvent → _user_closed=True）。"""
        self.close()

    def closeEvent(self, event):
        self._user_closed = True
        super().closeEvent(event)

    def showEvent(self, event):
        self._user_closed = False
        super().showEvent(event)

    def _read_mtime(self):
        return (file_signature(self.res.path), _LANG)

    def _show_stale_source(self):
        self._refresh_pending = False
        self._paths.clear()
        self._pixmaps.clear()
        message = "源文件已更新，请重新分析" if _LANG == "zh" else "Source changed; analyze again"
        self._set_status(message, "warning")
        for label in (self.spec_label, self.curve_label):
            label.setPixmap(QPixmap())
            label.setText(message)
        self.btn_save_spec.setEnabled(False)
        self.btn_save_curve.setEnabled(False)

    def refresh_if_stale(self):
        if self.res.is_stale:
            if self._worker is not None:
                self._worker.stop()
            self._show_stale_source()
            return
        if self._read_mtime() == self._file_mtime:
            return
        if self._worker is not None and self._worker.isRunning():
            self._refresh_pending = True
            self._worker.stop()
        else:
            self._restart()

    def _restart(self):
        """清空旧图并重新开始生成。"""
        self._paths.clear()
        self._pixmaps.clear()
        self.spec_label.setPixmap(QPixmap())  # 清除旧图
        self.curve_label.setPixmap(QPixmap())
        self.spec_label.setText(tr("chart_generating"))
        self.curve_label.setText(tr("chart_generating"))
        self.btn_save_spec.setEnabled(False)
        self.btn_save_curve.setEnabled(False)
        self._set_status(tr("chart_generating"))
        self._start()

    # ---- 生成流程 ----
    def _cache_key(self):
        return (self.res.path, self._read_mtime())

    def _start(self):
        if self._worker is not None and self._worker.isRunning():
            return
        self._generation_key = self._cache_key()
        self._file_mtime = self._read_mtime()
        self._refresh_pending = False
        cached = self._cache.get(self._generation_key)
        if cached and set(cached) == {"spectrogram", "spectrum"} and all(os.path.isfile(p) for p in cached.values()):
            for kind, path in cached.items():
                self._on_chart_ready(kind, path)
            self._set_status(tr("chart_done"), "success")
            return
        owner = self.parent()
        out_dir = owner._chart_tempdir.name
        self._worker = ChartWorker(self.res.path, out_dir, self.res.filename,
                                   lang=_LANG, parent=self)
        self._worker.chart_ready.connect(self._on_chart_ready)
        self._worker.failed.connect(self._on_failed)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.start()

    @Slot()
    def _on_worker_finished(self):
        worker = self._worker
        self._worker = None
        if worker is not None:
            worker.deleteLater()
        owner = self.parent()
        if getattr(owner, "_closing", False):
            return
        if self.res.is_stale:
            self._show_stale_source()
            return
        if self._refresh_pending or self._generation_key != self._cache_key():
            self._restart()

    @Slot(str, str)
    def _on_chart_ready(self, kind, png_path):
        if self.res.is_stale:
            self._show_stale_source()
            return
        if self._generation_key != self._cache_key():
            self._refresh_pending = True
            return
        self._paths[kind] = png_path
        pm = QPixmap(png_path)
        if not pm.isNull():
            self._pixmaps[kind] = pm
            self._rescale()
        if kind == "spectrogram":
            self.btn_save_spec.setEnabled(not pm.isNull())
            self._set_status(tr("chart_step_curve"))
        else:
            self.btn_save_curve.setEnabled(not pm.isNull())
            self._set_status(tr("chart_done"), "success")
            self._cache[self._generation_key] = dict(self._paths)
            while len(self._cache) > 24:
                self._cache.pop(next(iter(self._cache)))

    @Slot(str)
    def _on_failed(self, msg):
        if self._generation_key != self._cache_key():
            return
        self._set_status(tr("chart_gen_failed"), "danger")
        for lb in (self.spec_label, self.curve_label):
            lb.setText("⚠️ " + tr("chart_gen_failed") + msg)

    # ---- 显示（按容器宽度平滑缩放）----
    def _rescale(self):
        target = max(420, self.scroll.viewport().width() - 28)
        for kind, label in (("spectrogram", self.spec_label),
                            ("spectrum", self.curve_label)):
            pm = self._pixmaps.get(kind)
            if pm is None:
                continue
            if pm.width() > target:
                label.setPixmap(pm.scaledToWidth(target, Qt.SmoothTransformation))
            else:
                label.setPixmap(pm)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._rescale()

    # ---- 保存 ----
    def _save(self, kind):
        png = self._paths.get(kind)
        if not png or not os.path.isfile(png):
            return
        is_spec = (kind == "spectrogram")
        stem = os.path.splitext(self.res.filename)[0]
        suffix = "频谱图" if is_spec else "频谱曲线"
        default = os.path.join(os.path.expanduser("~/Desktop"),
                               f"{stem}_{suffix}.png")
        fn, _ = QFileDialog.getSaveFileName(
            self, tr("chart_save_spec") if is_spec else tr("chart_save_curve"),
            default, "PNG 图片 (*.png)")
        if not fn:
            return
        try:
            import shutil
            shutil.copyfile(png, fn)
            self._set_status(tr("chart_saved_to") + fn, "success")
        except OSError as e:
            self._set_status(f"⚠️ {e}", "danger")


# =========================================================================
# 表格整行 hover（UX-20）
# =========================================================================

class _RowHoverDelegate(QStyledItemDelegate):
    """整行 hover 底色（与「整行选中」语言一致）。

    · 只在未选中行铺 `hover` 底色，再交给 super().paint 画文本 / QSS 行线；
    · 颜色每次从 `_CURRENT` 取（不缓存）→ 主题切换后自动跟随；
    · 回退方案：删掉这个 delegate 并恢复 QSS `::item:hover`（二者只能开一个）。
    """

    def __init__(self, owner):
        super().__init__(owner.table)
        self._owner = owner          # MainWindow（_hover_row 挂在窗口上）

    def paint(self, painter, option, index):
        hover_row = getattr(self._owner, "_hover_row", -1)
        if hover_row == index.row() and not (option.state & QStyle.State_Selected):
            painter.fillRect(option.rect, QColor(_CURRENT["hover"]))
        super().paint(painter, option, index)


# =========================================================================
# 主窗口
# =========================================================================

class MainWindow(QMainWindow):
    def __init__(self, config: AppConfig, data_dir: str = ""):
        super().__init__()
        self.config = config
        # 数据目录（自动化测试可传入独立目录实现隔离；默认为用户的实际数据目录）
        self._data_dir = data_dir or self._default_data_dir()
        self._worker = None
        self._pending_files = []
        self._stop_requested = False
        self._batch_id = 0         # 任务批次代际：作废旧批次的残留信号
        self._closing = False
        self._chart_tempdir = tempfile.TemporaryDirectory(prefix="audioanalysis-charts-")
        self._really_quit = False  # 仅 Dock 右键退出 / Cmd+Q 时为 True
        self._results = []         # 数据源（持久化到磁盘）
        self._selection_mode = False  # 多选模式

        # 播放器（QtMultimedia）
        self._player = None
        self._audio_output = None
        self._player_source_path = ""   # 当前装载到播放器的文件路径
        self._seeking = False           # 进度条拖动中
        self._was_playing_before_seek = False

        # 图表窗口（双击记录打开）
        self._chart_cache = {}          # (path, mtime) -> {kind: png 路径}
        self._chart_dialogs = {}        # path -> ChartDialog（关闭仅隐藏，复用）

        self.setWindowTitle(tr("app_title"))
        # 交互状态：键盘焦点来源（UX-27）/ 表格整行 hover 行号（UX-20）/ 缺 ffmpeg
        self._kb_focus = False
        self._hover_row = -1
        self._ffmpeg_missing = False

        self._apply_initial_size()
        self._build_ui()
        self._setup_player()

        # 「跟随系统」用定时器轮询检测，避免 changeEvent 事件重入导致的崩溃
        self._theme_timer = QTimer(self)
        self._theme_timer.timeout.connect(self._poll_system_theme)
        self._theme_timer.start(2000)  # 每 2 秒检测一次

        # 恢复上次记录（除非用户设置「启动时清空」）
        if self.config.get(AppConfig.KEY_CLEAR_ON_START):
            self._results = []
            self._save_results()
        else:
            self._load_results()
        self._render_all()

        # 恢复曲库（曲库独立持久化，不受「启动时清空」影响）
        self._load_library()

        self.retranslate()
        # 缺 ffmpeg 的警告必须在 retranslate() 之后检查：否则会被"就绪"覆盖，用户永远看不到
        self._check_ffmpeg()

        # 启动 10 秒后自动检查更新（每天最多一次，可在设置里关闭）
        self._update_check_worker = None
        QTimer.singleShot(10000, self._auto_check_update)

    def _apply_initial_size(self):
        """默认 1380×760；可用屏更小时按 −80 clamp；最小 960×580（再小工具栏挤不下）。"""
        w, h = 1380, 760
        scr = QApplication.primaryScreen()
        if scr is not None:
            try:
                avail = scr.availableGeometry()
                if avail.width() > 0 and avail.height() > 0:
                    w = min(w, max(960, avail.width() - 80))
                    h = min(h, max(580, avail.height() - 80))
            except Exception:  # noqa: BLE001
                pass
        self.setMinimumSize(960, 580)
        self.resize(w, h)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        # 顶部栏（44px 高，底边 1px 发丝线）：曲库开关 + 品牌标记 + 标题
        top_bar_frame = QFrame()
        top_bar_frame.setObjectName("topBar")
        top_bar_frame.setFixedHeight(44)
        top_bar = QHBoxLayout(top_bar_frame)
        top_bar.setContentsMargins(0, 7, 0, 8)
        top_bar.setSpacing(10)

        self.btn_library = QPushButton(tr("btn_library"))
        self.btn_library.setCheckable(True)
        self.btn_library.setChecked(True)
        style_variant(self.btn_library, "ghost")
        self.btn_library.clicked.connect(self.toggle_library)

        self.brand_mark = QLabel()
        self.brand_mark.setObjectName("brandMark")
        self.brand_mark.setFixedSize(22, 22)
        self.brand_mark.setAlignment(Qt.AlignCenter)
        self.brand_mark.setAccessibleName("")

        self.title_label = QLabel(tr("main_title"))
        self.title_label.setObjectName("title")

        top_bar.addWidget(self.btn_library, 0, Qt.AlignVCenter)
        top_bar.addWidget(self.brand_mark, 0, Qt.AlignVCenter)
        top_bar.addWidget(self.title_label, 0, Qt.AlignVCenter)
        top_bar.addStretch(1)
        root.addWidget(top_bar_frame)

        # 分割器：左侧曲库 + 右侧分析
        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setHandleWidth(8)            # 默认 4px，几乎抓不到
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setOpaqueResize(True)

        # 左侧曲库边栏
        self.library_panel = LibraryPanel()
        self.library_panel.activate_requested.connect(self.analyze_from_library)
        self.library_panel.data_changed.connect(self._save_library)

        # 右侧分析面板（最小宽 560：11 列还能扫读 + 工具栏不换行）
        self.analysis_panel = QWidget()
        self.analysis_panel.setObjectName("analysisPanel")
        self.analysis_panel.setMinimumWidth(560)
        analysis = QVBoxLayout(self.analysis_panel)
        analysis.setContentsMargins(0, 0, 0, 0)
        analysis.setSpacing(12)

        self.drop_zone = DropZone()
        self.drop_zone.files_dropped.connect(self.add_files)
        analysis.addWidget(self.drop_zone)

        # 按钮行（一套四变体：primary / secondary / ghost / danger）
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        self.btn_open = QPushButton(tr("btn_open"))
        style_variant(self.btn_open, "primary")      # 全窗口唯一实心强调按钮
        self.btn_open.setShortcut(QKeySequence.Open)  # ⌘O
        self.btn_open.clicked.connect(self.open_dialog)
        self.btn_clear = QPushButton(tr("btn_clear"))
        style_variant(self.btn_clear, "ghost")
        self.btn_clear.clicked.connect(self.clear_all)
        self.btn_stop = QPushButton(tr("btn_stop"))
        style_variant(self.btn_stop, "danger")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop_analysis)
        self.btn_select = QPushButton(tr("btn_select"))
        self.btn_select.setCheckable(True)
        style_variant(self.btn_select, "ghost")
        self.btn_select.clicked.connect(self.toggle_selection_mode)
        self.btn_delete = QPushButton(tr("btn_delete_selected"))
        style_variant(self.btn_delete, "danger")
        self.btn_delete.setEnabled(False)
        self.btn_delete.clicked.connect(self.delete_selected)
        self.btn_export_csv = QPushButton(tr("btn_export_csv"))
        self.btn_export_csv.clicked.connect(lambda: self.export_results("csv"))
        self.btn_export_json = QPushButton(tr("btn_export_json"))
        self.btn_export_json.clicked.connect(lambda: self.export_results("json"))
        self.btn_export_csv.setEnabled(False)
        self.btn_export_json.setEnabled(False)
        self.btn_settings = QPushButton(tr("btn_settings"))
        style_variant(self.btn_settings, "ghost")
        self.btn_settings.setShortcut(QKeySequence("Ctrl+,"))  # macOS 上即 ⌘,
        self.btn_settings.clicked.connect(lambda: self.open_settings())

        btn_row.addWidget(self.btn_open)
        btn_row.addWidget(self.btn_clear)
        btn_row.addWidget(self.btn_stop)
        btn_row.addWidget(self._toolbar_sep(), 0, Qt.AlignVCenter)
        btn_row.addWidget(self.btn_select)
        btn_row.addWidget(self.btn_delete)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_export_csv)
        btn_row.addWidget(self.btn_export_json)
        btn_row.addWidget(self._toolbar_sep(), 0, Qt.AlignVCenter)
        btn_row.addWidget(self.btn_settings)
        analysis.addLayout(btn_row)

        # 结果表（11 列：文件信息 / 响度指标 / 双口径质心 / 削波 / BPM）
        self.table = QTableWidget(0, 11)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(False)     # 去斑马纹
        self.table.setShowGrid(False)                 # 去网格线（靠 1px 行线 + hover 辨行）
        self.table.setWordWrap(False)
        self.table.setCornerButtonEnabled(False)      # 右下角别冒出小方钮
        self.table.setTabKeyNavigation(False)         # Tab = 离开表格（不在单元格间跳）
        # 像素级滚动（默认 ScrollPerItem 一格一格跳，是"生硬"的主因）
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setMouseTracking(True)
        self.table.viewport().setMouseTracking(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(30)   # 行高 30
        self.table.verticalHeader().setMinimumSectionSize(28)

        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setFixedHeight(32)                     # 表头高 32
        header.setHighlightSections(False)            # 选列时表头不跳变
        header.setSectionsClickable(False)            # 无排序逻辑 → 不装成可点
        header.setSortIndicatorShown(False)
        header.setMinimumSectionSize(56)              # 列宽别拖成 0
        header.setTextElideMode(Qt.ElideRight)        # 英文表头过长时优雅省略，不硬裁
        header.setDefaultAlignment(Qt.AlignRight | Qt.AlignVCenter)
        # 列宽预算（数据优先；详见 _COLUMN_WIDTHS）：文件名列独占剩余空间（Stretch），
        # 其余列取「表头与数值都不截断」的宽度 —— 默认 1380 窗下文件名 zh 约 142px / en 约 134px
        # （1440 窗约 202 / 194px）；削波详情列固定 112px，不再与文件名平分剩余空间。
        # 列宽按语言在 _apply_column_headers() 里下发（en 第 8 列削波 72→120，其它列也各有差异）。
        header.setSectionResizeMode(0, QHeaderView.Stretch)   # 文件名独占剩余宽度
        # 列头 + 对齐 + 列宽（_widths_for_lang）+ 列头 tooltip；语言切换时复用
        self._apply_column_headers()

        # 整行 hover 用 delegate（P1；QSS 不再写 ::item:hover，避免单格/整行两层叠色）
        self.table.setItemDelegate(_RowHoverDelegate(self))
        self.table.viewport().installEventFilter(self)
        self.table.installEventFilter(self)

        # 双击任意记录 → 打开频谱图表窗口
        self.table.setToolTip(tr("tip_table_dblclick"))
        self.table.cellDoubleClicked.connect(self.open_charts_for_row)

        # 表格卡片：圆角 12 + 1px 描边（QTableWidget 自己写 border-radius 时 viewport 会露出方角）
        self.table_card = QFrame()
        self.table_card.setObjectName("tableCard")
        card_layout = QVBoxLayout(self.table_card)
        card_layout.setContentsMargins(1, 1, 1, 1)
        card_layout.setSpacing(0)
        card_layout.addWidget(self.table)
        analysis.addWidget(self.table_card, stretch=1)

        # 底部状态行（6px 胶囊进度条 + 右对齐状态文字）
        bottom = QHBoxLayout()
        bottom.setSpacing(12)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)   # 百分比信息由状态文案承担（分析中… d/N）
        self.progress.setValue(0)
        self.progress.setMaximum(100)
        self.status = QLabel(tr("status_ready"))
        self.status.setObjectName("status")
        self.status.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.status.setMinimumWidth(180)      # 短文案时进度条宽度不抖
        self.status.setMaximumWidth(420)      # 长路径不再撑大窗口最小宽（全文进 tooltip）
        self.status.setToolTip(tr("status_ready"))
        bottom.addWidget(self.progress, stretch=1)
        bottom.addWidget(self.status)
        analysis.addLayout(bottom)

        # 底部播放控制条：播放/暂停（34px 圆钮）+ 当前曲目 + 可拖拽进度条 + 时间
        player_bar = QHBoxLayout()
        player_bar.setSpacing(10)

        self.btn_play = QPushButton()
        self.btn_play.setObjectName("btnPlay")
        self.btn_play.setFixedSize(34, 34)
        self.btn_play.setIconSize(QSize(12, 12))
        self.btn_play.setToolTip(tr("tip_play"))
        self.btn_play.clicked.connect(self.play_selected)
        self.btn_pause = QPushButton()
        self.btn_pause.setObjectName("btnPause")
        self.btn_pause.setFixedSize(34, 34)
        self.btn_pause.setIconSize(QSize(12, 12))
        self.btn_pause.setToolTip(tr("tip_pause"))
        self.btn_pause.clicked.connect(self.pause_playback)
        player_bar.addWidget(self.btn_play)
        player_bar.addWidget(self.btn_pause)

        self.now_playing_label = QLabel("")
        self.now_playing_label.setObjectName("nowPlaying")
        self.now_playing_label.setMinimumWidth(110)
        player_bar.addWidget(self.now_playing_label)

        self.seek_slider = SeekBar()
        self.seek_slider.setToolTip(tr("seek_tip"))
        self.seek_slider.setRange(0, 0)
        self.seek_slider.setEnabled(False)  # 未装载音频时不可拖动
        self.seek_slider.seekStarted.connect(self._on_seek_started)
        self.seek_slider.seekFinished.connect(self._on_seek_finished)
        self.seek_slider.valueChanged.connect(self._on_seek_value_changed)
        player_bar.addWidget(self.seek_slider, stretch=1)

        self.time_label = QLabel("00:00 / 00:00")
        self.time_label.setObjectName("timeLabel")
        self.time_label.setFont(mono_font(12))      # 时间码等宽（数字不跳动）
        self.time_label.setMinimumWidth(105)
        self.time_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        player_bar.addWidget(self.time_label)
        analysis.addLayout(player_bar)

        self.splitter.addWidget(self.library_panel)
        self.splitter.addWidget(self.analysis_panel)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setCollapsible(0, False)
        self.splitter.setCollapsible(1, False)      # 分析区不能被拖成 0 宽（默认 True！）
        self.splitter.setSizes([244, 916])
        root.addWidget(self.splitter, stretch=1)

        # 显式 Tab 顺序（不依赖控件创建顺序）
        tab_chain = (
            (self.btn_library, self.library_panel.search_box),
            (self.library_panel.search_box, self.library_panel.btn_add),
            (self.library_panel.btn_add, self.library_panel.btn_multi),
            (self.library_panel.btn_multi, self.library_panel.btn_delete),
            (self.library_panel.btn_delete, self.library_panel.list_widget),
            (self.library_panel.list_widget, self.btn_open),
            (self.btn_open, self.btn_clear),
            (self.btn_clear, self.btn_stop),
            (self.btn_stop, self.btn_select),
            (self.btn_select, self.btn_delete),
            (self.btn_delete, self.btn_export_csv),
            (self.btn_export_csv, self.btn_export_json),
            (self.btn_export_json, self.btn_settings),
            (self.btn_settings, self.table),
            (self.table, self.btn_play),
            (self.btn_play, self.btn_pause),
            (self.btn_pause, self.seek_slider),
            (self.seek_slider, self.btn_library),
        )
        for first, second in tab_chain:
            QWidget.setTabOrder(first, second)

        # 自绘图标（按当前主题 token 生成）
        self.refresh_theme_assets()

    @staticmethod
    def _toolbar_sep() -> QFrame:
        """工具栏 1px 竖线分隔。"""
        sep = QFrame()
        sep.setObjectName("toolbarSep")
        sep.setFixedSize(1, 16)
        return sep

    # ------------------------------------------------------- 曲库
    def toggle_library(self):
        show = self.btn_library.isChecked()
        if not show:
            fw = QApplication.focusWidget()
            if fw is not None and self.library_panel.isAncestorOf(fw):
                # 面板隐藏后焦点不能掉进隐藏控件 → 交还给开关按钮
                self.btn_library.setFocus(Qt.TabFocusReason)
        self.library_panel.setVisible(show)

    def _apply_column_headers(self):
        """（重新）应用结果表列头、列宽与列头说明（随当前语言）。

        列宽也在这里按 `_LANG` 下发：en 的削波列比 zh 宽（英文文案更长）→
        `set_language()` + `retranslate()` 后会自动跟着换。
        """
        self.table.setHorizontalHeaderLabels([
            tr("col_filename"), tr("col_duration"), tr("col_channels"),
            tr("col_lufs"), tr("col_lra"), tr("col_true_peak"),
            tr("col_centroid_mag"), tr("col_centroid_pow"),
            tr("col_clip"), tr("col_clip_detail"), tr("col_bpm"),
        ])
        # 列宽随语言（第 0 列是 Stretch，占位值不生效；第 9 列固定 112）
        for col, width in enumerate(_widths_for_lang(_LANG)):
            self.table.setColumnWidth(col, width)
        # 表头与数据对齐一致：文件名左、声道/采样率与削波居中、其余右
        for col in range(self.table.columnCount()):
            hdr_item = self.table.horizontalHeaderItem(col)
            if hdr_item is None:
                continue
            if col == 0:
                align = Qt.AlignLeft | Qt.AlignVCenter
            elif col in (2, 8):
                align = Qt.AlignCenter
            else:
                align = Qt.AlignRight | Qt.AlignVCenter
            hdr_item.setTextAlignment(align)
        # 表头提示：11 列全覆盖（英文缩写列 "Centroid Mag."/"Clip Location" 靠 tooltip 给全称）
        for idx, tip_key in enumerate(_HEADER_TIP_KEYS):
            hdr_item = self.table.horizontalHeaderItem(idx)
            if hdr_item:
                hdr_item.setToolTip(tr(tip_key))

    # ------------------------------------------------- 主题刷新 / 状态 / 视图
    def refresh_theme_assets(self):
        """按当前主题 token 重生成所有自绘图标（播放/暂停/品牌/空态/搜索）。"""
        t = _CURRENT
        dpr = self.devicePixelRatioF()

        def icon(kind: str, size: int, color: str) -> QIcon:
            ic = QIcon()
            pm = glyph_pixmap(kind, size, size, color, dpr)
            ic.addPixmap(pm, QIcon.Mode.Normal, QIcon.State.Off)
            ic.addPixmap(pm, QIcon.Mode.Active, QIcon.State.Off)
            ic.addPixmap(glyph_pixmap(kind, size, size, t["text_disabled"], dpr),
                         QIcon.Mode.Disabled, QIcon.State.Off)
            return ic

        self.btn_play.setIcon(icon("play", 12, t["text_inverse"]))
        self.btn_pause.setIcon(icon("pause", 12, t["text_primary"]))
        self.brand_mark.setPixmap(
            glyph_pixmap("brand", 22, 22, t["accent_text"], dpr))
        self.drop_zone.refresh_assets()
        self.library_panel.refresh_assets()
        self.seek_slider.update()

    def _set_status(self, text: str, tone: str = ""):
        """状态文案 + tone（""/"success"/"warning"/"danger"）；上色由 QSS 负责。

        必须走这个出口：内联 setStyleSheet 切主题后不会跟随（死色）。
        """
        self.status.setText(text)
        self.status.setToolTip(text)
        tone = tone or ""
        if self.status.property("tone") != tone:
            self.status.setProperty("tone", tone)
            repolish(self.status)

    def _refresh_idle_status(self):
        """只负责"空闲态"文案：分析进行中不覆盖进度；缺 ffmpeg 的警告按当前语言重刷。"""
        if self._worker is not None:
            return
        if self._ffmpeg_missing:
            self._set_status(tr("status_ffmpeg_missing"), "danger")
            return
        self._set_status(tr("status_ready"), "")

    def refresh_theme(self):
        """主题切换（设置保存 / 跟随系统）后的统一刷新入口。"""
        self._render_all(preserve_view=True)   # 表格内联色（danger/warning/tertiary）跟着换
        self.refresh_theme_assets()            # 图标按新主题色重生成
        repolish(self.status)
        repolish(self.table_card)

    def _update_dropzone_state(self):
        """有结果时把 DropZone 压成 56px 紧凑横条（只在 0↔1 行的边沿切换）。"""
        self.drop_zone.set_compact(self.table.rowCount() > 0)

    def _set_hover_row(self, row: int):
        """表格整行 hover（delegate 读这个行号）。"""
        row = int(row)
        if row == self._hover_row:
            return
        self._hover_row = row
        self.table.viewport().update()

    def _set_table_key_focus(self, on: bool):
        """键盘焦点进入表格时给卡片加 1px 青色外环。"""
        on = bool(on)
        if bool(self.table_card.property("keyFocus")) == on:
            return
        self.table_card.setProperty("keyFocus", on)
        repolish(self.table_card)

    def retranslate(self):
        """切换语言后重新应用所有界面文本。"""
        self.setWindowTitle(tr("app_title"))
        self.btn_library.setText(tr("btn_library"))
        self.title_label.setText(tr("main_title"))
        self.btn_open.setText(tr("btn_open"))
        self.btn_clear.setText(tr("btn_clear"))
        self.btn_stop.setText(tr("btn_stop"))
        self.btn_select.setText(tr("btn_select"))
        self.btn_delete.setText(tr("btn_delete_selected"))
        self.btn_export_csv.setText(tr("btn_export_csv"))
        self.btn_export_json.setText(tr("btn_export_json"))
        self.btn_settings.setText(tr("btn_settings"))
        if _PLAYER_AVAILABLE:
            self.btn_play.setToolTip(tr("tip_play"))
            self.btn_pause.setToolTip(tr("tip_pause"))
            self.seek_slider.setToolTip(tr("seek_tip"))
        # 读屏可达名称（否则 VoiceOver 只念"按钮"）
        self.btn_play.setAccessibleName(tr("btn_play"))
        self.btn_play.setAccessibleDescription(tr("tip_play"))
        self.btn_pause.setAccessibleName(tr("btn_pause"))
        self.btn_pause.setAccessibleDescription(tr("tip_pause"))
        self.seek_slider.setAccessibleName(tr("seek_tip"))
        self.drop_zone.setAccessibleName(tr("drop_title"))
        self.table.setToolTip(tr("tip_table_dblclick"))
        self._apply_column_headers()   # 表头随语言更新
        self.drop_zone.retranslate()
        self.library_panel.retranslate()
        self._render_all(preserve_view=True)  # 重新渲染表格（削波状态文本随语言更新）
        self._refresh_idle_status()

    def analyze_from_library(self, path: str):
        """双击曲库条目 → 加入右侧分析队列开始分析。"""
        if self._closing:
            return
        if not os.path.isfile(path):
            self._set_status(tr("status_file_missing") + path, "danger")
            return
        self._pending_files.append(path)
        self._start_worker()

    @staticmethod
    def _default_data_dir() -> str:
        return _app_data_dir()

    def _library_file(self) -> str:
        return os.path.join(self._data_dir, "library.json")

    def _save_library(self):
        try:
            path = self._library_file()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            data = [it.to_dict() for it in self.library_panel.get_items()]
            # 原子写：先写临时文件再替换，避免中途中断导致半写损坏
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        except Exception as e:  # noqa: BLE001
            _log(f"_save_library 失败: {e!r}")

    def _load_library(self):
        try:
            path = self._library_file()
            if not os.path.exists(path):
                return
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            items = [LibraryItem.from_dict(d) for d in data]
            self.library_panel.set_items(items)
        except Exception as e:  # noqa: BLE001
            _log(f"_load_library 失败: {e!r}")

    # ------------------------------------------------------- 主题/系统跟随
    def _poll_system_theme(self):
        """定时检测系统主题变化（仅在「跟随系统」时生效）。"""
        if self.config.get(AppConfig.KEY_THEME) == THEME_AUTO:
            resolved = resolve_theme(THEME_AUTO)
            if resolved != _theme_state["last"]:
                _log(f"_poll_system_theme: 检测到变化 {_theme_state['last']} -> {resolved}")
                apply_theme(QApplication.instance(), resolved)
                self.refresh_theme()   # 表格内联色 / 图标 / 状态色跟着系统主题走

    def open_settings(self, update_info=None):
        _log("open_settings: 打开设置对话框")
        old_lang = _LANG
        dlg = SettingsDialog(self.config, self)
        if update_info is not None:
            dlg.begin_update_download(update_info)
        _log("open_settings: 进入 exec")
        if dlg.exec() == QDialog.Accepted:
            _log("open_settings: exec 返回 Accepted")
            theme = resolve_theme(self.config.get(AppConfig.KEY_THEME))
            _log(f"open_settings: resolve_theme={theme}，即将 apply_theme")
            apply_theme(QApplication.instance(), theme)
            # 语言切换
            new_lang = self.config.get(AppConfig.KEY_LANGUAGE)
            if new_lang != old_lang:
                _log(f"open_settings: 语言切换 {old_lang} -> {new_lang}")
                set_language(new_lang)
                self.retranslate()
            # 显示相关设置（响度目标 / 真峰值阈值）与主题变化后，统一刷新已有记录
            self.refresh_theme()
            _log("open_settings: apply_theme 完成")
        else:
            _log("open_settings: exec 返回非 Accepted")

    # ------------------------------------------------------- 自动检查更新
    def _auto_check_update(self):
        """启动 10 秒后调用；一天最多自动查一次，可在设置里关闭。"""
        if self._closing:
            return
        if not self.config.get(AppConfig.KEY_AUTO_CHECK_UPDATE):
            return
        import time
        last = float(self.config.get(AppConfig.KEY_UPDATE_LAST_CHECK) or 0)
        if time.time() - last < 24 * 3600:
            return
        if self._update_check_worker is not None:
            return
        self.config.set(AppConfig.KEY_UPDATE_LAST_CHECK, time.time())
        self._update_check_worker = updater.UpdateCheckWorker(self)
        self._update_check_worker.checked.connect(self._on_auto_checked)
        self._update_check_worker.start()

    def _on_auto_checked(self, info, err, detail):
        self._update_check_worker = None
        if err or info is None:
            _log(f"自动检查更新失败: {err} {detail}")
            return
        if not updater.is_newer(info.version, APP_VERSION):
            return
        if not getattr(info, "asset_url", ""):
            _log(f"新版本 {info.version} 无本平台安装包，跳过自动提示")
            return
        skipped = str(self.config.get(AppConfig.KEY_UPDATE_SKIPPED) or "")
        if skipped == info.version:
            return
        _log(f"自动检查发现新版本 {info.version}（当前 {APP_VERSION}）")
        box = QMessageBox(self)
        box.setWindowTitle(tr("update_prompt_title"))
        box.setText(tr("update_prompt_body", new=info.version, cur=APP_VERSION))
        box.setIcon(QMessageBox.Information)
        btn_dl = box.addButton(tr("btn_download_install"), QMessageBox.AcceptRole)
        btn_dl.setObjectName("dlgPrimary")   # 主按钮上强调色
        repolish(btn_dl)
        box.addButton(tr("btn_later"), QMessageBox.RejectRole)
        btn_skip = box.addButton(tr("btn_skip_version"), QMessageBox.ActionRole)
        btn_notes = box.addButton(tr("btn_view_release"), QMessageBox.ActionRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_dl:
            self.open_settings(info)
        elif clicked is btn_skip:
            self.config.set(AppConfig.KEY_UPDATE_SKIPPED, info.version)
            _log(f"已跳过版本 {info.version}")
        elif clicked is btn_notes:
            QDesktopServices.openUrl(QUrl(info.page_url))

    # ------------------------------------------------- 关闭窗口 vs 退出
    def closeEvent(self, event):
        """macOS：点红叉只隐藏窗口（保留记录与 Dock 图标），不退出；
        Windows：关闭窗口即正常退出（符合平台习惯）。"""
        if self._really_quit or IS_WIN:
            _log("closeEvent: 真正退出")
            event.accept()
            return
        _log("closeEvent: 隐藏窗口（保留记录，Dock 图标仍在）")
        self._stop_playback()
        event.ignore()
        self.hide()

    def shutdown(self):
        """All quit paths cancel and join workers before Qt destroys their parents."""
        if self._closing:
            return
        self._closing = self._really_quit = True
        self._pending_files = []
        self._batch_id += 1
        self._theme_timer.stop()
        self._stop_playback()
        workers = ([self._worker] if self._worker is not None else [])
        workers.extend(dlg._worker for dlg in self._chart_dialogs.values()
                       if dlg._worker is not None)
        for worker in workers:
            worker.stop()
        for worker in workers:
            worker.wait()  # No nested event loop while QObject parents are being shut down.
        # 更新相关线程：设置对话框内的下载/校验线程 + 主窗口自动检查线程
        for dlg in self.findChildren(SettingsDialog):
            dlg.cancel_workers()
        if self._update_check_worker is not None:
            self._update_check_worker.wait(3000)
            self._update_check_worker = None
        self._chart_tempdir.cleanup()

    def quit_app(self):
        self.shutdown()
        QApplication.instance().quit()

    # ----------------------------------------------------------------- 任务
    @Slot(list)
    def add_files(self, paths):
        if self._closing:
            return
        files = collect_audio_files(paths)
        if not files:
            self._set_status(tr("status_no_audio"), "warning")
            return
        # 若开启「自动加入曲库」，同时把这些文件加入曲库
        if self.config.get(AppConfig.KEY_AUTO_ADD_LIBRARY):
            self.library_panel.add_paths(files)
        # 若设置为不追加，则清空旧结果再分析（同时作废旧批次的残留信号）
        if not self.config.get(AppConfig.KEY_APPEND_ON_DROP):
            if self._worker is not None:
                self._worker.stop()
            self._stop_playback()
            self._batch_id += 1
            self._pending_files = []
            self._results = []
            self.table.setRowCount(0)
            self._hover_row = -1
            self._update_dropzone_state()
            self._save_results()
        self._pending_files.extend(files)
        self._start_worker()

    def open_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "选择音频文件", "", MEDIA_FILE_FILTER)
        if files:
            self.add_files(files)

    def _start_worker(self):
        # 注意：不能只判断 isRunning()——worker 线程可能已结束、但其
        # result/finished 信号仍在事件队列中未处理。此时若直接启动新 worker，
        # 旧 worker 排队的“最后一批结果”会因代际过期被丢弃（快速连续导入丢文件）。
        # 因此只要引用还在（= 其 finished 信号尚未处理完），就等待接力。
        if self._closing or self._worker is not None:
            return
        if not self._pending_files:
            return

        batch = self._pending_files
        self._pending_files = []
        self._batch_id += 1              # 新一批任务的代际
        wid = self._batch_id
        self._stop_requested = False

        # 只在「空闲 → 分析中」这一刻把进度条归零；分析中接力追加不归零
        first_batch = not self.btn_stop.isEnabled()
        self.btn_stop.setEnabled(True)
        self.btn_open.setEnabled(False)
        if first_batch:
            self.progress.setValue(0)
        self._set_status(tr("status_analyzing"), "")

        self._worker = AnalyzeWorker(batch, batch_id=wid, parent=self)
        self._worker.result_ready.connect(self._on_result)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.start()

    @Slot(object, int)
    def _on_result(self, res: AnalysisResult, wid: int):
        if wid != self._batch_id:
            return  # 过期批次的结果（已被清空 / 已被新任务替换）：丢弃
        # 贴底才跟随：用户往上翻看历史时不要把他拽回底部
        vsb = self.table.verticalScrollBar()
        follow = vsb.value() >= vsb.maximum() - 4
        self._results.append(res)
        self._render_row(res)
        if follow:
            self.table.scrollToBottom()
        self._save_results()
        self._update_buttons()
        self._update_dropzone_state()

    @Slot(int, int, int)
    def _on_progress(self, wid: int, done: int, total: int):
        if wid != self._batch_id:
            return
        if total:
            self.progress.setValue(int(done / total * 100))
            self._set_status(tr("status_progress", done=done, total=total), "")

    @Slot()
    def _on_worker_finished(self):
        worker = self.sender()
        if worker is not self._worker:
            return
        self._worker = None
        wid = worker.batch_id
        worker.deleteLater()
        if self._closing:
            return
        if self._pending_files:
            self._start_worker()
            return
        self.btn_stop.setEnabled(False)
        self.btn_open.setEnabled(True)
        if self._stop_requested:
            self._stop_requested = False
            self._set_status(tr("status_stopped", n=len(self._results)), "warning")
        elif wid == self._batch_id:
            self.progress.setValue(100)
            self._set_status(tr("status_done", n=len(self._results)), "success")
        self._update_buttons()
        self._update_dropzone_state()

    def stop_analysis(self):
        self._batch_id += 1
        self._stop_requested = True
        self._pending_files = []   # 停止 = 同时取消尚未开始的文件（立即生效）
        if self._worker is not None:
            self._worker.stop()
            self._set_status(tr("status_stopping"), "")

    def clear_all(self):
        self._batch_id += 1        # 作废正在跑批次的全部信号（结果不会再冒出来）
        self._stop_requested = False
        if self._worker is not None and self._worker.isRunning():
            self._worker.stop()
        self._stop_playback()
        self._results = []
        self.table.setRowCount(0)
        self._hover_row = -1
        self._pending_files = []
        self.progress.setValue(0)
        self._set_status(tr("status_cleared"), "")
        self._save_results()
        self.btn_open.setEnabled(self._worker is None)
        self.btn_stop.setEnabled(self._worker is not None)
        self._update_buttons()
        self._update_dropzone_state()

    # ----------------------------------------------------------------- 播放
    def _setup_player(self):
        """初始化 QtMultimedia 播放器。"""
        if not _PLAYER_AVAILABLE:
            self.btn_play.setEnabled(False)
            self.btn_pause.setEnabled(False)
            self.btn_play.setToolTip(tr("status_player_unavailable"))
            self.btn_pause.setToolTip(tr("status_player_unavailable"))
            _log("_setup_player: QtMultimedia 不可用，播放功能已禁用")
            return
        self._audio_output = QAudioOutput(self)
        self._audio_output.setVolume(1.0)  # 试听保持原始响度，便于评测
        self._player = QMediaPlayer(self)
        self._player.setAudioOutput(self._audio_output)
        self._player.playbackStateChanged.connect(self._on_playback_state_changed)
        self._player.errorOccurred.connect(self._on_playback_error)
        self._player.positionChanged.connect(self._on_position_changed)
        self._player.durationChanged.connect(self._on_duration_changed)
        _log("_setup_player: 播放器初始化完成")

    def _selected_result(self):
        """返回当前选中行对应的 AnalysisResult（无选中返回 None）。"""
        row = self.table.currentRow()
        if row < 0 or row >= self.table.rowCount():
            return None
        item = self.table.item(row, 0)
        if item is None:
            return None
        res = item.data(Qt.UserRole)
        return res if isinstance(res, AnalysisResult) else None

    def play_selected(self):
        """「播放」按钮：播放 / 继续播放当前选中的音频。"""
        self._start_or_resume()

    def pause_playback(self):
        """「暂停」按钮：暂停当前播放。"""
        if self._player is None:
            return
        if self._player.playbackState() == QMediaPlayer.PlayingState:
            self._player.pause()

    def toggle_playback(self):
        """空格键：播放 / 暂停切换。"""
        if self._player is None:
            self._set_status(tr("status_player_unavailable"), "warning")
            return
        if self._player.playbackState() == QMediaPlayer.PlayingState:
            self._player.pause()
        else:
            self._start_or_resume()

    def _start_or_resume(self):
        """播放或继续。

        规则（与常规播放器一致）：
          · 已在播放同一文件 → 不重复操作
          · 同一文件处于暂停/停止（含拖动定位后）→ 从当前位置继续
          · 已播放到结尾 → 从头重播
          · 换文件 → 装载新文件从头播放
        """
        if self._player is None:
            self._set_status(tr("status_player_unavailable"), "warning")
            return
        res = self._selected_result()
        if res is None:
            self._set_status(tr("status_need_select"), "")
            return
        if not os.path.isfile(res.path):
            self._set_status(tr("status_file_missing") + res.path, "danger")
            return

        if res.is_stale:
            self._set_status(tr("stale_need_reanalyze_play"), "warning")
            return
        state = self._player.playbackState()
        same_file = (res.path == self._player_source_path)
        if same_file:
            if state == QMediaPlayer.PlayingState:
                return  # 已在播放
            if state == QMediaPlayer.StoppedState:
                # 播放到结尾后再次触发 → 从头重播（其余停止场景保持当前位置）
                dur = self._player.duration()
                pos = self._player.position()
                if dur > 0 and pos >= dur - 250:
                    self._player.setPosition(0)
            self._player.play()  # 暂停 / 停止 → 从当前位置继续
            return

        # 不同文件：装载并从头播放（重置进度显示，并带入该文件的削波位置标记）
        self._player_source_path = res.path
        self._reset_seek_ui()
        self.seek_slider.set_marks([cr.start * 1000.0 for cr in res.clip_ranges])
        self._player.setSource(QUrl.fromLocalFile(res.path))
        self._player.play()

    def _stop_playback(self):
        """停止播放并清空播放状态显示。"""
        if self._player is not None:
            self._player.stop()
        self._player_source_path = ""
        self.now_playing_label.setText("")
        self._reset_seek_ui()

    def _reset_seek_ui(self):
        """进度条与时间显示归零/复位。"""
        self._seeking = False
        self.seek_slider.setRange(0, 0)
        self.seek_slider.setValue(0)
        self.seek_slider.setEnabled(False)
        self.seek_slider.set_marks([])
        self.time_label.setText("00:00 / 00:00")

    # ---- 播放进度条（拖动定位）----
    @staticmethod
    def _fmt_time(ms: int) -> str:
        """毫秒 → mm:ss（超过 1 小时显示 h:mm:ss）。"""
        if ms < 0:
            ms = 0
        total_s = int(ms // 1000)
        m, s = divmod(total_s, 60)
        h, m = divmod(m, 60)
        if h > 0:
            return f"{h}:{m:02d}:{s:02d}"
        return f"{m:02d}:{s:02d}"

    def _update_time_label(self, position=None):
        """刷新「已播 / 总长」时间显示；position 为 None 时取播放器当前值。"""
        dur = self._player.duration() if self._player is not None else 0
        if position is None:
            position = self._player.position() if self._player is not None else 0
        self.time_label.setText(
            f"{self._fmt_time(position)} / {self._fmt_time(dur)}")

    @Slot(int)
    def _on_duration_changed(self, duration):
        self.seek_slider.setRange(0, max(0, int(duration)))
        self.seek_slider.setEnabled(duration > 0)
        self._update_time_label()

    @Slot(int)
    def _on_position_changed(self, pos):
        if self._seeking:
            return  # 拖动中：UI 由拖动控制，忽略播放器的位置回调
        self.seek_slider.setValue(int(pos))
        self._update_time_label(position=pos)

    @Slot()
    def _on_seek_started(self):
        """开始拖动进度条：记录拖动前的播放状态。"""
        self._seeking = True
        self._was_playing_before_seek = (
            self._player is not None
            and self._player.playbackState() == QMediaPlayer.PlayingState)

    @Slot(int)
    def _on_seek_value_changed(self, value):
        # 拖动中实时预览时间（松手前不改动播放位置）
        if self._seeking:
            self._update_time_label(position=value)

    @Slot(int)
    def _on_seek_finished(self, value):
        """松开进度条：跳转到目标位置。

        · 拖动前在播放 → 从新位置继续播放
        · 拖动前是暂停/停止 → 仅定位，保持暂停
        """
        self._seeking = False
        if self._player is None:
            return
        self._player.setPosition(int(value))
        if self._was_playing_before_seek:
            self._player.play()
        self._update_time_label(position=value)

    @Slot(object)
    def _on_playback_state_changed(self, state):
        name = os.path.basename(self._player_source_path) if self._player_source_path else ""
        display = name if len(name) <= 22 else name[:21] + "…"
        self.now_playing_label.setToolTip(name)
        playing = (state == QMediaPlayer.PlayingState)
        if playing:
            self.now_playing_label.setText(f"▶ {display}")
        elif state == QMediaPlayer.PausedState:
            self.now_playing_label.setText(f"⏸ {display}")
        else:  # StoppedState（播放完毕 / 停止）
            self.now_playing_label.setText("")
        if bool(self.now_playing_label.property("playing")) != playing:
            self.now_playing_label.setProperty("playing", playing)
            repolish(self.now_playing_label)

    def _on_playback_error(self, error, error_string):
        if self._player is not None and error != QMediaPlayer.NoError:
            _log(f"_on_playback_error: {error} {error_string}")
            self._set_status(tr("status_play_failed") + str(error_string), "danger")
            self.now_playing_label.setText("")

    # ------------------------------------------------------------------ 事件过滤器
    def eventFilter(self, obj, event):
        """三类职责（单一裁决点，便于审计）：

        1. 表格 viewport：整行 hover（delegate 读 `_hover_row`）；
        2. 表格本体：键盘焦点 → 卡片 1px 青色外环；
        3. 全局键：空格=播放/暂停（模态对话框/输入控件/键盘聚焦的可激活控件放行）、
           Esc=清空搜索或退出多选、Enter=表格开图表 / 曲库分析当前条目。
        """
        etype = event.type()

        if obj is self.table.viewport():
            if etype == QEvent.MouseMove:
                self._set_hover_row(self.table.rowAt(int(event.position().y())))
                return False
            if etype == QEvent.Leave:
                self._set_hover_row(-1)
                return False
        elif obj is self.table:
            if etype == QEvent.FocusIn:
                self._set_table_key_focus(True)
            elif etype == QEvent.FocusOut:
                self._set_table_key_focus(False)
            # 不 return：落在表格上的键盘事件仍要往下走全局键处理

        if etype == QEvent.FocusIn:
            # 记录"最近一次焦点是否来自键盘"（UX-27）：鼠标点选按钮后空格仍是播放
            if isinstance(obj, QWidget) and (obj is self or self.isAncestorOf(obj)):
                self._kb_focus = event.reason() in (
                    Qt.TabFocusReason, Qt.BacktabFocusReason, Qt.ShortcutFocusReason)
            return False

        if etype == QEvent.KeyPress:
            return self._handle_key_press(event)

        return super().eventFilter(obj, event)

    def _handle_key_press(self, event) -> bool:
        """全局快捷行为；返回 True 表示已消费该按键。"""
        key = event.key()
        fw = QApplication.focusWidget()

        # —— 空格 = 播放 / 暂停 ——
        if key == Qt.Key_Space and not event.isAutoRepeat():
            if fw is None or not self.isAncestorOf(fw):
                return False
            # ① 有模态对话框（设置/关于/更新确认…）→ 一律放行：
            #    否则对话框里空格勾不上复选框、按不了按钮（真 bug）
            if QApplication.activeModalWidget() is not None:
                return False
            # ② 输入类控件放行（搜索框里要能打空格）
            if isinstance(fw, (QLineEdit, QAbstractSpinBox)):
                return False
            # ③ 键盘聚焦的可激活控件放行（空格激活按钮/复选/下拉；多选中的列表空格勾选）
            if self._kb_focus:
                if isinstance(fw, (QAbstractButton, QComboBox)):
                    return False
                if isinstance(fw, QListWidget) \
                        and fw.selectionMode() == QAbstractItemView.MultiSelection:
                    return False
            self.toggle_playback()
            return True

        if QApplication.activeModalWidget() is not None:
            return False
        if fw is None or fw.window() is not self:
            return False   # 图表窗口等非模态子窗的 Esc/Enter 不在这里处理

        # —— Esc：清空搜索 → 退出多选（都不做也原样传下去）——
        if key == Qt.Key_Escape:
            if fw is self.library_panel.search_box and self.library_panel.search_box.text():
                self.library_panel.search_box.clear()
                return True
            if self.btn_select.isChecked():
                self.btn_select.setChecked(False)
                self.toggle_selection_mode()
                return True
            if self.library_panel.btn_multi.isChecked():
                self.library_panel.btn_multi.setChecked(False)
                self.library_panel._toggle_selection()
                return True
            return False

        # —— Enter / Return：表格开图表；曲库列表分析当前条目（双击的键盘等价）——
        if key in (Qt.Key_Return, Qt.Key_Enter) \
                and not (event.modifiers() & (Qt.ControlModifier | Qt.AltModifier
                                              | Qt.MetaModifier | Qt.ShiftModifier)):
            if fw is self.table or fw is self.table.viewport():
                row = self.table.currentRow()
                if row >= 0:
                    self.open_charts_for_row(row, 0)
                    return True
                return False
            if fw is self.library_panel.list_widget:
                item = self.library_panel.list_widget.currentItem()
                if item is not None:
                    path = item.data(Qt.UserRole)
                    if path:
                        self.library_panel.activate_requested.emit(path)
                        return True
            return False

        return False

    # ----------------------------------------------------------------- 图表
    def open_charts_for_row(self, row, column=0):
        """双击表格行：打开该记录的频谱图表窗口（非模态，可多开）。"""
        if self._closing:
            return
        item = self.table.item(row, 0)
        res = item.data(Qt.UserRole) if item is not None else None
        if not isinstance(res, AnalysisResult):
            return
        if not os.path.isfile(res.path):
            self._set_status(tr("status_file_missing") + res.path, "danger")
            return
        if res.is_stale:
            self._set_status(tr("stale_need_reanalyze_chart"), "warning")
            return
        dlg = self._chart_dialogs.get(res.path)
        if dlg is not None:
            # 已有窗口：文件若已被覆盖/更新则重新生成，再激活（防显示旧图）
            dlg.res = res
            dlg.refresh_if_stale()
            dlg.show()
            dlg.raise_()
            dlg.activateWindow()
            return
        dlg = ChartDialog(res, cache=self._chart_cache, parent=self)
        self._chart_dialogs[res.path] = dlg
        dlg.show()
        self._prune_chart_dialogs(keep=res.path)

    def _prune_chart_dialogs(self, keep: str = "", limit: int = 6):
        """图表窗口数量上限（长期使用防内存累积）：

        仅销毁"已由用户关闭且无生成任务在跑"的最旧窗口；
        当前打开/正在生成的窗口永不销毁。
        """
        if len(self._chart_dialogs) <= limit:
            return
        for path, dlg in list(self._chart_dialogs.items()):
            if path == keep or dlg.isVisible() or not getattr(dlg, "_user_closed", False):
                continue
            w = getattr(dlg, "_worker", None)
            if w is not None and w.isRunning():
                continue
            dlg.deleteLater()
            self._chart_dialogs.pop(path, None)
            if len(self._chart_dialogs) <= limit:
                break

    # ----------------------------------------------------------------- 表格
    def _render_row(self, res: AnalysisResult):
        t = _CURRENT                    # 语义色一律查 token 表（切主题后自动跟随）
        row = self.table.rowCount()
        self.table.insertRow(row)
        stale = res.is_stale
        messages = list(res.warnings)
        if res.error:
            messages.append(res.error)
        if stale:
            messages.append(tr("stale_row_tip"))
        tip = "\n".join([res.path] + messages)
        name = res.filename + (" ⚠" if messages else "")
        item = QTableWidgetItem(name)
        item.setData(Qt.UserRole, res)
        item.setToolTip(tip)
        if res.error or stale:
            item.setForeground(QColor(t["danger"]))
        self.table.setItem(row, 0, item)

        num_font = mono_font(12, medium=True)   # 数值列等宽（小数点对齐）

        def put(col, text, color=None, tooltip=None):
            cell = QTableWidgetItem(text)
            cell.setToolTip(tooltip or tip)
            if color:
                cell.setForeground(QColor(color))
            cell.setTextAlignment(Qt.AlignCenter if col in (2, 8) else Qt.AlignRight | Qt.AlignVCenter)
            if col in (1, 3, 4, 5, 6, 7, 10):
                cell.setFont(num_font)
            self.table.setItem(row, col, cell)

        def valid(v):
            return not stale and v is not None and math.isfinite(v)

        def number(col, value, spec, suffix="", color=None, extra_tip=""):
            if valid(value):
                put(col, format(value, spec) + suffix, color,
                    tooltip=(tip + ("\n" + extra_tip if extra_tip else "")))
            else:
                put(col, "—", t["text_tertiary"])

        number(1, res.duration if res.duration > 0 else None, ".1f", "s")
        put(2, f"{res.channels}ch · {res.sample_rate / 1000:.1f}k" if res.channels and not stale else "—",
            None if res.channels and not stale else t["text_tertiary"])
        target = float(self.config.get(AppConfig.KEY_TARGET_LUFS))
        suffix = ""
        delta_tip = ""
        if valid(res.integrated_lufs) and abs(res.integrated_lufs - target) > 2:
            delta = res.integrated_lufs - target
            # 紧凑后缀（去掉括号内空格：15→13 字符）把列宽让给数值；完整偏差进 tooltip
            suffix = f" (Δ{delta:+.1f})"
            delta_tip = tr("tip_lufs_delta",
                           delta=f"{delta:+.1f}", target=f"{target:.1f}")
        number(3, res.integrated_lufs, "+.1f", suffix, extra_tip=delta_tip)
        number(4, res.loudness_range_lu, ".1f")
        threshold = float(self.config.get(AppConfig.KEY_TRUE_PEAK_WARN))
        tp = res.true_peak_dbtp
        tp_color = None
        tp_tip = ""
        if valid(tp):
            if tp > 0:
                tp_color = t["danger"]
                tp_tip = tr("tip_tp_over")
            elif tp > threshold:
                tp_color = t["warning"]
                tp_tip = tr("tip_tp_warn", thr=f"{threshold:g}")
        # 真峰值格：颜色之外必须有文字信号（色觉障碍也能读出来）
        number(5, tp, "+.1f", color=tp_color, extra_tip=tp_tip)
        number(6, res.centroid_magnitude_hz, ".0f")
        number(7, res.centroid_power_hz, ".0f")
        if stale or res.clipped is None:
            put(8, "—", t["text_tertiary"])
            put(9, "—", t["text_tertiary"])
        else:
            text = tr("clip_yes") if res.clipped else tr("clip_maybe") if res.true_peak_ok is False else tr("clip_ok")
            # 「未检出」刻意保持中性（11 列里 5 行全绿＝噪音）：安静＝正常
            clip_color = (t["danger"] if res.clipped
                          else t["warning"] if res.true_peak_ok is False
                          else t["text_tertiary"])
            put(8, text, clip_color, tooltip=tip + "\n" + tr("tip_clip_suspect"))
            put(9, clip_summary(res), None,
                tooltip=tip + "\n" + clip_summary(res, max_ranges=999))
        number(10, res.bpm, ".0f")
        if valid(res.bpm):
            self.table.item(row, 10).setToolTip(
                tip + f"\n{res.bpm:.1f} BPM · " + tr("tip_bpm_review"))

    # ------------------------------------------------------------- 持久化
    def _results_file(self) -> str:
        return os.path.join(self._data_dir, "results.json")

    def _save_results(self):
        try:
            path = self._results_file()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            data = [r.to_dict(for_export=False) for r in self._results]
            # 原子写：先写临时文件再替换，避免中途中断导致 JSON 半写损坏
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        except Exception as e:  # noqa: BLE001
            _log(f"_save_results 失败: {e!r}")

    def _load_results(self):
        path = self._results_file()
        try:
            if not os.path.exists(path):
                return
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._results = [AnalysisResult.from_dict(d) for d in data]
        except Exception as e:  # noqa: BLE001
            _log(f"_load_results 失败: {e!r}")
            # 保留现场：损坏文件改名备份（避免下次启动继续失败，数据可人工恢复）
            try:
                if os.path.exists(path):
                    os.replace(path, path + ".corrupt")
            except Exception:  # noqa: BLE001
                pass
            self._results = []

    def _render_all(self, preserve_view: bool = False):
        """重建表格。preserve_view=True 时保住当前行与滚动位置（切主题/语言/删除后不跳回顶部）。"""
        had_focus = self.table.hasFocus()
        row = self.table.currentRow()
        vsb = self.table.verticalScrollBar()
        hsb = self.table.horizontalScrollBar()
        v, h = vsb.value(), hsb.value()
        self.table.blockSignals(True)
        try:
            self.table.setRowCount(0)
            for res in self._results:
                self._render_row(res)
            if preserve_view and self._results:
                self.table.setCurrentCell(
                    max(0, min(row, self.table.rowCount() - 1)), 0)
        finally:
            self.table.blockSignals(False)
        if preserve_view:
            # 必须在 setCurrentCell 之后（它可能触发 scrollTo）
            vsb.setValue(v)
            hsb.setValue(h)
        self._hover_row = -1
        if had_focus:
            self.table.setFocus(Qt.OtherFocusReason)
        self._update_buttons()
        self._update_dropzone_state()

    def _update_buttons(self):
        has = len(self._results) > 0
        self.btn_export_csv.setEnabled(has)
        self.btn_export_json.setEnabled(has)
        self.btn_delete.setEnabled(self._selection_mode and has)

    # ------------------------------------------------------------- 多选删除
    def toggle_selection_mode(self):
        self._selection_mode = self.btn_select.isChecked()
        if self._selection_mode:
            self.table.setSelectionMode(QAbstractItemView.MultiSelection)
            self._set_status(tr("status_multi_on"), "")
        else:
            self.table.setSelectionMode(QAbstractItemView.SingleSelection)
            self.table.clearSelection()
            self._set_status(tr("status_multi_off"), "")
        self._update_buttons()

    def delete_selected(self):
        rows = sorted({idx.row() for idx in self.table.selectedIndexes()},
                      reverse=True)
        if not rows:
            self._set_status(tr("status_none_selected"), "")
            return
        for row in rows:
            if 0 <= row < len(self._results):
                del self._results[row]
        self._render_all(preserve_view=True)
        self._save_results()
        self._set_status(tr("status_deleted", n=len(rows)), "")
        # 正在播放的记录被删除时，停止播放
        if self._player_source_path and not any(
                r.path == self._player_source_path for r in self._results):
            self._stop_playback()

    # ----------------------------------------------------------------- 导出
    def export_results(self, kind: str):
        if self.table.rowCount() == 0:
            return
        default_name = "audio_analysis." + ("csv" if kind == "csv" else "json")
        path, _ = QFileDialog.getSaveFileName(
            self, "导出结果", os.path.join(os.path.expanduser("~"), default_name),
            "CSV 文件 (*.csv)" if kind == "csv" else "JSON 文件 (*.json)")
        if not path:
            return

        rows = self._collect_rows()
        try:
            if kind == "csv":
                self._write_csv(path, rows)
            else:
                self._write_json(path, rows)
            self._set_status(tr("status_exported") + path, "success")
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, tr("export_failed"), str(e))

    def _collect_rows(self):
        return list(self._results)

    def _write_csv(self, path, results):
        header = list(_CSV_HEADERS.get(_LANG, _CSV_HEADERS["zh"])) + ["Warnings", "Analysis Version", "Source mtime(ns)", "Source size(bytes)", "Source changed"]
        def num(value, spec):
            return "" if value is None else format(value, spec)
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(header)
            for res in results:
                d = res.to_dict()
                clip = d["clipped"]
                writer.writerow([
                    res.filename, res.path, num(res.duration, ".3f"), res.channels, res.sample_rate,
                    num(d["integrated_lufs"], ".2f"), num(d["loudness_range_lu"], ".2f"),
                    num(d["true_peak_dbtp"], ".2f"), num(d["sample_peak_dbfs"], ".2f"),
                    num(d["centroid_magnitude_hz"], ".1f"), num(d["centroid_power_hz"], ".1f"),
                    "" if clip is None else ("是" if clip else "否") if _LANG == "zh" else ("Yes" if clip else "No"),
                    d["clipped_samples"] if clip is not None else "",
                    num(d["clip_percent_display"], ".4f"),
                    "" if clip is None else clip_summary(res, max_ranges=100),
                    num(d["bpm"], ".1f"), d["error"], "；".join(res.warnings), res.analysis_version,
                    res.source_mtime_ns, res.source_size, d["source_changed"],
                ])

    def _write_json(self, path, results):
        with open(path, "w", encoding="utf-8") as f:
            json.dump([r.to_dict() for r in results], f, ensure_ascii=False, indent=2, allow_nan=False)

    # ----------------------------------------------------------------- ffmpeg
    def _check_ffmpeg(self):
        """缺 ffmpeg 的警告（tone=danger，不内联颜色）——必须在 retranslate() 之后调用。"""
        ffmpeg, ffprobe = ensure_ffmpeg()
        self._ffmpeg_missing = not (ffmpeg and ffprobe)
        if self._ffmpeg_missing:
            self._set_status(tr("status_ffmpeg_missing"), "danger")


# =========================================================================
# 入口
# =========================================================================

def _install_excepthook():
    """把未捕获异常写入日志文件（--windowed 模式下无控制台，便于排查）。"""
    import time
    import traceback
    log_path = os.path.join(_log_dir(), "AudioAnalysis.log")


    def hook(exc_type, exc_value, exc_tb):
        try:
            os.makedirs(os.path.dirname(log_path), exist_ok=True)
            with open(log_path, "a", encoding="utf-8") as f:
                f.write("=" * 60 + "\n")
                f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] 未捕获异常\n")
                traceback.print_exception(exc_type, exc_value, exc_tb, file=f)
        except Exception:
            pass
        sys.__excepthook__(exc_type, exc_value, exc_tb)

    sys.excepthook = hook


class DockReopenFilter(QObject):
    """监听 macOS 点击 Dock 图标重新打开窗口的事件。"""

    def __init__(self, window):
        super().__init__()
        self.window = window

    def eventFilter(self, obj, event):
        if event.type() == QEvent.ApplicationActivate:
            # 用户点击 Dock 图标：窗口已隐藏则重新显示
            if not self.window.isVisible():
                _log("Dock 重新打开：show 窗口")
                self.window.show()
                self.window.raise_()
                self.window.activateWindow()
        return False


def main():
    if "--self-test" in sys.argv:
        from smoke_test import run
        return run(sys.modules[__name__])
    _log("main: 开始启动")
    app = QApplication(sys.argv)
    app.setApplicationName("音频分析")
    app.setOrganizationName("WorkBuddy")

    _install_excepthook()
    _log("main: QApplication 已创建")

    config = AppConfig()
    set_language(config.get(AppConfig.KEY_LANGUAGE))  # 应用持久化的语言设置
    theme = resolve_theme(config.get(AppConfig.KEY_THEME))
    _log(f"main: 初始主题配置={config.get(AppConfig.KEY_THEME)}，解析为 {theme}")
    apply_theme(app, theme)
    _log("main: 初始 apply_theme 完成")

    win = MainWindow(config)
    _log("main: MainWindow 已创建")

    # macOS：关闭最后一个窗口不退出（红叉只隐藏窗口），点 Dock 图标重新打开
    # Windows：关闭窗口即退出程序（平台习惯）
    if IS_MAC:
        app.setQuitOnLastWindowClosed(False)
        dock_filter = DockReopenFilter(win)
        app.installEventFilter(dock_filter)
    else:
        app.setQuitOnLastWindowClosed(True)

    # 空格键控制播放 / 暂停（应用级事件过滤器）
    app.installEventFilter(win)

    # Dock 右键「退出」/ Cmd+Q 时，允许窗口真正关闭
    app.aboutToQuit.connect(win.shutdown)

    win.show()
    _log("main: 进入事件循环")
    sys.exit(app.exec())


if __name__ == "__main__":
    sys.exit(main())