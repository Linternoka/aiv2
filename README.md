# aiv2

A.I.VOICE2 Editor 2.15.1 的本地命令行工具：从文本生成 `.aieprojx`，查看并修改重音、停顿和声学参数，直接合成或导出 WAV / MP3 / FLAC / OGG / Opus / M4A。除 `-h`/`--help`/`--version` 外，所有命令（包括命令行用法错误）都输出一个 JSON 对象，方便脚本和 agent 调用。

> 非官方项目，与 AI, Inc. 无关。仓库不含原版程序、声库或许可文件；需要你本机已有合法安装并登录的原版编辑器。许可证见 [LICENSE](LICENSE)，致谢见文末。

## 要求

- Windows 10/11 x64；在 A.I.VOICE2 Editor **2.15.1.0** 上验证（`aitalk_engine.dll` SHA-256：`711aa449c58754bd89402093e077695e8e6175159623c8cf063b979aa3515c17`）。
- **原版 A.I.VOICE2 Editor 正在运行，并已完成正常登录/认证**。aiv2 不启动、不登录编辑器，也不修改安装目录。
- Python 3.10+（核心只用标准库）。已装声库：`琴葉 茜(NV)`＝`akane`，`琴葉 葵(NV)`＝`aoi`。目前只支持 standard 日语。
- `export` 遇到非 WAV 格式、重采样或立体声时调用 `ffmpeg`（需在 PATH）。`ffprobe` 是可选的，有它时用于读取编码后的时长/声道；缺失或失败时回退到 PCM 帧长并写 warning（`duration_source: "pcm"`）。只导出 WAV 48 kHz 单声道时不依赖 ffmpeg。`doctor` 的 `ffmpeg`/`ffprobe` 字段会告诉你是否可用。

## 快速使用

从仓库根目录运行（无需安装）：

```powershell
python -m aiv2 doctor --compact
python -m aiv2 voices --compact
```

`doctor` 返回的 `ready` 和 `engine_supported` 都为 `true` 再继续。也可以 `pip install -e .` 后用 `aiv2` 命令。完整命令：`doctor`、`voices`、`inspect`、`new`、`edit`、`render`、`export`、`batch`（`python -m aiv2 --help`）。所有命令都支持 `--compact`（单行 JSON），**建议 agent 带上**。

```powershell
$work = Join-Path $env:TEMP 'aiv2-demo'
python -m aiv2 new --text 'おはようございます。' --voice akane --out "$work\base.aieprojx" --compact
python -m aiv2 inspect "$work\base.aieprojx" --compact
python -m aiv2 edit "$work\base.aieprojx" --out "$work\edited.aieprojx" --ops-file examples\ops_example.json --compact
python -m aiv2 render "$work\edited.aieprojx" --out-dir "$work\wav" --compact
python -m aiv2 export "$work\edited.aieprojx" --out-dir "$work\final" --layout both --format mp3 --trim-silence --gap-ms 250 --srt --compact
```

`render` 用引擎 `ai_Talker_talkByImKana` 直接合成 48 kHz / 单声道 / 16-bit WAV；默认输出 `block_000.wav`、`block_001.wav`…。它与编辑器「書き出し」的时长差约 6–7 ms，不保证逐字节相同。`export` 是更完整的导出层，见下文。

### ops：改重音、停顿、参数

`edit` 接收 JSON 数组：`--ops-file ops.json`（推荐）、`--ops '<json>'` 或 `--ops -`（stdin）。下面是一个完整示例：

```json
[
  {"op":"accent","block":0,"sentence":0,"accent":0,"up":2},
  {"op":"pause","block":0,"sentence":0,"before_accent":1,"kind":"short"},
  {"op":"param","block":0,"speed":1.2,"pitch":1.05,"styles":{"J":0.1}},
  {"op":"phrase_param","block":0,"sentence":0,"accent":1,"speed":1.1,"styles":{"J":0.2}}
]
```

下标都用 0 起的 `index`，先用 `inspect` 看 `blocks[].sentences[].accents[]` 与 `timeline[]`。

