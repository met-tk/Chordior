# Chordior Monitor

Windows x64 · VST3 乐器 · 1.5.0

**Chordior Monitor** 接收宿主发送的 MIDI，实时显示琴键、吉他指板、谱面、和弦、转位和匹配调式。插件本身不发声。用 Cubase 16 的乐器堆栈，可以让 Kontakt 发声，同时让 Chordior 分析同一次演奏或同一个 MIDI 片段。

[离线安装包](https://github.com/met-tk/Chordior/releases/download/v2.1.0/Chordior-Monitor-VST3-Setup-1.5.0-x64.exe) · [SHA-256 校验值](https://github.com/met-tk/Chordior/releases/download/v2.1.0/SHA256SUMS.txt) · [使用说明](docs/使用说明.txt)

## 从旧版升级

1.5.0 只注册 **Chordior Monitor** 乐器，保留原乐器的插件标识和工程状态格式。已有的乐器实例可以继续使用。

**旧工程里用过 Chordior Monitor FX 的用户请先迁移。** 在旧版仍可用时，备份工程，在工程副本中按下文配置乐器堆栈。确认乐器版收到音符后，从音频插入槽移除旧 FX 并保存副本。安装器不会改写工程或将效果器实例转换为乐器。直接升级后，仍引用旧 FX 的工程可能提示缺少插件。

## 安装、更新与卸载

退出正在使用插件的宿主，运行 `Chordior-Monitor-VST3-Setup-1.5.0-x64.exe`。首次安装默认选中公共目录。已有一份安装时，安装器优先选中它。请在同一位置更新。

![从 1.4.0 升级到纯乐器版，右下角向上箭头用于更新](docs/manager.png)

| 安装范围 | Windows 标准目录 |
| --- | --- |
| 所有用户，显示器图标 | `%CommonProgramFiles%\VST3`，通常为 `C:\Program Files\Common Files\VST3` |
| 当前用户，人像图标 | `%LOCALAPPDATA%\Programs\Common\VST3` |

- **安装或更新**　点击右下角的向下箭头或向上箭头。写入公共目录时，Windows 可能请求管理员权限。若安装器重新打开，请核对位置后再确认操作。
- **修复或卸载**　同版本可用扳手修复。卸载时点击垃圾桶，再点红色对勾确认。按 Esc 可取消确认。
- **多个副本或文件占用**　先检查两处目录。若两个位置都有插件，仅卸载不再需要的一份。切换安装范围不会移动文件。若提示文件占用，请关闭宿主后再重新检测。

安装器校验每个文件的 SHA-256，再替换选定位置的 `Chordior Monitor.vst3` 文件夹。遇到无法识别的文件会暂停操作。安装器不修改其他插件或宿主的扫描缓存。安装完成后，重启宿主或重新扫描 VST3，再从 **VST 乐器** 列表搜索 `Chordior Monitor`。

手动安装可解压 [VST3 压缩包](https://github.com/met-tk/Chordior/releases/download/v2.1.0/Chordior-Monitor-1.5.0-VST3-only-Windows-x64.zip)，把完整的 `Chordior Monitor.vst3` 文件夹放到一个[标准插件目录](https://steinbergmedia.github.io/vst3_dev_portal/pages/Technical%2BDocumentation/Locations%2BFormat/Plugin%2BLocations.html)。手动升级时先把旧包移到扫描目录之外备份，避免新旧文件混在一起。编辑器随包提供，无需另装组件。

## 在 Cubase 16 中跟随 Kontakt

1. 在现有 Kontakt 乐器轨下方添加一条 **Chordior Monitor** 乐器轨。
2. 选中这两轨，保持 Kontakt 在上。右键选择「移动选定轨道 → 到新乐器堆栈」。参见 [Steinberg 从现有轨道创建堆栈的步骤](https://www.steinberg.help/r/cubase-pro/16.0/en/cubase_nuendo/topics/vst_instruments/vst_instruments_instrument_stacks_creating_from_tracks_t.html)。
3. 展开堆栈，确认要共同演奏的 MIDI 片段位于**堆栈主轨**。如果片段仍在 Kontakt 子轨，将它移到主轨的同一时间位置，避免在两处重复播放。主轨的 MIDI 会送往所有层，子轨上的片段仅送往该层。堆栈还会汇总各层的音频，原工程使用多路输出时请核对混音路由。详见 [Steinberg 乐器堆栈说明](https://www.steinberg.help/r/cubase-pro/16.0/en/cubase_nuendo/topics/vst_instruments/vst_instruments_instrument_stacks_c.html)。
4. 实时弹奏时，在主轨选择键盘输入并启用监听或录音预备。回放时，从片段第一个音符之前开始播放。两种用法都无需额外的 MIDI 转发轨。

**判断是否收到音符**　「回放中」只表示宿主正在播放。出现「回放 4」时，插件已经收到四个正在发声的音符。顶栏的短柱标出音高与力度，琴键和指板会同步高亮。

![Chordior Monitor 收到四个音符并识别出 C Maj7](docs/monitor.png)

### 能弹琴，但播放片段时两层都没反应

先确认片段位于主轨、片段和两层都没有被静音，音高与力度落在各层的 [MIDI 修改器范围](https://www.steinberg.help/r/cubase-pro/16.0/en/cubase_nuendo/topics/vst_instruments/vst_instruments_instrument_stacks_midi_modifiers_r.html) 内。若刚把现有轨道转成堆栈，可**另存工程副本，关闭并重新打开副本**，再播放同一段。在 Cubase Pro 16.0.5 的实测工程中，仅另存后仍然无声，重新打开后 Kontakt 恢复电平，Chordior 也能识别 C Maj7 和 C Maj9。这个办法只在特定工程中验证过。[Steinberg 论坛也有类似反馈](https://forums.steinberg.net/t/c16-no-way-to-convert-existing-instrument-tracks-structure-to-new-instrument-stack/1046111/18)。

- **顶栏有音符，琴键没变化**　查看图钉是否冻结了当前分析。再次点击即可跟随演奏。
- **从长音中间开始时没有显示**　插件只能处理宿主实际送达的音符。长音是否补发取决于宿主的 MIDI 追溯设置。插件不会读取未播放的音符、编辑器选区或从音频波形推算音符。
- **Cubase 报告包内 DLL 无效**　检查「编辑 → 设置 → 插件 → 高级 → VST 2 支持」中的 [VST2 搜索路径](https://www.steinberg.help/r/cubase-pro/16.0/en/cubase_nuendo/topics/settings_dialog/settings_dialog_plug_ins_advanced_tab_r.html)，避免把 VST3 目录当成 VST2 搜索目录。保留插件包内的依赖文件。

## 实现与兼容性

- `src/monitor.cpp` 注册单个 `Instrument|Tools` 乐器类，CID 为 `49E71FB2BB7640C6BC88A245A210BE72`。接收 16 个 MIDI 通道，按采样位置处理音符和控制器事件，音频输出保持静音，不向下游重发 MIDI。
- `src/note_state.h` 跟踪同音重叠、不同通道、音符 ID 和延音踏板，最多跟踪 4096 个按住的声部。停止回放或跳转时清理旧状态，停播时仍可接收现场演奏。只有宿主设置了 [kIsLive](https://steinbergmedia.github.io/vst3_doc/vstinterfaces/structSteinberg_1_1Vst_1_1Event.html) 的输入才会标为实时演奏。
- `src/view.cpp` 在宿主进程内创建插件面板，打开时启动随包的 `ChordiorView.exe`。Qt 离屏绘制界面，`editor/embedded_input.py` 接收宿主转交的输入，`editor/raster.py` 和 `src/editor_surface.h` 通过共享内存传递完整画面。音频线程不参与绘制。宿主若禁止子进程，编辑器将无法启动。
- `src/session.h` 和 `editor/bridge.py` 为每个实例维护独立的音符快照。界面每 8 毫秒轮询一次，同一处理块内结束的短音可显示约 35 毫秒。清空操作解除冻结并清除已识别的音符，不会给其他乐器发送停音指令。
- 工程保存主题、手动选音、主调和独立对照。临时演奏音符不写入工程。状态上限为 64 KiB，超出时保留上一次有效状态。编辑器构建时复用相邻 `chordior-windows` 中的界面、图标与乐理代码，发行包可独立运行。

## 构建与验证

在本目录执行。使用已有的 Windows x64 Python、Git、Visual Studio 2022 C++ 工具、Windows SDK、CMake 3.25 或更高版本，以及 .NET Framework 4.8 x64 编译器。项目依赖安装在本地虚拟环境中。

```powershell
py -3.7 -m venv .venv
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -r requirements.txt
& $python -B tools/build.py
```

构建脚本将 [Steinberg VST3 SDK 3.8.1](https://github.com/steinbergmedia/vst3sdk/tree/v3.8.1_build_84) 的必要源码和子模块放到 `.tools/`，校验版本后编译。SDK 的 MIT 许可随包保留。中间文件写入 `build/`，安装器、压缩包和 SHA-256 校验文件写入 `dist/`。构建不会安装插件。若源码与已有编译结果一致，可加 `--package-only` 重新验证和打包。

构建会运行四档界面缩放测试、编辑器自检、原生音符状态测试、Steinberg validator、隐藏测试宿主和安装器测试。测试覆盖插件类、静音输出、MIDI 演奏与延音、窗口交互、状态恢复和安装维护。测试宿主不启动 Cubase 或 Kontakt。实际工程的堆栈路由需另行验证。

若需在桌面上检查窗口命中和点击行为，可使用可见测试宿主。

```powershell
$module = (Resolve-Path -LiteralPath 'dist/Chordior Monitor.vst3/Contents/x86_64-win/Chordior Monitor.vst3').Path
& 'build/native/bin/Release/host_test.exe' $module --visible-check
```

若仅重新构建离线安装包，请在已生成同版本压缩包和校验文件后执行以下命令。测试使用项目内的临时目录。

```powershell
& $python -B tools/build_manager.py --setup --test
& $python -B tools/build_manager.py --setup
```

如需复测 1.4.0 的升级路径，可用 `tests/upgrade.ps1 -PreviousSetup <原版安装包路径>` 指定单独保存的 1.4.0 安装包。脚本先核对旧包哈希，再在项目临时目录模拟有安装清单和手动复制两种情况，验证旧效果器移除、文件完整性和卸载。正常构建无需保留旧安装包。
