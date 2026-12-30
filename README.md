# aiv2

A.I.VOICE2 Editor 2.15.1 的命令行工具：从文本生成 `.aieprojx`，查看或修改重音、停顿、句尾語尾和声学参数，管理用户词典，直接合成或导出 WAV / FLAC / MP3 / OGG / Opus / M4A。

![License: AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-blue.svg)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)
![Platform: Windows](https://img.shields.io/badge/platform-Windows-lightgrey.svg)
![A.I.VOICE2 Editor 2.15.1.0](https://img.shields.io/badge/A.I.VOICE2-2.15.1.0-orange.svg)

![aiv2 终端输出示例：运行 python -m aiv2 voices --compact 后列出两个声线](docs/images/voices.png)

> 非官方项目，与 AI, Inc. 无关。仓库不含原版程序、声库或许可文件；需要已安装并登录的原版编辑器。

## 要求

- Windows 10/11 x64；需要 A.I.VOICE2 Editor **2.15.1.0**。
- 原版编辑器正在运行并已完成登录。aiv2 不启动、不登录编辑器，也不修改安装目录。
- Python 3.10+，核心只依赖标准库。
- 已验证的声库：`琴葉 茜(NV)`（`akane`）、`琴葉 葵(NV)`（`aoi`）；支持 `standard` 和 `kansai`。其他角色未在本机验证。
- 非 WAV、重采样或立体声导出需要 `ffmpeg`；仅导出 48 kHz 单声道 WAV 时不需要。`ffprobe` 可选。

## 快速开始

从仓库根目录运行，无需安装：

```powershell
python -m aiv2 doctor --compact
python -m aiv2 voices --compact
```

`doctor` 返回的 `ready` 和 `engine_supported` 都为 `true` 后再继续。也可以 `pip install -e .` 后使用 `aiv2` 命令。

```powershell
$work = Join-Path $env:TEMP 'aiv2-demo'
python -m aiv2 new --text 'おはようございます。' --voice akane --out "$work\base.aieprojx" --compact
python -m aiv2 inspect "$work\base.aieprojx" --compact
python -m aiv2 edit "$work\base.aieprojx" --out "$work\edited.aieprojx" --ops-file examples\ops_example.json --compact
python -m aiv2 render "$work\edited.aieprojx" --out-dir "$work\wav" --compact
python -m aiv2 export "$work\edited.aieprojx" --out-dir "$work\final" --layout both --format mp3 --trim-silence --gap-ms 250 --srt --compact
```

## 命令

| 命令 | 作用 |
| --- | --- |
| `doctor` | 检查编辑器、引擎、认证和 ffmpeg 状态 |
| `voices` | 列出已安装声线和默认参数 |
| `inspect` | 读取工程的句子、アクセント句、停顿与参数 |
| `new` | 用文本编译一个单块工程 |
| `edit` | 修改重音、停顿、参数、文本、声线，或拆分/合并文本块 |
| `render` | 合成 48 kHz 单声道 WAV |
| `export` | 导出多格式成品，可合并、裁剪、加字幕 |
| `batch` | 按清单批量生成工程和音频 |
| `dict` | 查看、校验、增删编辑器的单词／短语／记号词典（`user.wdic`／`user.pdic`／`user.sdic`），三类词典都会在编译时加载 |

所有命令支持 `--compact`（单行 JSON），完整选项见 `python -m aiv2 <command> --help`。

## 文档

- 详细用法（ops、词典、导出、批量、错误码、已知限制）：[docs/使用说明.md](docs/使用说明.md)
- 开发与维护约定：[AGENTS.md](AGENTS.md)
- 许可证：[LICENSE](LICENSE)

## 许可证与致谢

本项目按 [GNU Affero General Public License v3.0](LICENSE) 发布。`ai_Talker_*` 等接口的调研参考了 [CyanYuzu/AIVoice2-Bridge](https://github.com/CyanYuzu/AIVoice2-Bridge)（AGPL-3.0），未复制其二进制或原厂代码。A.I.VOICE 是 AI, Inc. 的产品，本项目非官方，不包含其程序、声库或许可文件。
