"""更新功能回归测试：纯函数 / 设置界面 / 下载线程（本地 HTTP，不依赖外网）。"""
import http.server
import json
import os
import tempfile
import threading
import time
import unittest
from functools import partial
from pathlib import Path
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import updater


def release_json(version='9.9.9'):
    return json.dumps({
        'tag_name': f'v{version}',
        'html_url': f'https://github.com/zyding123/audio-analysis-app/releases/tag/v{version}',
        'assets': [
            {'name': f'audio-analysis-v{version}-macos-arm64.dmg',
             'browser_download_url': f'https://a/{version}/arm.dmg'},
            {'name': f'audio-analysis-v{version}-macos-x86_64.dmg',
             'browser_download_url': f'https://a/{version}/intel.dmg'},
            {'name': f'audio-analysis-v{version}-windows-x64-setup.exe',
             'browser_download_url': f'https://a/{version}/win.exe'},
        ],
    }).encode()


class PureFunctionTests(unittest.TestCase):
    def test_version_compare(self):
        self.assertTrue(updater.is_newer('1.10.0', '1.9.9'))
        self.assertTrue(updater.is_newer('1.3.0', '1.2.2'))
        self.assertFalse(updater.is_newer('1.3.0', '1.3.0'))
        self.assertFalse(updater.is_newer('1.2.2', '1.3.0'))
        self.assertFalse(updater.is_newer('1.3', '1.3.0'))
        self.assertEqual(updater.version_tuple('v2.0.1-beta'), (2, 0, 1))

    def test_asset_pick_mac_arm64(self):
        with mock.patch.object(updater, 'IS_MAC', True), \
                mock.patch('updater.platform.machine', return_value='arm64'):
            info = updater.parse_latest_release(release_json())
        self.assertEqual(info.version, '9.9.9')
        self.assertTrue(info.asset_name.endswith('-macos-arm64.dmg'))
        self.assertEqual(info.asset_url, 'https://a/9.9.9/arm.dmg')
        self.assertEqual(info.sha256_url, info.asset_url + '.sha256')

    def test_asset_pick_mac_intel(self):
        with mock.patch.object(updater, 'IS_MAC', True), \
                mock.patch('updater.platform.machine', return_value='x86_64'):
            info = updater.parse_latest_release(release_json())
        self.assertTrue(info.asset_name.endswith('-macos-x86_64.dmg'))

    def test_asset_pick_windows(self):
        with mock.patch.object(updater, 'IS_MAC', False), \
                mock.patch.object(updater, 'IS_WIN', True):
            info = updater.parse_latest_release(release_json())
        self.assertTrue(info.asset_name.endswith('-windows-x64-setup.exe'))

    def test_asset_pick_unsupported(self):
        with mock.patch.object(updater, 'IS_MAC', False), \
                mock.patch.object(updater, 'IS_WIN', False):
            info = updater.parse_latest_release(release_json())
        self.assertEqual(info.asset_url, '')

    def test_parse_bad_release(self):
        self.assertIsNone(updater.parse_latest_release(b'not json'))
        self.assertIsNone(updater.parse_latest_release(b'{}'))

    def test_atom_parse(self):
        atom = ('<feed><entry><link href="https://github.com/zyding123/'
                'audio-analysis-app/releases/tag/v9.9.8"/></entry></feed>')
        self.assertEqual(updater.parse_atom_latest(atom), '9.9.8')
        self.assertIsNone(updater.parse_atom_latest('<feed></feed>'))

    def test_atom_update_info_urls(self):
        with mock.patch.object(updater, 'IS_MAC', True), \
                mock.patch('updater.platform.machine', return_value='arm64'):
            info = updater.atom_update_info('9.9.8')
        self.assertEqual(info.asset_name, 'audio-analysis-v9.9.8-macos-arm64.dmg')
        self.assertIn('/releases/download/v9.9.8/', info.asset_url)
        self.assertEqual(info.sha256_url, info.asset_url + '.sha256')

    def test_sha256_text_parse(self):
        text = 'ABC123  audio-analysis-v9.9.9-macos-arm64.dmg\n'
        self.assertEqual(
            updater.parse_sha256_text(text, 'audio-analysis-v9.9.9-macos-arm64.dmg'),
            'abc123')
        self.assertEqual(
            updater.parse_sha256_text('abc *name.dmg\n', 'name.dmg'), 'abc')
        self.assertIsNone(updater.parse_sha256_text(text, 'other.dmg'))

    def test_format_bytes(self):
        self.assertEqual(updater.format_bytes(512), '512 B')
        self.assertEqual(updater.format_bytes(2048), '2 KB')
        self.assertEqual(updater.format_bytes(3 * 1048576), '3.0 MB')

    def test_apply_script(self):
        s = updater.make_apply_script(12345, '/Applications/音频分析.app',
                                      '/tmp/staging/音频分析.app')
        self.assertIn('kill -0 12345', s)
        self.assertIn("'/Applications/音频分析.app'", s)
        self.assertIn('open ', s)
        self.assertIn('.old', s)


class SettingsUpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import main as m
        from PySide6.QtWidgets import QApplication
        cls.m = m
        cls.app = QApplication.instance() or QApplication([])
        m._log = lambda *a: None

    def setUp(self):
        from smoke_test import MemoryConfig
        self.cfg = MemoryConfig(self.m)
        self.dlg = self.m.SettingsDialog(self.cfg)
        self.addCleanup(self.dlg.cancel_workers)
        self.addCleanup(self.dlg.deleteLater)

    def _info(self, version='99.0.0'):
        return updater.UpdateInfo(version=version, page_url='https://x',
                                  asset_name='a.dmg', asset_url='https://a',
                                  sha256_url='https://a.sha256')

    def test_widgets_initial_state(self):
        self.assertFalse(self.dlg.btn_check_update.isHidden())
        self.assertFalse(self.dlg.btn_about.isHidden())
        self.assertTrue(self.dlg.update_progress.isHidden())
        self.assertTrue(self.dlg.btn_download_install.isHidden())
        self.assertIn(self.m.APP_VERSION, self.dlg.version_label.text())
        self.assertTrue(self.dlg.auto_check_update.isChecked())

    def test_check_found_shows_download(self):
        self.dlg._on_checked(self._info(), '', '')
        self.assertFalse(self.dlg.btn_download_install.isHidden())
        self.assertFalse(self.dlg.btn_view_release.isHidden())
        self.assertIn('99.0.0', self.dlg.update_status.text())

    def test_check_latest_hides_download(self):
        self.dlg._on_checked(self._info('0.0.1'), '', '')
        self.assertTrue(self.dlg.btn_download_install.isHidden())
        self.assertIn(self.m.APP_VERSION, self.dlg.update_status.text())

    def test_newer_without_platform_asset_not_offered(self):
        # 例如只发布了 macOS 的新版本：Windows 端不应提示「下载并安装」
        info = updater.UpdateInfo(version='99.0.0', page_url='https://x')
        self.dlg._on_checked(info, '', '')
        self.assertTrue(self.dlg.btn_download_install.isHidden())
        self.assertFalse(self.dlg.btn_view_release.isHidden())
        self.assertIsNone(self.dlg._update_info)
        self.assertIn('99.0.0', self.dlg.update_status.text())

    def test_auto_check_skips_missing_platform_asset(self):
        from smoke_test import MemoryConfig
        cfg = MemoryConfig(self.m)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        win = self.m.MainWindow(cfg, data_dir=tmp.name)
        win._theme_timer.stop()
        self.addCleanup(win.shutdown)
        info = updater.UpdateInfo(version='99.0.0', page_url='https://x')
        with mock.patch.object(self.m, 'QMessageBox') as box:
            win._on_auto_checked(info, '', '')
            box.assert_not_called()

    def test_check_network_error(self):
        self.dlg._on_checked(None, updater.ERR_NETWORK, 'timeout')
        self.assertTrue(self.dlg.btn_download_install.isHidden())
        self.assertTrue(self.dlg.btn_check_update.isEnabled())

    def test_progress_updates(self):
        self.dlg._on_dl_progress(50, 100)
        self.assertEqual(self.dlg.update_progress.value(), 50)
        self.assertIn('50%', self.dlg.update_progress_label.text())

    def test_prepared_stages_and_relabels(self):
        self.dlg._update_info = self._info()
        self.dlg._confirm_install = lambda: None
        self.dlg._on_prepared('/tmp/fake.app', '', '')
        self.assertEqual(self.dlg._staged_path, '/tmp/fake.app')
        self.assertEqual(self.dlg.btn_download_install.text(),
                         self.m.tr('btn_install_now'))

    def test_sha256_failure_aborts(self):
        self.dlg._update_info = self._info()
        self.dlg._on_prepared('', updater.ERR_SHA256, 'mismatch')
        self.assertEqual(self.dlg._staged_path, '')
        self.assertIn('SHA-256', self.dlg.update_status.text())

    def test_about_dialog_link(self):
        dlg = self.m.AboutDialog()
        labels = dlg.findChildren(self.m.QLabel)
        self.assertTrue(any(updater.REPO_HOME in (l.text() or '') for l in labels))
        self.assertTrue(any(l.openExternalLinks() for l in labels))
        dlg.deleteLater()

    def test_auto_check_disabled(self):
        from smoke_test import MemoryConfig
        cfg = MemoryConfig(self.m)
        cfg.set(self.m.AppConfig.KEY_AUTO_CHECK_UPDATE, False)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        win = self.m.MainWindow(cfg, data_dir=tmp.name)
        win._theme_timer.stop()
        self.addCleanup(win.shutdown)
        win._auto_check_update()
        self.assertIsNone(win._update_check_worker)

    def test_auto_check_throttled(self):
        from smoke_test import MemoryConfig
        cfg = MemoryConfig(self.m)
        cfg.set(self.m.AppConfig.KEY_UPDATE_LAST_CHECK, time.time())
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        win = self.m.MainWindow(cfg, data_dir=tmp.name)
        win._theme_timer.stop()
        self.addCleanup(win.shutdown)
        win._auto_check_update()
        self.assertIsNone(win._update_check_worker)


