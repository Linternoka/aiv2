# AGENTS.md — aiv2

Windows 专属的本地 Python CLI，调用本机原版 A.I.VOICE2 Editor 2.15.1 的引擎，从文本编译 `.aieprojx`、改重音/停顿/参数并合成 WAV。用户安装、完整参数和批量清单见 [README.md](README.md)。这里只写改代码时必须知道的事。

## 前提与边界

- 要用真实功能，A.I.VOICE2 Editor 2.15.1 必须已安装、正在运行并完成认证。aiv2 不启动/登录编辑器，也不修改安装目录；不要绕过验证。
- 不提交原版程序、引擎 DLL、声库、授权文件、许可证字符串、认证状态、本机绝对路径/用户名，或生成的 WAV、`.aieprojx` 运行产物。`tests/fixtures/` 是小型测试样本，只按需要增加。
- 许可 AGPL-3.0（[LICENSE](LICENSE)）。`ai_Talker_*` 等 ABI 与音频回调契约的公开参考是 [CyanYuzu/AIVoice2-Bridge](https://github.com/CyanYuzu/AIVoice2-Bridge)；改写相关内容时保留出处。
- 只改任务相关文件。没有明确请求，不 `git add`、commit 或 push。

## 命令

从仓库根运行，`python` 指 Python 3.10+：

```powershell
python -m unittest discover -s tests -v          # 12 个，其中 3 个集成测试默认 skip；不连接 Editor
python -m unittest tests.test_ops -v             # 离线单测（9 个）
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
- `aiv2/cli.py` 的 stdout 只允许 `_emit()` 写的一个 JSON 对象；错误走 `Aiv2Error` + `{"ok":false,"error":{"code","message"}}`，退出码 2；意外错误 1，traceback 仅在 `AIV2_DEBUG=1` 时输出到 stderr。成功 0。
- 用标准库。新依赖要能明确说明必要性并单独确认。写工程/音频要经临时文件原子替换；输出默认拒绝覆盖，`--force` 才覆盖。
- 一个进程只能初始化/认证一次 EngineSession（库本身的限制）；CLI 每命令一个进程。不要在同一个进程里反复 `EngineSession().open()`。

## 已知坑（实测）

- `doctor` 的 `engine_supported` 以 `aitalk_engine.dll` SHA-256 `711aa449…15c17` 为准；这只能在 2.15.1.0 上验证过。升级 Editor 后先重测，不要照用偏移/字段。
- `imkana.header.encryption="plain"` 时 `body` 必须是对象；`"basic"` 时 `body` 必须是 base64 字符串。2.15.1 的编辑器和引擎都接受 plain，文件可被编辑器重新打开。
- 插入 short/long 停顿会让后面的 `accents[].begin` 与 `controls[].position` 一起 +1；任何长停顿（`any`）不插 timeline token，改在 controls 加 `(SILENCE msec=...)`。`none` 的还原只在离线单测中验证，没有 GUI 对照。
- `python -m aiv2`（或直接 Python 入口）传 `--ops` 含引号的 JSON 可靠；`bin/aiv2.cmd` 在 PowerShell 下传 JSON 会掉引号，用 `--ops-file`。