- **accent**：`up` 是新的 `accentUp`，范围 0..该アクセント句的モーラ数。实测 `accentUp` 3→2 会把该句音高线从低-低-高改为低-高-高。
- **pause**：`before_accent` 是 0 起的 accent 句下标（必须 `1..len(accents)-1`，在该句前放停顿）。`kind`：
  - `short`：timeline 插入 `{"type":"pause","pause":"_1"}`，并改前一个 accent 的 `bound` 与后续 `begin`；
  - `long`：`_2`；
  - `any` + `ms`（80..120000）：不改 timeline，在 `controls` 的对应 position 加 `(SILENCE msec=ms)`；
  - `none`：删除该边界已有的 pause / SILENCE。此还原逻辑只有离线单测验证，未单独做编辑器 GUI 对照。
  已有 pause 时新值会替换旧值。
- **param**：只改给出的键并写进 `tuning.slider`：`volume`、`speed`、`pitch`、`emph`，以及 `styles`（已知 id，强度 0..1；按两位小数保存）。数值须有限且绝对值小于 1000；类型/范围不对会在 `edit` 时返回 `E_OP`。对编辑器保存过的工程，也会同步更新 `imkana` 开头已有的 `(VOLUME…)`、`(RATE…)` 等控制标签——否则这些标签会盖住 `tuning.slider`，改参数后合成结果不变。如果此 block 已有 `phrase_param` 写的局部覆盖/恢复标签，等于旧全局值的标签会跟着改到新全局值，其余局部覆盖保留。这套机制按数值判断继承关系：局部覆盖若恰好等于当时的全局值或之后与全局值相等，会被视为继承，后续改全局会随之变化；因此这种同值场景不保证与相反顺序等价。`speed` 的时长影响已实测；其他键走同一条路，未逐个做听感对照。
- **phrase_param**：只影响指定的アクセント句（必须给 0 起 `accent` 下标；也可用 `phrase` 别名）。可给 `volume`、`speed`、`pitch`、`emph`、`styles`（`styles` 中没给的 id 沿用该句生效值，输出始终是完整 J/A/S/C）。它在该句开始时写入 `controls` 覆盖值，并在下一个アクセント句开始时恢复原值；若下一句已有自己的显式值，则保留它。多个 `phrase_param` 按顺序改同一 block 时，最晚的应用到最终状态。实测只把第二アクセント句的 `speed` 设为 1.4：整句 3.3905s → 3.3343s；若速度一直持续到句尾则会是约 3.03s。**逐句值存放在 `imkana` 的 `controls` 里，CLI 合成已实测生效；编辑器界面如何显示这些值未验证。**
- **text**：用给出的文本重新编译这个 block（保留角色和现有 `tuning.slider` 参数）。**重编译会重置该 block 的全部重音、停顿和逐句参数改动。**
- **voice**：换角色并重新编译（使用新角色默认参数；同时给出的 `volume/speed/pitch/emph/styles` 会覆盖默认值，其余同 `text`）。同样会重置该 block 的调声改动。

改文本、换角色各是一份单独的 ops（放在同一数组的后段会按顺序重编译，覆盖前面的调声改动）：

```json
[{"op":"text","block":0,"text":"おはようございます。"}]
```

```json
[{"op":"voice","block":0,"voice":"aoi"}]
```

`edit` 默认不覆盖输入，`--out` 已存在时也要换路径或加 `--force`；`--encoding keep|plain|basic` 默认 keep。ops 的语义/下标/数值错误返回 `E_OP`；ops JSON 不合法是 `E_ARG`，声线错误是 `E_VOICE`，编译参数问题是 `E_PARAM`，block 没有 imkana 是 `E_IMKANA`。所有 ops 先在内存副本上执行，成功后才原子写盘；失败不会写出半截文件。重音、停顿和参数都只作用于一个 block 的 `imkana`（及对应的 `tuning` 字段）。不做词典编辑、句首/文末 `eos` 停顿、kansai，也不支持句尾「疑問？／断定！」。

### export：成品导出

`export` 按工程当前所有修改（重音、停顿、逐句参数、文本等）重新合成，再输出成品文件；它不会调用编辑器的导出菜单。

```powershell
python -m aiv2 export project.aieprojx --out-dir out --layout both --format mp3 --trim-silence --gap-ms 250 --write-text --srt --report out\report.json --compact
```