class _SlowHandler(http.server.SimpleHTTPRequestHandler):
    """节流输出，保证「下载中取消」测试可复现（本地回环太快会瞬间下完）。"""

    def copyfile(self, source, outputfile):
        try:
            while True:
                buf = source.read(64 * 1024)
                if not buf:
                    break
                outputfile.write(buf)
                outputfile.flush()
                time.sleep(0.02)
        except (BrokenPipeError, ConnectionError, OSError):
            pass  # 客户端取消下载时连接被断开，属预期

    def log_message(self, *args):
        pass


class DownloadWorkerTests(unittest.TestCase):
    """用本地 HTTP 服务验证下载/进度/取消/校验，不依赖外网。"""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.srvdir = Path(self.tmp.name) / 'srv'
        self.srvdir.mkdir()
        handler = partial(_SlowHandler, directory=str(self.srvdir))
        self.httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.shutdown)
        self.port = self.httpd.server_address[1]

    def _pump(self, results, seconds=20):
        deadline = time.monotonic() + seconds
        while 'done' not in results and 'failed' not in results \
                and 'prepared' not in results and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.005)

    def test_download_ok_with_progress(self):
        payload = os.urandom(1024 * 1024)
        (self.srvdir / 'file.bin').write_bytes(payload)
        dest = str(Path(self.tmp.name) / 'out' / 'file.bin')
        w = updater.DownloadWorker(f'http://127.0.0.1:{self.port}/file.bin', dest)
        results = {'progress': []}
        w.progress.connect(lambda r, t: results['progress'].append((r, t)))
        w.done.connect(lambda p: results.update(done=p))
        w.failed.connect(lambda c, d: results.update(failed=(c, d)))
        w.start()
        self._pump(results)
        w.wait(3000)
        self.assertIn('done', results, results)
        self.assertEqual(Path(dest).read_bytes(), payload)
        self.assertEqual(results['progress'][-1], (len(payload), len(payload)))
        self.assertFalse(Path(dest + '.part').exists())

    def test_download_cancel(self):
        payload = os.urandom(8 * 1024 * 1024)
        (self.srvdir / 'big.bin').write_bytes(payload)
        dest = str(Path(self.tmp.name) / 'big.bin')
        w = updater.DownloadWorker(f'http://127.0.0.1:{self.port}/big.bin', dest)
        results = {'progress': []}
        w.progress.connect(lambda r, t: results['progress'].append((r, t)))
        w.done.connect(lambda p: results.update(done=p))
        w.failed.connect(lambda c, d: results.update(failed=(c, d)))
        w.start()
        deadline = time.monotonic() + 10
        while not results['progress'] and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.005)
        w.cancel()
        self._pump(results)
        w.wait(3000)
        self.assertNotIn('done', results)
        self.assertEqual(results.get('failed', ('',))[0], updater.ERR_CANCELLED)
        self.assertFalse(Path(dest).exists())
        self.assertFalse(Path(dest + '.part').exists())

    def test_download_404(self):
        dest = str(Path(self.tmp.name) / 'missing.bin')
        w = updater.DownloadWorker(f'http://127.0.0.1:{self.port}/nope.bin', dest)
        results = {}
        w.done.connect(lambda p: results.update(done=p))
        w.failed.connect(lambda c, d: results.update(failed=(c, d)))
        w.start()
        self._pump(results)
        w.wait(3000)
        self.assertEqual(results.get('failed', ('',))[0], updater.ERR_NETWORK)
        self.assertFalse(Path(dest).exists())

    def _run_prep(self, info, local):
        w = updater.InstallPrepWorker(info, str(local))
        results = {}
        w.prepared.connect(lambda p, c, d: results.update(prepared=(p, c, d)))
        w.start()
        self._pump(results)
        w.wait(3000)
        return results.get('prepared')

    def test_install_prep_sha256_ok(self):
        import hashlib
        payload = os.urandom(256 * 1024)
        (self.srvdir / 'pkg.dmg').write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        (self.srvdir / 'pkg.dmg.sha256').write_text(f'{digest}  pkg.dmg\n')
        local = Path(self.tmp.name) / 'pkg.dmg'
        local.write_bytes(payload)
        info = updater.UpdateInfo(
            version='9.9.9', page_url='https://x', asset_name='pkg.dmg',
            asset_url=f'http://127.0.0.1:{self.port}/pkg.dmg',
            sha256_url=f'http://127.0.0.1:{self.port}/pkg.dmg.sha256')
        if updater.IS_MAC:
            # macOS：校验通过后挂载 DMG 并暂存 .app
            with mock.patch.object(updater, 'stage_macos_update',
                                   return_value=('/staged/App.app', '', '')) as staged:
                prepared = self._run_prep(info, local)
            self.assertEqual(prepared, ('/staged/App.app', '', ''))
            staged.assert_called_once()
        else:
            # Windows：校验通过后直接返回下载好的安装包路径（随后启动安装向导）
            self.assertEqual(self._run_prep(info, local), (str(local), '', ''))

    def test_install_prep_sha256_mismatch(self):
        payload = os.urandom(64 * 1024)
        (self.srvdir / 'pkg.dmg').write_bytes(payload)
        (self.srvdir / 'pkg.dmg.sha256').write_text('0' * 64 + '  pkg.dmg\n')
        local = Path(self.tmp.name) / 'pkg.dmg'
        local.write_bytes(payload)
        info = updater.UpdateInfo(
            version='9.9.9', page_url='https://x', asset_name='pkg.dmg',
            asset_url=f'http://127.0.0.1:{self.port}/pkg.dmg',
            sha256_url=f'http://127.0.0.1:{self.port}/pkg.dmg.sha256')
        self.assertEqual(self._run_prep(info, local)[1], updater.ERR_SHA256)


if __name__ == '__main__':
    unittest.main()