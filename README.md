# EvidenceRoute Harness

## 试用包：安装一次，以后运行 `erh web`

使用 Node.js 24，在压缩包所在目录运行与你的平台对应的命令。首次安装也可以离线进行，不需要 Python、uv 或源码。

| 平台 | 一次性安装命令 |
| --- | --- |
| Linux x64（glibc，不含 Alpine） | `npm install -g --offline ./evidence-harness-linux-x64-0.1.1.tgz` |
| macOS Apple Silicon（M 系列，不含 Intel） | `npm install -g --offline ./evidence-harness-darwin-arm64-0.1.1.tgz` |
| Windows x64 | 见下面的 PowerShell 命令 |

Linux 和 macOS 安装后在任意目录输入 `erh web`。无图形桌面时可用 `erh web --no-open`，在本机浏览器访问 `http://127.0.0.1:8766`。两者均可输入 `q` 回车退出。Windows x64 已通过端到端验收；Linux x64 包已在断网的 Debian 12.15 Docker 容器（Node.js 24.23.0、普通用户）通过离线安装、启动、新证据核查、重复启动保护、退出释放端口及重启保留轨迹的测试。容器未验证桌面浏览器自动打开；Apple Silicon Mac 仍待实机验收。

维护者可使用项目 Python 执行 `python packaging/build_posix.py` 构建两个候选包（需 uv、curl、npm 和已安装的前端构建依赖）。在目标 Linux/Mac 上，使用 Node.js 24 运行 `node packaging/smoke.mjs <成品包路径>` 可验证离线安装、`erh web`、新调用轨迹和退出重启。

### Windows x64

装好 Node.js 24 后，在收到的压缩包所在目录打开终端，**只安装一次**（不用解压，不用 Python 或 uv）：

```powershell
npm.cmd install --global --offline ./evidence-harness-win32-x64-0.1.1.tgz
```

以后从任意目录启动（不再需要压缩包）：

```powershell
erh web
```

输入 `erh --help` 可查看用法。如果 PowerShell 提示脚本执行受限，请在「命令提示符」里运行 `erh web`，或在 PowerShell 里输入 `erh.cmd web`，无需更改系统策略。如果提示找不到命令，请确认 `npm.cmd prefix -g` 输出的目录在用户 PATH 中，重新打开终端后再试。

请保留终端窗口。出现 `READY` 后浏览器会打开；如果没有，请访问 `http://127.0.0.1:8766`。在终端输入 `q` 并回车退出。Windows 数据默认保存在 `%LOCALAPPDATA%\EvidenceHarnessDemo`。这些试用包只运行本地模拟，不需要账号，未发布到 npm。

**验收标准**：在仅安装 Node.js 的 Windows x64 电脑上，使用普通用户和空 npm 缓存，断网启动本地包；打开「小样本研究 · 证据核查」，提交一条新的研究问题，能查看该回答的非空调用轨迹；重复启动应提示端口占用且不影响原窗口；输入 `q` 后 8765、8766、8767 均释放；再次启动仍可查看刚才的回答和轨迹。

维护者复现（Windows x64、uv 管理的独立 CPython 3.11、已按锁文件安装前后端构建依赖）：

```powershell
.\.venv\Scripts\python.exe packaging/build_win.py
node packaging/smoke.mjs build/evidence-harness-win32-x64-0.1.1.tgz
```

## 本地审查（不使用 AgentArts）

```powershell
uv sync --python 3.11
npm --prefix web ci
./scripts/dev.ps1 -Seed
```

打开 `http://127.0.0.1:5173`，在「证据实验室」选择「小样本研究 · 证据核查」。从回答下方的「依据」进入调用轨迹，再切换状态向量和资料图谱；左侧「性能概览」可以按 Agent、动作和场景查看统计。左侧「＋」也可以选择真实本地目录，仅写工作区标记。

本地示例来自 MAS 原 MCP 的 mock 模式，不代表真实文献检索结果。`#ask_user`、`#hide_tool_calls`、`#session_expired` 可以演示追问、无工具事件、会话过期。用 `#scenario=technical_review` 等选择 mock 场景。

`npm --prefix web run build` 后也可运行 `./scripts/dev.ps1 -Seed -Built`，打开 `http://127.0.0.1:8766` 查看 FastAPI 托管的构建版。

真实 AgentArts 调用和云端部署必须等界面审查通过，步骤见 `docs/cloud_runbook.md`。