- `--blocks`：逗号分隔的块下标，默认全部；可重复给出（如 `--blocks 2 --blocks 0`），导出/合并按给出顺序。重复、越界或空列表返回 `E_ARG`。
- `--layout files`（默认）：每块一个文件，文件名 `block_000.<ext>`；`merged`：合成一个文件（默认 `merged.<ext>`，可用 `--merged-name` 改主体名）；`both`：两者都要。
- `--format`：`wav`（默认，16-bit PCM）· `flac` · `mp3` · `ogg`（Vorbis）· `opus` · `m4a`（AAC）。`--bitrate` 只给有损格式，缺省 mp3 192k / ogg 160k / opus 128k / m4a 192k。`--sample-rate` 默认 48000；`--channels 1` 默认，支持 2。
- `--trim-silence`：先按 `|样本| > --trim-threshold`（默认 400）找首尾，保留 `--trim-head-ms` 30、`--trim-tail-ms` 100，并做 `--trim-fade-ms` 8 的淡入淡出（与旧 `trim_voice.py` 的默认一致）。某块全静音会报 `E_SILENCE`。
- `--lead-ms` / `--tail-ms`：每块前后补静音；`--gap-ms`：合并时块与块之间补静音（默认 0）。`--gain-db`：所有块统一施加的 dB 增益（-120..120）；超出 16-bit 范围会削波并在 `warnings`、`clipped_samples` 中报告。时间类参数上限 3,600,000 ms。
- `--write-text`：每个输出音频旁写同名 `.txt` 台词；合并文本用换行连接。`--srt`：按合并时间轴写 `<merged-name>.srt`（一句 block 一个 cue，需 `merged` 或 `both`；cue 文本里的空行会被去掉，避免截断字幕）。
- `--report PATH`：把完整 JSON 报告另存一份（不能给空字符串）。stdout 的 JSON 始终包含 `files`、`merged`、`timings`（每块在合并文件里的起止秒）、`blocks`（原始/处理后时长）、`text_files`/`srt` 和 `warnings`；编码输出另带 `duration_source`（`frames`/`ffprobe`/`pcm`）。`total_speech_seconds` 是各块处理后的时长之和，包含 `--lead-ms`/`--tail-ms` 补的静音，不含 `--gap-ms`。
- 输出已存在默认拒绝，`--force` 覆盖；目标是目录、`--out-dir` 是文件、路径段以点/空格结尾等可预期问题会在合成前返回 `E_OUTPUT`/`E_ARG`。WAV 48 kHz 单声道（包括裁剪/留白/增益后）由 Python 直接写；非 WAV、重采样或立体声经由 ffmpeg。SRT/timings 由处理后的 PCM 帧数换算，不补编码器延迟，所以和最终有损文件的秒数可能有毫秒差。

### batch：多角色批量

```json
{
  "render": true,
  "blocks": [
    {"id": "greeting", "text": "おはようございます。", "voice": "akane"},
    {"id": "thanks", "text": "ありがとうございます。", "voice": "aoi", "speed": 1.1}
  ]
}
```

`python -m aiv2 batch manifest.json --out-dir out --compact` 会生成 `out\project.aieprojx` 和 `out\000_greeting.wav`、`001_thanks.wav`…（未给 id 则用 `block_000`）。顶层字段：`render`（`false` 或 `--no-render` 只建工程）、`out_dir`（`--out-dir` 优先）、`project`（默认 `out\project.aieprojx`）、`language`（只支持 `standard`）。每块可带 `id`/`text`/`voice`/`language`/`volume`/`speed`/`pitch`/`emph`/`styles`。输出已存在时默认拒绝，`--force` 覆盖。要格式转换、合并或裁静音，接着用 `export out\project.aieprojx ...`。

## 输出与退出码

- 除 `-h`/`--help`/`--version` 输出文本外，stdout 是一个 JSON：成功 `{"ok":true,...}`；可处理的错误（包括 argparse 用法错误）是 `{"ok":false,"error":{"code":"...","message":"..."}}` 并返回退出码 2。1 = 意外错误。
- `inspect` 的 `timeline[].index`、`accents[].index` 就是 ops 要用的下标；`accents[].moraText` 方便直接看每句读法；`sentences[].controls` 原样给出控制标签。
- stdout 是 UTF-8；`--compact` 适合模型读。出错时一般只需看 `error.code` / `message`。

