# aspen-auto — Aspen Plus 多核 Agent 自动化平台

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![CI](https://github.com/fff-199/Aspen-plus_MCP/actions/workflows/ci.yml/badge.svg)](https://github.com/fff-199/Aspen-plus_MCP/actions/workflows/ci.yml)

[English](README.md) | [简体中文](README.zh-CN.md)

> **版权与免责声明**：本项目是独立的开源自动化工具框架，**与 Aspen Technology, Inc. 无任何关联、背书或赞助关系**。"Aspen Plus" 为 Aspen Technology, Inc. 的注册商标。调用真机求解需要用户在 Windows 本地拥有合法的 Aspen Plus 安装与授权；本仓库**不包含任何 Aspen Plus 专有二进制、帮助文档、物性数据库或官方 `.bkp` 文件**。

---

## 核心特色：单一可信内核 × 五维多核接入面

让 AI Agent 真正**理解并稳健驾驭** Aspen Plus，需要同时解决「知识心智建模」「四层静默失效防呆」「单实例串行 COM 稳定性」和「高带宽优化」四大难题。`aspen-auto` 在同一 Clean-Room 引擎之上提供五种互补接入面：

1. **MCP Server (`aspen-mcp`)**：**43 个高内聚工具** + **12 个知识 Resources（`aspen://knowledge/...`）** + **3 个化工 Prompts**，原生支持 `stdio`、`streamable-http` 与 `sse`。
2. **Python SDK (`from aspen_auto import AspenAuto`)**：供写代码 Agent、Jupyter Notebook、SciPy 差分进化/贝叶斯闭环优化直接调用。
3. **Rich CLI (`aspen-cli`)**：**22 个命令**，支持人类表格与 `--json` 双输出以及 `0/1/2` 门禁退出码。
4. **Agent 认知包 (`agent_kit/`)**：**11 份深度 Clean-Room 工程指南**（心智模型与生命周期、9 步无人值守 Playbook、COM `\Data` 树与寻址、10 条铁律与 12 条死路、`.inp` 句子手册、精馏核心与故障排查、三相 VLLE / 水力学 / RateSep、物性与电解质、反应器与固体 PSD、分析工具与 EO 模式、路由指南）。
5. **Streamable-HTTP / Health 网关**：提供 `GET /health` 与 `GET /session/status`，支持 `ASPEN_MCP_API_KEY` Bearer 鉴权，让多 Agent 编排器安全共享唯一 COM 锁。

## 关键工程能力

- **零外部依赖独立运行 & 本机合法索引器（V11–V14.5）**：内置 Clean-Room 基线目录（181 种公开物种、80 个物性方法集、**76 条配方覆盖全部 74 种 Aspen 标准单元块**、22 个核心 KOP 字典、36 条 5 域预检规则）；通过 Windows 注册表自动探测本机 Aspen 安装路径与版本，动态匹配默认物性库（`APV110 PURE37` ~ `APV145 PURE40`）；运行 `aspen-cli init-index` 与 `aspen-cli init-help` 可在您自己有授权的机器上本地生成全量 `Engine\Dat\*.xml` 变量字典、官方 Help FTS5 检索库（V14 实测 ~9,900 词条 / 118 子系统）以及本机解码的 KOP 字典（合并后 ~97+ 模型）。
- **声明式 Flowsheet IR 编译器 + Verbatim 模板裁剪器**：覆盖 **25 种主力单元块** + **6 类分析对象**（支持多 `VARY` 笛卡尔灵敏度网格、自动第 7 列 Fortran 对齐、反应原子守恒预审、自动 `com_patch_plan`）。
- **Step 5.5 五域前置防呆门禁**：联审 `syntax` + `prop` + `elec` + `reactor` + `solids`，提前拦截 `PER_ERROR=0` 但物理失真的第四层静默失效。
- **安全非侵入式 STA 热 COM 运行时**：
  - 专用单线程 STA Worker + 跨进程文件锁 + 纯 ASCII 无空格沙箱（透明支持中文/空格导出路径）；
  - **默认不误杀用户已打开的 Aspen Plus GUI 窗口**（需显式 `force_kill_existing=True` 或 `ASPEN_ALLOW_GLOBAL_KILL=1` 才清场）；
  - **一键 `.bkp` 全景画像（`aspen_model_dossier`）** + **快照 / 对比 / 回滚（`snapshot` / `diff` / `rollback`）** + **COM 2041 解析二分定位器**。
- **独立物理三守恒与精馏专业诊断**：质量守恒 + **元素原子守恒（专治反应/RGibbs）** + SI 能量守恒（W），以及公开文献 RadFrac / Bennett-83 & Fair-61 水力学 / VLLE / RateSep 诊断。
- **闭环自修复、热会话扫参/DE 优化与 Step 9 交付包**：纯 AST 白名单目标函数求值（零 `eval()`）、JSONL 断点续跑、一键输出 `.bkp`/清洗后 `.inp`/`.rep`/CSV/多 Sheet Excel/《审计与假设声明书》。

## 快速开始

```bash
pip install -e ".[dev]"
# Windows + Aspen Plus 本机：
pip install -e ".[com,dev]"

# 1. 环境自检（自动探测本机 Aspen 版本与安全沙箱）
aspen-cli health

# 2. （可选）在本机合法 Aspen 安装上生成本地 XML 变量索引与官方 Help FTS5 检索库
aspen-cli init-index
aspen-cli init-help

# 3. 零 Aspen 离线快速体验
python examples/02_sdk_offline_quickstart.py

# 4. 启动 MCP Server（stdio 或 streamable-http）
aspen-mcp
aspen-mcp --transport streamable-http --host 127.0.0.1 --port 8765

# 5. 运行跨平台测试（内置 FakeApwnDocument Mock COM，无需本机装 Aspen）
pytest -m "not live_com" -v
```

详见英文 [README.md](README.md) 与架构说明 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。
