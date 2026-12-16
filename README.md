# Chordior & Vox 音乐理论与声乐训练套件

> **AI-driven by: taketo**  
> Chordior 可以从钢琴和吉他选音中识别和弦、比较调式，也可以在宿主中跟随 MIDI 演奏与回放。Vox 用于 Android 声乐训练。

[下载 Windows 桌面版](https://github.com/met-tk/Chordior/releases/download/v2.1.0/Chordior-Windows-x64.exe) · [安装 Chordior Monitor 1.5.0 VST3](https://github.com/met-tk/Chordior/releases/download/v2.1.0/Chordior-Monitor-VST3-Setup-1.5.0-x64.exe) · [查看 v2.1.0 更新](https://github.com/met-tk/Chordior/releases/tag/v2.1.0) · [Android 下载](https://github.com/met-tk/Chordior/releases/tag/v2.0.0)

![Chordior & Vox Hero Banner](./docs/images/hero-banner.png)

---

## 项目目录

```text
Chordior/
├── chordior-windows/     # Windows 桌面工作站，内置实录音色、MIDI 输入与和弦进行工坊
├── chordior-vst3/        # Chordior Monitor，Windows x64 VST3 乐器
├── chordior-android/     # 主项目 - Android 移动端与定制 Web PWA (Flutter / Kotlin SoundPool & AudioTrack)
├── vox-android/          # 附属项目 Vox - 仅 Android 声乐音域与视唱练耳 (Flutter / 48 复音 / Yin 基频提取)
├── docs/
│   └── images/           # 仓库文档架构图、波形管线图与桌面端预览图
└── README.md             # 根仓库总览文档
```

---

## 构建入口

| 子工程目录 | 项目归属 | 目标平台 | 核心技术栈 | 独立构建入口 | 详细文档 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| [`chordior-windows/`](./chordior-windows/README.md) | Chordior | Windows 桌面端 | Python · PyQt5 · NumPy · WASAPI · WinMM | `python -m PyInstaller --noconfirm Chordior.spec` | [Windows 端文档](./chordior-windows/README.md) |
| [`chordior-vst3/`](./chordior-vst3/README.md) | Chordior Monitor 1.5.0 | Windows x64 VST3 乐器 | C++17 · VST3 SDK · PyQt5 · WPF | `python -B tools/build.py` | [安装和乐器堆栈](./chordior-vst3/README.md) |
| [`chordior-android/`](./chordior-android/README.md) | 主项目 Chordior | Android (保留 `web/` 构建) | Flutter · Dart · Provider · Kotlin SoundPool · WebAudio | `flutter build apk --release` | [Android 端文档](./chordior-android/README.md) |
| [`vox-android/`](./vox-android/README.md) | 附属项目 Vox (`v1.4.0`) | 仅 Android | Flutter · Dart · 48 复音采样引擎 · Yin 实时音高识别 | `flutter build apk --release` | [Vox 专项文档](./vox-android/README.md) |

---

## 实机界面预览

### 1. Chordior Windows 桌面端工作台

![Chordior Windows 钢琴、指板与匹配调式](./chordior-windows/docs/workspace-dark.png)

[查看多个调式的顺阶和弦对照](./chordior-windows/docs/comparisons.png) · [连接 MIDI 键盘](./chordior-windows/README.md#连接-midi-键盘) · [实录音色及授权](./chordior-windows/assets/samples/CREDITS.md)

<details>
<summary>查看更多历史实机运行截图 (Windows 深色主题与和弦/指板视图)</summary>

<p align="center">
  <img width="900" alt="Chordior Desktop Dark UI" src="https://github.com/user-attachments/assets/109282e6-8f6b-442a-8611-627d677a4dc6" />
</p>
<p align="center">
  <img width="900" alt="Chordior Fretboard & Studio View" src="https://github.com/user-attachments/assets/605888a9-4930-40f1-accf-43a6ffffc9df" />
</p>

</details>

### 2. Chordior Monitor VST3 乐器

在 Cubase 16 中，将 Kontakt 与 Chordior Monitor 放进同一个乐器堆栈，把 MIDI 片段放在堆栈主轨。Kontakt 负责发声，Chordior 显示音符、和弦与调式。旧工程如果使用过 Monitor FX，请先阅读[升级说明](./chordior-vst3/README.md#从旧版升级)。

![Chordior Monitor 识别 C Maj7](./chordior-vst3/docs/monitor.png)

### 3. Chordior Android 移动端

<p align="center">
  <img width="360" alt="Chordior Android Portrait UI" src="https://github.com/user-attachments/assets/026dc719-24ce-4602-80aa-57785f61c9a7" />
</p>

### 4. Vox Android 声乐训练端

详见 [`vox-android/README.md`](./vox-android/README.md)：集成多组男声/女声/美声/流行人声音域色带、SPN 与 Yamaha 记谱切换、`Leland.otf` 专业五线谱渲染、16kHz Yin 实时麦克风基频提取及 48 复音低延迟交互钢琴。

---

## 构建与测试

各项目的环境要求与测试命令见上方文档。构建 VST3 时需保留相邻的 `chordior-windows` 目录，插件会复用其中的界面、乐理代码和图标。打包后可独立安装。两个 Android 项目可以分别构建。

<details>
<summary>查看 v2.0.0 的项目结构和音频架构图</summary>

![v2.0.0 三端项目结构](./docs/images/architecture-topology.png)
![v2.0.0 音频与乐理架构](./docs/images/audio-dsp-architecture.png)

</details>

## 下载与校验

- [Windows 和 VST3 发行包](https://github.com/met-tk/Chordior/releases/tag/v2.1.0) · [SHA-256 校验值](https://github.com/met-tk/Chordior/releases/download/v2.1.0/SHA256SUMS.txt)
- [Chordior Android 1.0.0](https://github.com/met-tk/Chordior/releases/download/v2.0.0/Chordior-Android-v1.0.0.apk) · [Vox Android 1.4.0](https://github.com/met-tk/Chordior/releases/download/v2.0.0/Vox-Android-v1.4.0.apk)
