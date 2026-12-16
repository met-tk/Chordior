# Chordior for Windows

在钢琴或吉他上选音，查看和弦、转位和匹配调式。主窗口把两件乐器、谱面、五度圈和顺阶和弦放在一起。编排、循环试听和导出在独立的和弦进行工坊中完成。

[下载 Windows x64 单文件版](https://github.com/met-tk/Chordior/releases/download/v2.1.0/Chordior-Windows-x64.exe) · [含使用说明和音色试听的压缩包](https://github.com/met-tk/Chordior/releases/download/v2.1.0/Chordior-Windows.zip) · [操作演示](https://github.com/met-tk/Chordior/releases/download/v2.1.0/Chordior-demo.mp4)

本地构建后可直接运行 `dist/Chordior.exe`。演示视频展示选音、拖入对照、切换主调和查询和弦。压缩包内的 `Chordior-sounds.mp3` 用相同的乐句依次试听四套实录音色，每套 8 秒。

![深色双乐器工作区，C Maj7 与 18 个匹配调式](docs/workspace-dark.png)

[浅色主题与转位](docs/workspace-light.png) · [吉他指板与降 E 小调](docs/guitar.png) · [和弦菜单](docs/chord-menu.png) · [调式菜单](docs/mode-menu.png) · [和弦进行工坊](docs/progression.png)

## 从选音到和弦

1. 在钢琴上依次点选 **C3、E3、G3、B3**，或在吉他上选择对应音位。上方会显示 `C Maj7`，右侧列出 18 个匹配调式。再次点选同一音高可以移除它，按空格试听整组音。
2. 将鼠标移到匹配调式上，或用方向键逐行预览。琴键、指板和五度圈会同步变化。移出列表或用 Tab 离开即可恢复原调式，单击或按 Enter 确认。
3. 也可直接点击五度圈的外圈大调或内圈小调。下方的顺阶和弦可点选试听，右键或按 Shift+F10 查看和声建议。已知和弦名时，在谱面旁选齐根音和和弦类型就会自动显示音位并试听，先选哪一项都可以。
4. 按 Ctrl+Enter 把当前和弦加入进行，或将顺阶和弦拖入工坊。每个和弦块可单独设置拍数，播放时按拍显示进度。

钢琴覆盖 C2 到 B5。六弦吉他采用标准调弦，包含空弦和 21 品。第一弦的第 20、21 品保留实际音高 C6 和 C♯6，超出钢琴显示范围的音仍参与分析与试听。

## 实录音色与 MIDI 键盘

在左上角切换音色，按 Ctrl+, 打开声音与外观。先选好几个音，再点试听区的播放图标，就能用相同的和弦比较音色。空选时默认试听 C Maj7。力度控制触键强弱，主音量控制内置采样的播放电平。钢琴与电钢琴会在有对应录音的音区切换轻、中、重三层采样。

| 试听位置 | 音色 | 录音 |
| --- | --- | --- |
| 00:00 | 三角钢琴 | Alexander Holm 的 Salamander Grand Piano，Yamaha C5 立体声 |
| 00:08 | 电钢琴 | Jeffrey Learman 的 jRhodes3d，Rhodes Mark I Stage 73 |
| 00:16 | 弦乐铺底 | VSCO 2 CE 大提琴组与小提琴组 |
| 00:24 | 尼龙吉他 | FreePats Spanish Classical Guitar |

四套[录音及授权](assets/samples/CREDITS.md)共 167 份采样，随程序离线使用。音色菜单另保留正弦参考音。原来的合成铺底偏好会自动对应弦乐铺底。

### 连接 MIDI 键盘

1. 按 **Ctrl+M**，或点主窗口音量左侧的五针插口图标，在设置右下角找到 **MIDI 输入**。首次使用默认关闭，旧版的 MIDI 输出端口不会被当作输入端口。
2. 选择键盘的输入端口，通道先选“全部通道”。连接立即生效。在设置窗口按键时，右下角会显示音名和力度。可在左侧切换内置音色直接试弹，点对勾保存，取消会恢复之前的端口和音色。
3. 弹奏时，琴键、指板、谱面、和弦和匹配调式同步更新。松开所有键并抬起延音踏板，会恢复原来的手动选音。按住和弦时可用 Ctrl+Enter 将它加入工坊。静音仍会显示按键和识别结果。

键盘遵循实际演奏力度，使用当前的音色、八度移调和主音量。试听力度、扫弦与琶音设置用于软件内手动试听。超出 C2 至 B5 的音按最近可见八度亮键，和弦转位与谱面仍按实际音高计算。

MIDI 演奏通过 Windows 默认音频输出播放。松键时声音自然淡出，踩住延音踏板可保留尾音。切换耳机或声卡后，如果声音仍在旧设备上播放，松开所有琴键和踏板，等待 5 秒再弹奏，程序会重新打开默认输出。

如果插入设备后列表没有更新，点 MIDI 输入旁的刷新图标。若显示设备占用，先让其他程序释放该端口。显示已连接但没有音名时，检查是否选对输入端口和通道。选择“关闭”可释放设备。MIDI 文件导出仍在工坊中独立使用。

[输入设置示例](docs/midi-input.png) · [键盘和弦识别示例](docs/midi-chord.png)

## 对照多个调式

从右侧**匹配调式**拖一行，或从**五度圈**拖一个外圈大调、内圈小调，放到顺阶和弦下方的加号处。松手后会新增一行，主调和选音保持不变。也可以用方向键选中来源并按 Shift+Enter，或直接点击加号复制主调。主调为空时，加号会添加 C 大调。

![C 大调与两行独立对照，G 大调中的升 F 和 C 小调中的降 E、降 A、降 B 带有下划线](docs/comparisons.png)

- 每行独立选择主音、调式和三、七、九和弦。初始深度沿用主行。同一调式可以添加多次，便于比较不同深度。
- 各行音列从本调主音开始。对照中主调没有的音用调式色和短下划线标出。换主调只更新差异标记，保留每个对照的设置。
- 和主行一样，可以点选试听、查看和声建议、将和弦块拖到工坊。试听调外和弦时，主调保持不变。
- 对照较多时，在对照区滚动，主行始终可见。点击对照行末尾的叉号单独移除一行。退出时会保存对照及其排列顺序。

## 键盘与鼠标

图标控件提供操作提示。用 Tab 或 Shift+Tab 移动焦点，焦点所在位置会显示轮廓。

主窗口、工坊和设置对话框在普通状态下使用圆角，最大化和全屏时贴满可用区域。拖动顶栏空白处或左上角的 Chordior 标志可移动窗口。普通窗口的四边和四角支持拖动缩放，悬停时显示对应方向的双箭头。最大化时先还原窗口，F11 全屏时先退出全屏，再调整大小。

| 操作 | 快捷键 |
| --- | --- |
| 切换钢琴、吉他、双乐器 | Ctrl+G |
| 切换深浅主题 | Ctrl+D |
| 进入或退出全屏 | F11 |
| 打开声音与外观设置 | Ctrl+, |
| 定位到 MIDI 输入端口 | Ctrl+M |
| 选音或取消选音 | 乐器获得焦点后用方向键定位，按 Enter |
| 移动钢琴光标 | 左右移动半音，上下移动八度 |
| 移动吉他光标 | 左右换品，上下换弦，Home 返回空弦 |
| 筛选匹配调式、调整列表字号 | Ctrl+F、在调式列表上按住 Ctrl 滚动滚轮 |
| 选择主调、添加对照 | 匹配列表或五度圈获得焦点后按 Enter、Shift+Enter |
| 打开下拉菜单、选定或取消 | F4、Enter、Esc。和弦类型与调式菜单支持中英文检索 |
| 试听选音或播放、停止工坊进行 | 空格，取决于当前窗口 |
| 加入和弦进行、显示或隐藏工坊 | Ctrl+Enter、Ctrl+P |
| 撤销、重做 | Ctrl+Z、Ctrl+Y 或 Ctrl+Shift+Z |
| 依次收起建议、关闭筛选、退出全屏、清除选音、取消调式 | Esc |

在工坊中，按住 Ctrl 点选多个和弦块，拖动排序，或用 Alt 加左右方向键移动。支持全选、剪切、复制、粘贴和删除。可以调整速度、循环及时间线缩放，浏览和试听预设，保存带备注的进行，复制文本谱，或导出标准 MIDI 文件。

## 外观与配置

深浅两套主题共用连续的磨砂背景。15 种调式沿用各自的分类色，按主题调整明度。下拉菜单上的长短线显示十二个半音中的构成音。动效会响应 Windows 的减少动画设置。声音与外观设置可单独试听音色，调整音量、琶音、声部连接和乐器配色。

默认配置保存在 Qt 的用户应用配置目录。新版按需从旧版 Windows 设置中只读导入偏好和预设，后续写入 UTF-8 编码的 INI 文件。主窗口使用 `Chordior.ini`，工坊与预设使用 `ChordStudioPro.ini`，旧预设兼容读取 `ChordStudioApp.ini`。

如果要把配置留在程序旁，可在可写的 Windows 子项目目录内运行以下 PowerShell 命令。指定目录后会跳过旧配置导入，该变量只作用于当前会话及它启动的程序。

```powershell
$env:CHORDIOR_CONFIG_DIR = Join-Path (Get-Location) 'profile'
.\dist\Chordior.exe
```

## 源码运行与验证

以下命令均从 `chordior-windows` 目录执行。使用已有的 64 位 Python 创建项目内虚拟环境。本次测试环境为 Windows、Python 3.7.3、PyQt5 5.15.10、NumPy 1.21.6 和 PyInstaller 5.13.2。

```powershell
py -3.7 -m venv .venv
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -r requirements.txt
& $python chord_finder.py
```

自动化测试默认离屏运行，使用临时配置、模拟 MIDI 输入和离线音频渲染。它们覆盖选音、识别、调式预览、下拉菜单、拖放与对照独立性、窗口布局、键盘焦点、主题、编排、预设和导出。音频测试用原生混音器逐样本核对不同长度的缓冲、力度、长音、重弹、松键和静音。实际扬声器音质需要另外试听。

```powershell
& $python -m unittest discover -v
```

## 构建单文件程序

项目附带 64 位的 `native/ChordiorAudio.dll`，运行程序无需安装编译器。修改 `native/keyboard_audio.cpp` 后，可用已有的 Visual Studio 2022 x64 C++ 工具和 Windows SDK 执行 `& $python tools/build_audio.py`。打包时如果 DLL 缺失或比源码旧，构建脚本也会自动重编译。

```powershell
& $python -m pip install 'PyInstaller==5.13.2'
& $python -m PyInstaller --noconfirm Chordior.spec
$check = Start-Process -FilePath '.\dist\Chordior.exe' -ArgumentList '--self-test' -WindowStyle Hidden -Wait -PassThru
$check.ExitCode
```

自检用临时配置创建隐藏窗口，检查工作区是否拦截标题栏或边框消息、C Maj7 识别、18 个匹配调式、两行对照切换主调后的状态与差异音、42 个和弦类型的菜单、深浅主题渲染和窗口图标。自检会从四套录音各渲染一个和弦，并加载原生混音器离线验证中央 C 的起音与松键淡出。通过时返回 `0`，不播放声音。

源码已包含处理好的 44.1 kHz、16 位 PCM 录音，日常构建直接打包 `assets/samples`。如需重新处理原始录音，`tools/prepare_samples.py` 的开头列有素材目录结构。处理工具另用 SciPy 和 SoundFile，应用运行时无需这两个库。运行 `& $python tools/preview_samples.py` 可将内置引擎实际提交的立体声数据写入 `dist/Chordior-sounds.wav`，全程不打开声卡。

鼠标与工坊试听使用 NumPy 和 WinMM。外接 MIDI 键盘使用原生 WASAPI 共享模式播放。独立的音频线程在收到 Windows 通知时按设备剩余空间填充缓冲，界面刷新和 Python 定时器不参与音频调度。多个声部叠加时对左右声道一起做软限幅。

界面由 PyQt5 原生控件和自绘组件构成。操作图标取自 [Lucide Static 0.468.0](https://www.npmjs.com/package/lucide-static/v/0.468.0)，所用矢量图形收录在 [lucide.json](assets/lucide.json)，随附 [原始许可](assets/LUCIDE-LICENSE.txt)。应用图标沿用本项目的 Windows 图标。截图来自运行中的 Chordior，独立菜单与主窗口按 Qt 窗口坐标合成。演示视频使用脚本操作离屏窗口，声音来自内置钢琴采样。
