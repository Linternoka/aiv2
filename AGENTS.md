# AGENTS.md — aiv2

Windows 专属的本地 Python CLI，调用本机原版 A.I.VOICE2 Editor 2.15.1 的引擎，从文本编译 `.aieprojx`、改重音/停顿/文本/角色/参数并合成或导出音频。常用参数、ops 和 batch 清单见 [README.md](README.md)，全部选项见 `--help`。这里只写改代码时必须知道的事。

## 前提与边界

- 要用真实功能，A.I.VOICE2 Editor 2.15.1 必须已安装、正在运行并完成认证。aiv2 不启动/登录编辑器，也不修改安装目录；不要绕过验证。
- 不提交原版程序、引擎 DLL、声库、授权文件、许可证字符串、认证状态、本机绝对路径/用户名，或生成的 WAV、`.aieprojx` 运行产物。`tests/fixtures/` 是小型测试样本，只按需要增加。
- 许可 AGPL-3.0（[LICENSE](LICENSE)）。`ai_Talker_*` 等 ABI 与音频回调契约的公开参考是 [CyanYuzu/AIVoice2-Bridge](https://github.com/CyanYuzu/AIVoice2-Bridge)；改写相关内容时保留出处。
- 只改任务相关文件。没有明确请求，不 `git add`、commit 或 push。

## 命令

从仓库根运行，`python` 指 Python 3.10+：

```powershell
python -m unittest discover -s tests -v          # 54 个，其中 8 个集成测试默认 skip；不连接 Editor
python -m unittest tests.test_ops tests.test_audio tests.test_cli -v   # 离线单测（46 个）
$env:AIV2_E2E = '1'; python -m unittest tests.test_integration -v   # 需正在运行的 Editor
python -m aiv2 doctor --compact                  # 检查版本、引擎 SHA、认证
python -m aiv2 --help
```

- 默认测试必须离线：不要删 `test_integration.py` 的 `AIV2_E2E` 开关，也不要让纯函数测试去开 `EngineSession`。
- 集成测试需要真实 Editor；没跑就说「未验证」，Editor 没开/未认证是环境限制，不当作代码失败。不要为了跑测试去改 Editor 目录或认证状态。
- 没有 CI；本地验证后给结果。改 CLI 选项、ops 或 manifest 字段时同步改 README。

## 架构不变量

- `aiv2/engine.py` 是唯一接触 `aitalk_engine.dll` 的模块（ctypes）。认证只读运行中 Editor 的许可上下文，不打印、不写盘。其余模块不应直接碰引擎或编辑器。
- `aiv2/project.py` 管 `.aieprojx` 和 ops；重音、停顿等变换尽量保持纯函数并可用固定样本离线测。只实现有样本/实测支撑的 op，不从字段名猜语义。
- `aiv2/audio.py` 管 PCM 裁剪、增益、静音拼接与 ffmpeg 编码；纯函数要能离线测。ffmpeg 是可选的，只有非 WAV、重采样或立体声才需要；WAV 48k 单声道不依赖它。ffprobe 可选，仅用于读编码后时长/声道；缺失时用 PCM 帧长并写 `duration_source: "pcm"` 的 warning。
- `aiv2/cli.py` 的 stdout 只允许 `_emit()` 写的一个 JSON 对象（`--help`/`--version` 除外）；错误走 `Aiv2Error` + `{"ok":false,"error":{"code","message"}}`，退出码 2；意外错误 1，traceback 仅在 `AIV2_DEBUG=1` 时输出到 stderr。成功 0。argparse 的 `_ArgumentParser.error` 也抛 `Aiv2Error("E_ARG")`，别改回普通 ArgumentParser。
- 用标准库。新依赖要能明确说明必要性并单独确认。写工程/音频要经临时文件原子替换；输出默认拒绝覆盖，`--force` 才覆盖。
- 一个进程只能初始化/认证一次 EngineSession（库本身的限制）；CLI 每命令一个进程。不要在同一个进程里反复 `EngineSession().open()`。
- `export` 会重新合成并套用 PCM 处理；`render` 保持旧的逐块 WAV 接口，两者共用 `_synthesize_one` / `audio.write_wav`。改合成或写盘路径时两边都要测。
- `apply_ops` 在 `copy.deepcopy(doc)` 上执行，全部成功后才整体写回；`_op_param` 先校验再改 block。不要让后续 op 失败时留下半改的 `doc`。

## 已知坑（实测）

- `doctor` 的 `engine_supported` 以 `aitalk_engine.dll` SHA-256 `711aa449…15c17` 为准；这只能在 2.15.1.0 上验证过。升级 Editor 后先重测，不要照用偏移/字段。
- `imkana.header.encryption="plain"` 时 `body` 必须是对象；`"basic"` 时 `body` 必须是 base64 字符串。2.15.1 的编辑器和引擎都接受 plain，文件可被编辑器重新打开。
- 插入 short/long 停顿会让后面的 `accents[].begin` 与 `controls[].position` 一起 +1；任何长停顿（`any`）不插 timeline token，改在 controls 加 `(SILENCE msec=...)`。`none` 的还原只在离线单测中验证，没有 GUI 对照。
- 编辑器保存过的 `imkana` 的 `controls` 带 `(VOLUME abslevel=…)`、`(RATE absspeed=…)`、`(PITCH…)`、`(EMPH…)`、`(STYLE color=…)`。这些标签会盖过传给 `talkByImKana` 的 TalkerConfig：只改 `tuning.slider` 不会改变声音（已修复：`_rebase_controls` 把等于旧全局基准的标签改到新值）。新编译的 plain 工程没有这些标签，靠 config 生效。改参数逻辑时保持两种工程都有效。
- `controls` 是状态式，写入后一直生效到下一个同类标签；`phrase_param` 因此在下一个アクセント句写回原值。`param` 在 `phrase_param` 之后执行时，**不能只改 `sentences[0].controls[0]`**：要跨所有句/位置把等于旧基准的标签改成新基准，保留不等于旧基准的逐句覆盖（含 STYLE 的逐分量处理）。`STYLE` 必须带完整 J/A/S/C；`(SILENCE …)` 可与其他标签同处一个 position，更新时要保留。`phrase_param` 缺少 baseline 时按 `_effective_base` 回退角色默认值，并在下一句写恢复标签（跨句时检查下一句已有的显式标签，勿覆盖）。
- `param` / `phrase_param` 的数值先 `_as_float`（拒绝 bool/非数字/越界 ±1000）；style 只允许 `_style_ids` 的 id，值 0..1 按 2 位小数保存。`phrase_param` 必须显式给 `accent`。改这些校验时保持错误码 `E_OP`。
- `text` / `voice` 用引擎重新编译整个 block，会重置该 block 的重音、停顿和逐句调声。`voice` 未给参数时用新角色默认值，`text` 保留原 `tuning.slider`（未明确给的字段回退到角色默认）。
- `python -m aiv2`（或直接 Python 入口）传 `--ops` 含引号的 JSON 可靠；`bin/aiv2.cmd` 在 PowerShell 下传 JSON 会掉引号，用 `--ops-file`。
- `export` 的 `timings`/SRT 按处理后的 PCM 帧数算，不含有损编码的延迟；`encoded_duration_seconds` 来自 ffprobe，缺失时回退 PCM 长度并带 `duration_source`/warning。`--gain-db` 限定 -120..120，超出 16-bit 会削波并上报 `clipped_samples`。`--blocks` 在 export 可重复给出（`action="append"`）。
- `export` 写任何文件前先做路径预检：拒绝以点/空格结尾的 Windows 路径段、把已存在目录当目标、`--out-dir` 是文件、`--report` 空串，并把 export 路径上的目录/写入 `OSError` 包成 `Aiv2Error`（`audio.write_wav`/`encode_to`、`_atomic_text`）。其它旧命令（render/batch）的个别写盘点仍可能 E_INTERNAL。SRT cue 文本会去掉空行。改输出路径逻辑时保持这些行为。
- 逐句参数没有独立 provenance：`_rebase_controls` 用“值 == 旧全局基准”判断继承。因此局部覆盖若等于基准值（设置时或之后碰值）会被当成继承，后续 `param` 会带走它，与相反顺序不一定等价；README 已写明，不要再声称所有顺序完全等价。要彻底解决需在项目里存 metadata，未做。
- `text`/`voice` 重编译只替换已知 block 字段，未知附加字段保留；`text` 另保留 `characterForReconstruction` 与未知 tuning 字段，`voice` 用新角色默认重建。`_recompile_block(session, *, text, character, params, encoding)` 不再收 block 参数。