常见 `error.code`：`E_ARG` 命令行/JSON/路径参数不合法；`E_OP` ops 语义或下标错误；`E_PARAM` 编译参数不合法；`E_VOICE` 未知声线；`E_PROJECT` / `E_PROJECT_NOT_FOUND` 工程损坏或不存在；`E_IMKANA` imkana 解码失败或 block 没有 imkana；`E_SILENCE` 裁静音时整块静音；`E_FFMPEG` 需要 ffmpeg 但 PATH 没有；`E_ENCODE` ffmpeg 编码失败/超时；`E_AUDIO` PCM 处理问题；`E_OUTPUT` 输出已存在、目标是目录或不可写；`E_EDITOR_NOT_RUNNING` / `E_EDITOR_NOT_AUTHENTICATED` 编辑器没启动/没认证；`E_ENGINE` / `E_ENGINE_AUTH` 引擎加载或认证失败；`E_INTERNAL` 未预期错误（退出码 1）。其余代码可在 `aiv2/*.py` 搜 `Aiv2Error`。

## 测试

```powershell
python -m unittest discover -s tests -v
```

默认跑 46 个离线测试，不会连接 Editor：`test_ops.py`（28）把 accent、short/long/any 与编辑器 GUI 样本逐字段对照，另测 remove/replace、`param` 同步、`phrase_param`、多句恢复、`param`↔`phrase_param` 混用、校验和事务性等；`test_audio.py`（6）测静音裁剪、淡入淡出、增益/削波、拼接和 WAV 写入；`test_cli.py`（12）测 argparse 错误 JSON、路径别名/目录目标预检、`--report` 空值、SRT 空行、码率和 gain 溢出等。`test_integration.py` 的 8 个测试需要原版编辑器正在运行并已认证，默认跳过；通过 `AIV2_E2E=1` 打开，覆盖编解码、compileToImkana、参数和逐句参数对渲染时长的实际影响、text/voice 重编译（含附加字段/元数据保留），以及 `export` 的 WAV 与 MP3 全流程；其中 MP3 用例在 PATH 没有 ffmpeg 时跳过。

```powershell
$env:AIV2_E2E = '1'
python -m unittest tests.test_integration -v
Remove-Item Env:AIV2_E2E
```

## 实现与限制

- `aiv2/engine.py` 用 ctypes 调 `aitalk_engine.dll` 的未公开导出；引擎初始化/认证需要原版编辑器当时已取得的许可证状态（只读进程内存，不打印、不落盘）。
- `aitalk_engine.dll` 是版本敏感的。`doctor` 的 `engine_supported:false` 表示哈希不是已验证版本；升级编辑器后先重测再使用。
- 一个 Python 进程只支持一次 EngineSession 初始化（库本身的状态）；CLI 每条命令起一个进程，所以没这个问题。
- 没有官方 API 文档；字段和导出签名来自对本机已安装程序的实测和静态分析。已保存的 `.aieprojx` 结构因编辑器版本可能变化。
- `imkana` 的 `controls` 是状态式：某个位置写入后一直生效到下一个同名标签。`phrase_param` 会自动在下一个アクセント句恢复原值；通过 `phrase_param` 产生的逐句参数只在 CLI 合成里验证过，编辑器 UI 回显未经 GUI 对照。`param` 会把等于旧全局基准的控制标签随新基准移动，保留逐句覆盖；新编译、没有这些标签的工程仍依赖 TalkerConfig。
- `text`、`voice` 通过引擎重新编译，不保留旧的アクセント／停顿／逐句调声；这是有意行为，避免旧注音对不上新文本。`text` 会保留该 block 的未知附加字段、`characterForReconstruction` 和未知 tuning 字段；`voice` 按新角色默认重建这些元数据。

## 致谢 / Credits

`ai_Talker_*`、`ai_TalkerConfig_*`、音频回调等接口和调用顺序的调查参考了 [CyanYuzu/AIVoice2-Bridge](https://github.com/CyanYuzu/AIVoice2-Bridge) 的公开文档与源码（AGPL-3.0）。没有复制其二进制或原厂代码。本项目按 [GNU Affero General Public License v3.0](LICENSE) 发布。A.I.VOICE 是 AI, Inc. 的产品；本项目非官方且不包含其程序、声库或许可文件。
