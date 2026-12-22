# 音频分析 Audio Analysis

面向 AI 音频、AI 音乐与音视频评测标注的 **macOS / Windows** 桌面工具。离线批量测量响度、峰值、频谱、疑似满幅削波和 BPM，支持曲库、试听、图表以及 CSV / JSON 导出。

## 下载与安装

在 [GitHub Releases](https://github.com/zyding123/audio-analysis-app/releases/latest) 下载 **v1.5.0**（macOS）：

- **macOS · Apple Silicon（M 系列）**：`audio-analysis-v1.5.0-macos-arm64.dmg`，打开后将“音频分析”拖入 Applications。
- **macOS · Intel**：`audio-analysis-v1.5.0-macos-x86_64.dmg`，同上。

> Windows x64 版暂时停留在 **v1.3.0**（`audio-analysis-v1.3.0-windows-x64-setup.exe`），后续统一更新到新版界面。

> macOS 两个包不可互换：左上角  →「关于本机」→ 芯片一栏可确认是「Intel」还是「Apple M 系列」。
> 安装包未做代码签名：Windows 首次运行如遇 SmartScreen 提示请选「更多信息 → 仍要运行」；
> macOS 首次打开可能需要在「系统设置 → 隐私与安全性」中允许。

应用仅做本地处理，不上传音频。

![主界面](screenshots/main.png)

## v1.5.0 更新（App Shell 版式 + 动效系统 · macOS）

- **版式重排**：全高侧栏（品牌/搜索/曲库/底部操作）+ 主区页标题「分析结果」与计数/削波/异常芯片 +
  ActionBar（仅在有结果时出现）+ 一张主卡（空态 Hero ↔ 56px 拖入条 + 表格）+ 悬浮 Transport Dock。
- **设置对话框改双栏**：左导航 5 项 + 右侧内容页（720×520）。
- **动效系统**（`motion.py`）：曲库侧栏 220ms 平滑开合（连点可从当前宽度反向）、Hero↔拖入条与
  ActionBar 同帧让位、主题切换整窗交叉淡入、对话框/设置切页淡入、进度平滑、SeekBar 光晕缓入缓出；
  尊重系统「减弱动态效果」；hover/选中/色变保持瞬时。
- 测量逻辑、数据、列宽预算与全部功能不变；历史记录与曲库保留。

## v1.4.0 更新（界面重设计 · macOS）

- **全新视觉「测量台 / The Meter Deck」**：单一信号青强调色（深 `#2CCFBF` / 浅 `#0A8077`），
  画布 / 卡片 / 浮层三层表面结构，数值列等宽右对齐，去掉斑马纹与网格线；浅色与深色均为完整调色板。
- **更顺手的操作**：表格/列表按像素滚动 + 细圆角悬浮滚动条；分隔条 8px 可抓且不可折叠；
  拖入文件高亮反馈；播放圆钮、渐变进度条与带光晕的播放头。
- **体验修复**：设置对话框空格可勾选；跟随系统切主题后表格/图标/状态色同步刷新；
  修复分隔条可把主区拖成 0 宽、缺 ffmpeg 警告被覆盖、图表窗口 Esc 不回收等问题。
- 测量逻辑与数据不变；Windows 版暂时留在 v1.3.0，后续统一更新。

## v1.3.0 更新

- **应用内检查更新**：设置 →「更新与关于」一键检查 GitHub Releases；发现新版本可在应用内下载并安装，
  实时进度条（百分比 + 大小）、可取消；下载后自动 SHA-256 校验。
  macOS 自动挂载 DMG、核对版本后替换并重启（失败回滚）；Windows 校验后启动安装向导。
- **启动自动检查**：启动 10 秒后静默检查，每天最多一次，可关闭；支持「跳过此版本」。
- **关于对话框**：展示版本信息与 GitHub 项目主页链接。
- 测量引擎与图表无变化，历史结果完全兼容。

## v1.2.2 更新

- **频谱图纵轴**：改为标准整数刻度（100/200/500/1K/2K/5K/10K/20K），上限提升到 **24 kHz**；
  新增 **14K/15K/16K 三条参考横线**（橙→红），用于判断高频截止。
- **平均频谱曲线横轴**：同样改为标准整数刻度、上限 24 kHz，并新增 **16K 参考竖线**。
- 图表显示调整，测量结果不受影响。

## v1.2.1 更新

- **新增 Intel（x86_64）Mac 原生构建**（`macos-15-intel` 机器上构建，PyInstaller 不支持跨架构编译）。
- 三个平台（Apple Silicon / Intel / Windows x64）由 CI 分别原生构建、统一发布，全部附 SHA-256。
- 构建脚本按构建机架构自动命名产物（`-arm64` / `-x86_64`）。

## v1.2.0 更新

- 新增 Windows x64 版本：同一套测量引擎与界面，可直接安装。
- Windows 平台适配：`%APPDATA%` 数据目录、`%LOCALAPPDATA%` 日志、注册表主题跟随、关闭即退出；
  ffmpeg 子进程隐藏控制台窗口，临时解码文件自动清理。
- 双平台 CI：GitHub Actions 在 macOS 与 Windows 上分别跑回归测试、打包与包内自检。

### v1.1.0 的主要修复（沿用）

- 分别计算各声道的频谱与节拍证据，避免直接相加/相减丢掉反相素材或中置声部。
- 满幅平台检查结合连续性、极性与平坦程度，修复低频干净正弦的误报；结果明确标为“疑似”，不把检测结果当作可听失真的证明。
- 失败和不可用指标显示“—”，CSV 用空值、JSON 用 `null`；保留错误和可靠性提示。
- 修复清空、停止、替换批次的状态恢复；GUI 更新始终在主线程，所有退出路径先结束后台线程。
- 文件版本使用纳秒修改时间与大小记录；检测到文件更新后要求重新分析，防止旧指标配新图表。
- 修复生成图表期间覆盖文件的缓存问题、重新打开窗口后被误清理的问题，以及并发绘图竞争。
- 解码采用自动清理的临时文件映射；削波与频谱逐块计算，长音频图表限制显示帧数，降低峰值内存占用。停止可终止 FFmpeg 子进程。
- 版本号统一由 `version.py` 提供；发布前自动回归检查、验证签名并运行打包后自检。

## 使用

1. 将音频/视频或文件夹拖入右侧区域，或使用“打开文件”。左侧曲库用于暂存文件，双击开始分析。
2. 选择一行后播放/暂停，空格键切换；拖动底部进度条定位。红线为疑似满幅平台位置。
3. 双击记录查看频谱热力图和平均功率谱，可保存 PNG。
4. 导出 CSV 或 JSON。失败指标为空，错误列和 `warnings` 说明原因。文件在分析后被覆盖或移除时，导出清空旧指标并标明源文件已变更。

## 指标定义与适用范围

| 指标 | 定义 |
| --- | --- |
| LUFS | FFmpeg `ebur128` 积分响度；纯静音或未得到有效测量块时为空 |
| LRA | FFmpeg `ebur128` 响度范围；短于 30 秒的内容附参考性提示 |
| True Peak | FFmpeg 过采样峰值，dBTP；超过 0 时提示采样点间越界风险 |
| Sample Peak | 解码后所有声道样本最大绝对值的 dBFS |
| 幅度加权频谱质心 | 每帧先对各声道幅度谱求和，再计算 `Σf·M / ΣM`，对有效帧平均 |
| 功率加权频谱质心 | 每帧先对各声道功率谱求和，再计算 `Σf·P / ΣP`，对有效帧平均 |
| 疑似满幅削波 | 同极性、接近满幅且平坦的连续样本平台，以及超过 ±1 的样本；不是听感失真判决 |
| BPM | 各声道 onset 强度汇总后的自动速度估计；弱节拍证据时为空 |

频谱质心默认帧长 2048、帧移 512；极短片段缩短帧长。空静音帧不参与质心平均。**v1.1 的多声道频谱口径与 v1.0 单声道降混口径不同**，跨版本比较时请重新分析全部样本。

热力图采用各声道平均功率，相对该文件峰值显示 -70~0 dB；它显示频率结构，不用于比较不同文件的绝对响度。纯静音显示最低色阶。长音频自动降低图表时间分辨率，检查很短的瞬态请使用较短片段。

自动 BPM 有半速、倍速或其他节奏歧义；只取中间最多 120 秒，不能描述整首变速过程。短音频 LRA、自由节拍/氛围声音的 BPM 均应人工复核。底层 BPM 库正在计算时，“停止”会在该调用返回后完成；FFmpeg 和逐块计算可在处理中取消。

临时 PCM 使用磁盘空间：1 小时 48 kHz 双声道约 1.38 GB，在分析结束后释放。文件版本检测依赖时间戳与大小，非内容哈希。v1.0 历史记录没有源文件版本信息，会保留并提示重新分析。

## 源码运行和验证

Python 3.13，使用独立虚拟环境。

**macOS / Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-build.txt
python main.py
python -m unittest discover -s tests -v
QT_QPA_PLATFORM=offscreen python main.py --self-test
bash build_macos.sh
```

**Windows（PowerShell）**

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements-build.txt
python main.py
python -m unittest discover -s tests -v
$env:QT_QPA_PLATFORM="offscreen"; python main.py --self-test
powershell -ExecutionPolicy Bypass -File build_windows.ps1
```

> Windows 打包需要安装 [Inno Setup 6](https://jrsoftware.org/isdl.php)（`ISCC.exe`）。

`static-ffmpeg` 在首次源码运行时可能下载 FFmpeg。发布的安装包已内置 FFmpeg / ffprobe，用户无需安装 Python 或运行环境。

构建输出位于 `dist/v<版本号>/`（macOS：App / DMG / SHA-256；Windows：应用目录 / setup.exe / SHA-256）。
GitHub Actions 在推送代码时并行检查两个平台；主分支通过检查后按 `version.py` 创建或更新对应 Release。

## 项目文件

- `analyzer.py`：测量、取消、分块处理及数据模型
- `main.py`：Qt 界面、任务生命周期、曲库、试听和导出
- `charts.py`：多声道频谱与图表生成
- `updater.py`：应用内更新（检查 / 下载 / SHA-256 校验 / 安装）
- `theme.py`：双主题设计 token、QSS 模板、调色板与自绘图标
- `motion.py`：动效 token 与补间助手（时长/缓动、可中断动画、减少动效）
- `version.py`：版本号与构建号
- `build_macos.sh` / `build_windows.ps1` / `installer.iss` / `version_info.txt`：双平台构建与安装包
- `tests/`：自动回归检查
- `smoke_test.py`：独立数据目录下的源码/打包自检
- `build_macos.sh`：构建、签名验证、自检、生成安装包

MIT License.
