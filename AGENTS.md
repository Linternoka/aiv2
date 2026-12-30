# AGENTS.md — aiv2

Windows 专属的 Python CLI，调用原版 A.I.VOICE2 Editor 2.15.1 的引擎，从文本编译 `.aieprojx`、改重音/停顿/文本/角色/参数并合成或导出音频。常用参数、ops 和 batch 清单见 [docs/使用说明.md](docs/使用说明.md)，全部选项见 `--help`。这里只写改代码时必须知道的事。

## 前提与边界

- 真实功能要求 A.I.VOICE2 Editor 2.15.1 已安装、正在运行并完成认证。aiv2 不启动或登录编辑器，也不修改安装目录。
- 不提交原版程序、引擎 DLL、声库、授权文件、许可证字符串、认证状态、个人绝对路径或用户名，以及生成的 WAV、`.aieprojx` 运行产物。`tests/fixtures/` 只按需要增加。
- 许可 AGPL-3.0（[LICENSE](LICENSE)）。`ai_Talker_*` 等 ABI 与音频回调契约的公开参考是 [CyanYuzu/AIVoice2-Bridge](https://github.com/CyanYuzu/AIVoice2-Bridge)；改写相关内容时保留出处。
- 只改任务相关文件；没有明确请求，不 `git add`、commit 或 push。

## 命令

从仓库根运行，`python` 指 Python 3.10+：

```powershell
python -m unittest discover -s tests -v          # 离线测试，不连接 Editor
$env:AIV2_E2E = '1'; python -m unittest tests.test_integration -v   # 需正在运行的 Editor
python -m aiv2 doctor --compact
python -m aiv2 --help
```

没有 CI；改完先跑测试，再给结果。改 CLI 选项、ops 或 manifest 字段时同步改 [docs/使用说明.md](docs/使用说明.md)。

## 架构约束

- `aiv2/engine.py` 是唯一接触 `aitalk_engine.dll` 的模块；认证只读运行中 Editor 的许可上下文，不打印、不写盘。其余模块不直接碰引擎或编辑器。
- `aiv2/project.py` 管 `.aieprojx` 和 ops；重音、停顿、語尾、モーラ、アクセント句和文本块操作保持纯函数，只实现有实际行为支撑的 op，不从字段名猜语义。
- `aiv2/dictionary.py` 只管 `user.wdic` 的解析、校验、备份和原子写；修改用户词典前必须生成同目录备份，测试只用临时文件。
- `aiv2/cli.py` 的 stdout 只能由 `_emit()` 写一个 JSON 对象（`--help`/`--version` 除外）；错误走 `Aiv2Error`，退出码 2，意外错误 1；argparse 错误也走 `E_ARG`。
- 用标准库；新增依赖先说明必要性并单独确认。写工程和音频要经临时文件原子替换；输出默认拒绝覆盖，`--force` 才覆盖。
- 一个进程只能初始化一次 `EngineSession`；不要在同一个进程里反复 `open()`。

## 已知坑

- 编辑器保存过的工程，`controls` 里的 `VOLUME`、`RATE`、`PITCH`、`EMPH`、`STYLE` 标签会覆盖 `tuning.slider`。改参数时同步这些标签，并让等于旧全局基准的标签随新基准移动。
- `controls` 是状态式的，`phrase_param` 在下一个アクセント句恢复原值。`param` 在 `phrase_param` 之后执行时要跨句更新基准标签，不能只改第一句。
- `text`/`voice` 用引擎重新编译整个 block，会重置该 block 的重音、停顿和逐句调声；这是有意行为。
- 非 standard 文本块用 `language` 字段记录语言；读不到时 `metadata.dialect` 或 `standard` 兜底。`text`/`voice`/`block_add` 重新编译时要沿用该语言，除非 op 显式给 `language`。该字段是 aiv2 扩展，Editor 2.15.1 可能忽略它；`render`/`export` 必须按它选语言。
- 句尾 `eos` 的写入值：通常 `F`、疑問 `R`、呼びかけ `H`、断定 `A`；`inspect` 的 `ending` 是反向映射。`devoice` 对外用 `auto|voiced|unvoiced`，内部映射到编辑器实际字符串。
- 句首/句尾停顿是 `controls` 里 position 0 / 最后一个 mora 位置（eos pause 前一项）的 `(SILENCE msec=N)` 标签；不要改 `bound`。アクセント句拆点时原句末尾 `bound` 归新句，合并时取后句的 `bound`。
- `apply_ops` 的块结构操作会先把缓存写回再改列表，之后下标按当前列表计算；不要假设 op 的 `block` 下标在整个列表里固定。
- 单词词典只在编译阶段加载（`new`/`batch`/`edit` 的重新编译 op）；`render`/`export` 不再加载。默认加载编辑器配置的 `user.wdic`，`--no-dict` 可关闭。
- `aitalk_engine.dll` 与编辑器版本绑定；升级 Editor 后先跑 `doctor` 检查，不要照用旧偏移和字段。
