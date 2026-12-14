# aiv2

A.I.VOICE2 Editor 2.15.1 的本地命令行工具：从文本生成 `.aieprojx`，查看并修改重音、停顿和声学参数，并直接合成 WAV。所有命令输出一个 JSON 对象，方便脚本和 agent 调用。

> 非官方项目，与 AI, Inc. 无关。仓库不含原版程序、声库或许可文件；需要你本机已有合法安装并登录的原版编辑器。许可证见 [LICENSE](LICENSE)，致谢见文末。

## 要求

- Windows 10/11 x64；在 A.I.VOICE2 Editor **2.15.1.0** 上验证（`aitalk_engine.dll` SHA-256：`711aa449c58754bd89402093e077695e8e6175159623c8cf063b979aa3515c17`）。
- **原版 A.I.VOICE2 Editor 正在运行，并已完成正常登录/认证**。aiv2 不启动、不登录编辑器，也不修改安装目录。
- Python 3.10+（仅标准库）。已装声库：`琴葉 茜(NV)`＝`akane`，`琴葉 葵(NV)`＝`aoi`。v1 只支持 standard 日语。

## 快速使用

从仓库根目录运行（无需安装）：

```powershell
python -m aiv2 doctor --compact
python -m aiv2 voices --compact
```

`doctor` 返回的 `ready` 和 `engine_supported` 都为 `true` 再继续。也可以 `pip install -e .` 后用 `aiv2` 命令。完整命令：`doctor`、`voices`、`inspect`、`new`、`edit`、`render`、`batch`（`python -m aiv2 --help`）。所有命令都支持 `--compact`（单行 JSON），**建议 agent 带上**。

```powershell
$work = Join-Path $env:TEMP 'aiv2-demo'
python -m aiv2 new --text 'おはようございます。' --voice akane --out "$work\base.aieprojx" --compact
python -m aiv2 inspect "$work\base.aieprojx" --compact
python -m aiv2 edit "$work\base.aieprojx" --out "$work\edited.aieprojx" --ops-file examples\ops_example.json --compact
python -m aiv2 render "$work\edited.aieprojx" --out-dir "$work\wav" --compact
```

输出目录先建好（`new` 等会建立父目录）。`render` 用引擎的 `ai_Talker_talkByImKana` 直接合成 48 kHz / 单声道 / 16-bit WAV；默认输出 `block_000.wav`、`block_001.wav`…。与编辑器「書き出し」的时长差约 6–7 ms，不保证逐字节相同。

### ops：改重音、停顿、参数

`edit` 接收 JSON 数组：`--ops-file ops.json`（推荐）、`--ops '<json>'` 或 `--ops -`（stdin）。下面是一个完整示例：

```json
[
  {"op":"accent","block":0,"sentence":0,"accent":0,"up":2},
  {"op":"pause","block":0,"sentence":0,"before_accent":1,"kind":"short"},
  {"op":"param","block":0,"speed":1.2,"pitch":1.05,"styles":{"J":0.1}}
]
```

- 下标都用 0 起的 `index`，先用 `inspect` 看 `blocks[].sentences[].accents[]` 与 `timeline[]`。
- **accent**：`up` 是新的 `accentUp`，范围 0..该アクセント句的モーラ数。实测 `accentUp` 3→2 会把该句音高线从低-低-高改为低-高-高。
- **pause**：`before_accent` 是 0 起的 accent 句下标（必须 `1..len(accents)-1`，在该句前放停顿）。`kind`：
  - `short`：timeline 插入 `{"type":"pause","pause":"_1"}`，并改前一个 accent 的 `bound` 与后续 `begin`；
  - `long`：`_2`；
  - `any` + `ms`（80..120000）：不改 timeline，在 `controls` 的对应 position 加 `(SILENCE msec=ms)`；
  - `none`：删除该边界已有的 pause / SILENCE。此还原逻辑只有离线单测验证，未单独做编辑器 GUI 对照。
  已有 pause 时新值会替换旧值。
- **param**：只改给出的键并写进 `tuning.slider`：`volume`、`speed`、`pitch`、`emph`，以及 `styles`（J/A/S/C，强度 0..1）。`render` 会按 `tuning.slider` 设置引擎。`speed` 的时长影响已实测；其他键走同一路径，未逐个做听感对照。

`edit` 默认不覆盖输入，`--out` 已存在时也要换路径或加 `--force`；`--encoding keep|plain|basic` 默认 keep。校验失败返回 `E_OP`，不会写出半截文件。只做了重音、短语边界停顿、参数和 WAV 导出；不做词典编辑、句首/文末停顿、kansai。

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

`python -m aiv2 batch manifest.json --out-dir out --compact` 会生成 `out\project.aieprojx` 和 `out\000_greeting.wav`、`001_thanks.wav`…（未给 id 则用 `block_000`）。每块可带 `volume/speed/pitch/emph/styles`；`render:false` 或 `--no-render` 只建工程。输出已存在时默认拒绝，`--force` 覆盖。

## 输出与退出码

- stdout 永远是一个 JSON：成功 `{"ok":true,...}`；预期的可处理错误是 `{"ok":false,"error":{"code":"...","message":"..."}}` 并返回退出码 2。1 = 意外错误。
- `inspect` 的 `timeline[].index`、`accents[].index` 就是 ops 要用的下标；`accents[].moraText` 方便直接看每句读法。
- stdout 是 UTF-8；`--compact` 适合模型读。出错时一般只需看 `error.code` / `message`。

## 测试

```powershell
python -m unittest discover -s tests -v
```

默认只跑 `tests/test_ops.py` 的 9 个离线测试（把 accent、short/long/any 改动与 2026-12-15 的编辑器 GUI 输出逐字段对照，并测 remove/replace）；不会连接 Editor。`tests/test_integration.py` 的 3 个测试需要原版编辑器正在运行并已认证，默认跳过；要跑就设置 `AIV2_E2E=1`：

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

## 致谢 / Credits

`ai_Talker_*`、`ai_TalkerConfig_*`、音频回调等接口和调用顺序的调查参考了 [CyanYuzu/AIVoice2-Bridge](https://github.com/CyanYuzu/AIVoice2-Bridge) 的公开文档与源码（AGPL-3.0）。没有复制其二进制或原厂代码。本项目按 [GNU Affero General Public License v3.0](LICENSE) 发布。A.I.VOICE 是 AI, Inc. 的产品；本项目非官方且不包含其程序、声库或许可文件。
