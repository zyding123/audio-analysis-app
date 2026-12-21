#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
应用内更新（GitHub Releases），做法与「守夜」一致：

  检查（API 优先，失败回退 Atom feed）
    → 按平台/架构挑选安装包（macOS arm64 / macOS x86_64 / Windows x64）
    → 流式下载（字节级实时进度，可取消）
    → SHA-256 校验（对照 Release 里的 .sha256 附件）
    → macOS：挂载 DMG → 核对包内版本/标识 → ditto 暂存
             → 独立脚本等本进程退出后替换 App 并自动重新打开（失败回滚）
      Windows：启动 Inno Setup 安装向导，本程序随即退出

本模块只做逻辑与后台线程（QThread），不含界面；界面在 main.py 的设置对话框。
错误通过「错误码 + 细节」传回界面，由界面按当前语言翻译。
"""

import hashlib
import json
import os
import platform
import plistlib
import re
import shlex
import subprocess
import sys
import tempfile
import urllib.request
from dataclasses import dataclass

from PySide6.QtCore import QThread, Signal

from version import APP_VERSION

# --------------------------------------------------------------------------- #
# 常量
# --------------------------------------------------------------------------- #

REPO = "zyding123/audio-analysis-app"
REPO_HOME = f"https://github.com/{REPO}"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
ATOM_FEED = f"https://github.com/{REPO}/releases.atom"
BUNDLE_ID = "com.workbuddy.audioanalysis"

IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform == "win32"

_UA = f"AudioAnalysis/{APP_VERSION}"
_CHUNK = 256 * 1024          # 下载块大小
_HTTP_TIMEOUT = 15           # 检查/小文件请求超时（秒）
_DOWNLOAD_TIMEOUT = 30       # 下载时单次 socket 读超时（秒）

# 错误码（界面负责翻译）
ERR_NETWORK = "network"
ERR_CANCELLED = "cancelled"
ERR_SHA256 = "sha256"
ERR_DEV_MODE = "dev_mode"
ERR_MOUNT = "mount"
ERR_NO_APP = "no_app"
ERR_VERSION = "version"
ERR_COPY = "copy"
ERR_NO_ASSET = "no_asset"


# --------------------------------------------------------------------------- #
# 纯函数：版本比较 / 响应解析 / 资产选择
# --------------------------------------------------------------------------- #

def version_tuple(v: str) -> tuple:
    """'1.10.0' -> (1, 10, 0)；每段只取前导数字，容忍 '1.3.0-beta' 之类后缀。"""
    parts = []
    for seg in str(v).strip().lstrip("vV").split("."):
        m = re.match(r"\d+", seg)
        parts.append(int(m.group()) if m else 0)
    return tuple(parts)


def is_newer(a: str, b: str) -> bool:
    """按点分段数值比较：a 是否比 b 新（1.10.0 > 1.9.9）。"""
    x, y = version_tuple(a), version_tuple(b)
    for i in range(max(len(x), len(y))):
        l = x[i] if i < len(x) else 0
        r = y[i] if i < len(y) else 0
        if l != r:
            return l > r
    return False


def asset_suffix() -> str:
    """本机对应的安装包文件名后缀；不支持的平台返回空串。"""
    if IS_MAC:
        machine = platform.machine().lower()
        if machine == "arm64":
            return "-macos-arm64.dmg"
        if machine in ("x86_64", "amd64"):
            return "-macos-x86_64.dmg"
        return ""
    if IS_WIN:
        return "-windows-x64-setup.exe"
    return ""


@dataclass
class UpdateInfo:
    version: str
    page_url: str
    asset_name: str = ""
    asset_url: str = ""
    sha256_url: str = ""


def pick_asset(assets: list) -> tuple:
    """从 Release assets 里挑本机安装包，返回 (name, url)；没有则 ("", "")。"""
    suffix = asset_suffix()
    if not suffix:
        return "", ""
    for a in assets or []:
        name = a.get("name") or ""
        url = a.get("browser_download_url") or ""
        if name.endswith(suffix) and url:
            return name, url
    return "", ""


def parse_latest_release(data: bytes):
    """解析 /releases/latest JSON；失败返回 None。"""
    try:
        obj = json.loads(data.decode("utf-8"))
        tag = obj.get("tag_name") or ""
        version = tag[1:] if tag.startswith("v") else tag
        if not version:
            return None
        page = obj.get("html_url") or f"{REPO_HOME}/releases/tag/v{version}"
        name, url = pick_asset(obj.get("assets") or [])
        return UpdateInfo(version=version, page_url=page,
                          asset_name=name, asset_url=url,
                          sha256_url=(url + ".sha256") if url else "")
    except Exception:
        return None


def parse_atom_latest(text: str):
    """回退：从 releases.atom 第一条 entry 取 releases/tag/<tag>。"""
    try:
        start = text.index("<entry>")
        m = re.search(r'releases/tag/([^"<\s]+)', text[start:])
        if not m:
            return None
        tag = m.group(1)
        return tag[1:] if tag.startswith("v") else tag
    except Exception:
        return None


def atom_update_info(version: str) -> UpdateInfo:
    """Atom 回退时按命名约定构造资产地址。"""
    suffix = asset_suffix()
    name = f"audio-analysis-v{version}{suffix}" if suffix else ""
    url = f"{REPO_HOME}/releases/download/v{version}/{name}" if name else ""
    return UpdateInfo(version=version,
                      page_url=f"{REPO_HOME}/releases/tag/v{version}",
                      asset_name=name, asset_url=url,
                      sha256_url=(url + ".sha256") if url else "")


def parse_sha256_text(text: str, file_name: str):
    """从 '<hash>  <name>' 格式里找指定文件的哈希（小写）；找不到返回 None。"""
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            name = parts[-1].lstrip("*")
            if name == file_name:
                return parts[0].lower()
    return None


def sha256_of_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(1024 * 1024)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def format_bytes(n: int) -> str:
    if n >= 1048576:
        return f"{n / 1048576:.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n} B"


# --------------------------------------------------------------------------- #
# 网络
# --------------------------------------------------------------------------- #

def _http_get(url: str, timeout: int = _HTTP_TIMEOUT, accept: str = "") -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    if accept:
        req.add_header("Accept", accept)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_latest():
    """查询最新版本：先 GitHub API；失败/限流时回退 Atom。都失败抛异常。"""
    try:
        data = _http_get(API_LATEST, accept="application/vnd.github+json")
        info = parse_latest_release(data)
        if info is not None:
            return info
    except Exception:
        pass
    text = _http_get(ATOM_FEED).decode("utf-8", "replace")
    version = parse_atom_latest(text)
    if not version:
        raise RuntimeError("no version found in atom feed")
    return atom_update_info(version)


def fetch_expected_sha256(sha256_url: str, asset_name: str):
    """取 .sha256 附件并解析期望哈希；取不到返回 None（跳过校验，与守夜一致）。"""
    if not sha256_url:
        return None
    try:
        text = _http_get(sha256_url).decode("utf-8", "replace")
        return parse_sha256_text(text, asset_name)
    except Exception:
        return None


# --------------------------------------------------------------------------- #
# 后台线程
# --------------------------------------------------------------------------- #

class UpdateCheckWorker(QThread):
    """检查更新。checked(info_or_None, err_code, detail)。"""
    checked = Signal(object, str, str)

    def run(self):
        try:
            info = fetch_latest()
            self.checked.emit(info, "", "")
        except Exception as e:  # noqa: BLE001
            self.checked.emit(None, ERR_NETWORK, str(e))


class DownloadWorker(QThread):
    """流式下载安装包。progress(received, total) / done(path) / failed(code, detail)。"""
    progress = Signal(int, int)
    done = Signal(str)
    failed = Signal(str, str)

    def __init__(self, url: str, dest: str, parent=None):
        super().__init__(parent)
        self._url = url
        self._dest = dest
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        tmp = self._dest + ".part"
        try:
            os.makedirs(os.path.dirname(self._dest), exist_ok=True)
            req = urllib.request.Request(self._url, headers={"User-Agent": _UA})
            with urllib.request.urlopen(req, timeout=_DOWNLOAD_TIMEOUT) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                received = 0
                self.progress.emit(0, total)
                with open(tmp, "wb") as f:
                    while True:
                        if self._cancelled:
                            raise _Cancelled()
                        block = resp.read(_CHUNK)
                        if not block:
                            break
                        f.write(block)
                        received += len(block)
                        self.progress.emit(received, total)
            if self._cancelled:
                raise _Cancelled()
            os.replace(tmp, self._dest)
            self.done.emit(self._dest)
        except _Cancelled:
            self._remove(tmp)
            self.failed.emit(ERR_CANCELLED, "")
        except Exception as e:  # noqa: BLE001
            self._remove(tmp)
            self.failed.emit(ERR_NETWORK, str(e))

    @staticmethod
    def _remove(path):
        try:
            os.remove(path)
        except OSError:
            pass


class _Cancelled(Exception):
    pass


class InstallPrepWorker(QThread):
    """下载完成后：SHA-256 校验 →（macOS）挂载 DMG、核对版本、ditto 暂存。

    prepared(path, err_code, detail)：
      macOS 成功时 path 为暂存好的新 .app；Windows 成功时 path 为安装包 exe。
    """
    prepared = Signal(str, str, str)

    def __init__(self, info: UpdateInfo, downloaded: str, parent=None):
        super().__init__(parent)
        self._info = info
        self._downloaded = downloaded

    def run(self):
        info, path = self._info, self._downloaded
        try:
            expected = fetch_expected_sha256(info.sha256_url, info.asset_name)
            if expected:
                actual = sha256_of_file(path)
                if actual != expected:
                    self.prepared.emit("", ERR_SHA256,
                                       f"expected={expected} actual={actual}")
                    return
            if IS_MAC:
                staged, err, detail = stage_macos_update(path, info.version)
                self.prepared.emit(staged, err, detail)
            else:
                self.prepared.emit(path, "", "")
        except Exception as e:  # noqa: BLE001
            self.prepared.emit("", ERR_NETWORK, str(e))


# --------------------------------------------------------------------------- #
# macOS：挂载 DMG → 核对 → 暂存 → 退出后替换脚本
# --------------------------------------------------------------------------- #

def current_app_bundle():
    """打包运行时返回正在运行的 .app 路径；源码运行返回 None。"""
    if not IS_MAC or not getattr(sys, "frozen", False):
        return None
    p = os.path.abspath(sys.executable)
    while True:
        if p.endswith(".app") and os.path.isdir(p):
            return p
        parent = os.path.dirname(p)
        if parent == p:
            return None
        p = parent


def _run(cmd, timeout):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def stage_macos_update(dmg_path: str, expected_version: str):
    """挂载 DMG，核对包内 App 版本/标识，ditto 复制到暂存目录。

    返回 (staged_app_path, err_code, detail)。
    """
    attach = _run(["/usr/bin/hdiutil", "attach", "-nobrowse", "-readonly",
                   "-noverify", dmg_path], timeout=120)
    if attach.returncode != 0:
        return "", ERR_MOUNT, (attach.stderr or attach.stdout or "").strip()
    mount = ""
    for line in attach.stdout.splitlines():
        if line.startswith("/dev/"):
            mount = line.split("\t")[-1].strip()
    if not mount or not os.path.isdir(mount):
        _detach(mount)
        return "", ERR_MOUNT, "mount point not found in hdiutil output"
    try:
        apps = [n for n in os.listdir(mount) if n.endswith(".app")]
        if not apps:
            return "", ERR_NO_APP, f"no .app in {mount}"
        src = os.path.join(mount, apps[0])
        try:
            with open(os.path.join(src, "Contents", "Info.plist"), "rb") as f:
                plist = plistlib.load(f)
        except Exception as e:  # noqa: BLE001
            return "", ERR_VERSION, f"Info.plist unreadable: {e}"
        if plist.get("CFBundleShortVersionString") != expected_version or \
                plist.get("CFBundleIdentifier") != BUNDLE_ID:
            return "", ERR_VERSION, (
                f"bundle version={plist.get('CFBundleShortVersionString')} "
                f"id={plist.get('CFBundleIdentifier')}")
        staging = tempfile.mkdtemp(prefix="audio-analysis-update-")
        dst = os.path.join(staging, apps[0])
        copy = _run(["/usr/bin/ditto", src, dst], timeout=600)
        if copy.returncode != 0:
            return "", ERR_COPY, (copy.stderr or copy.stdout or "").strip()
        return dst, "", ""
    finally:
        _detach(mount)


def _detach(mount: str):
    if not mount:
        return
    r = _run(["/usr/bin/hdiutil", "detach", mount], timeout=60)
    if r.returncode != 0:
        _run(["/usr/bin/hdiutil", "detach", "-force", mount], timeout=60)


def make_apply_script(pid: int, app_path: str, new_app_path: str) -> str:
    """独立脚本：等本进程退出 → 备份旧 App → 替换 → 重新打开；失败回滚。"""
    q = shlex.quote
    return f"""i=0
while kill -0 {pid} 2>/dev/null; do
  i=$((i+1)); [ "$i" -gt 600 ] && exit 2
  sleep 0.1
done
rm -rf {q(app_path + '.old')} 2>/dev/null
mv {q(app_path)} {q(app_path + '.old')} || exit 3
if cp -R {q(new_app_path)} {q(app_path)}; then
  rm -rf {q(app_path + '.old')}
  open {q(app_path)}
else
  rm -rf {q(app_path)}
  mv {q(app_path + '.old')} {q(app_path)}
  exit 4
fi
"""


def launch_apply_script(script_path: str) -> bool:
    """脱离本进程启动安装脚本（本进程随后退出）。"""
    try:
        subprocess.Popen(["/bin/sh", script_path],
                         start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


# --------------------------------------------------------------------------- #
# Windows：启动安装向导
# --------------------------------------------------------------------------- #

def launch_windows_installer(exe_path: str) -> bool:
    try:
        subprocess.Popen([exe_path], close_fds=True)
        return True
    except Exception:
        return False