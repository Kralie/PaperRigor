# PaperRigor v0.9.2（简体中文说明）

**本地优先、面向真实研究生日常流程的科研精读、综述综合、稿件自查、改稿对比与导师批注回复工作台——直接从你手头已有的 PDF 论文、Word（`.docx`）/ Markdown / LaTeX 稿件与 Zotero/BibTeX 出发，无需任何 CSV 清单即可上手**

[English README](README.md) · [简体中文说明](README.zh-CN.md) · [规则与期刊配置](docs/RULES_AND_PROFILES.md) · [安装与使用手册](docs/INSTALL_AND_USAGE.md) · [recman 轻量桥接契约](docs/RECMAN_BRIDGE_CONTRACT.md) · [许可证与合规说明](docs/LICENSING_AND_COMPLIANCE.md) · [Agent Skill](skills/paperrigor/SKILL.md)

---

## v0.9.2 新版亮点

- 窄屏体验：阅读矩阵宽表在自身区域内滚动，不再撑宽整个工作台。
- 不准备 BibTeX 也能整理文献：同篇 PDF 与 Zotero/Obsidian 笔记可保守关联，重复摘录保留原件、页码、限制条件和跳转链接。
- 对不确定、冲突的匹配保留独立记录，由用户选择；继续提供 20 项 MCP 工具。
- 本次包含上一公开版 v0.8.1 之后的研究生四步工作流和 v0.9.1 修复。

独立 Windows 11 验收：Python 3.12 下 166 项自动化测试全部通过；实际 Edge 上传虚构的两份 PDF 和两份笔记，在有无 BibTeX 时均为 2 篇文献、9 条去重主张；四步界面在 320、390、768、1366 px 均无页面横向溢出。以上是合成示例验收，不等于科学同行评审或全面安全审计。

[详细变更](CHANGELOG.md#092---2026-12-30) · [下载新版](https://github.com/Kralie/PaperRigor/releases/tag/v0.9.2)

---


## 为什么做 v0.9.2？

普通研究生写论文并不会先手工建一张 13 列 CSV 台账，也不都用 LaTeX。真实日常流程围绕四个连续动作展开，且都基于手头现成文件：

1. **读文献并搭综述提纲（Step 1）**：直接拖入多篇可复制文本的 `.pdf` 或 Zotero/Obsidian `.md` 笔记，按页码（`p. N`）抽取主张强弱等级（`L1`–`L5`），自动生成多篇**综合对比矩阵（Synthesis Matrix）**、**综述提纲（Review Outline）**以及可直接用于下游自查的 3 列 **`citation_strength.csv`**。
2. **发给导师前快速自查草稿（Step 2）**：直接拖入 Word（`.docx`，含修订模式 `Track Changes` 与 Zotero/Mendeley 引文域）、Markdown 或 LaTeX 稿件，无需任何 CSV 即可检查跨章节样本量与指标漂移（`CON-001`–`CON-003`）、引文语气夸大（`CIT-005`）和引用缺失，并自动生成 **5 分钟人工数字核对清单（L0）**。
3. **两版草稿对比并生成发导师的修改说明（Step 3）**：任意跨格式对比 `v1` 与 `v2`（`.docx` / `.md` / `.tex`），列出关键数字变动、增删引用、保留引用的语气升级（`L3→L1`），一键导出中英文**《稿件修改说明》**直接粘贴给导师。
4. **逐条回复 Word 导师批注或期刊审稿意见（Step 4）**：直接读取带导师批注的 `.docx`（解析 `word/comments.xml` 作者、所在章节、段落与划词锚点，自动编号 `R1.1`–`R1.N`），生成逐条回复模板，并检查是否 100% 覆盖且无残留 `TODO` 或对抗语气（`REB-001`–`REB-006`）。

**PaperRigor v0.9.2** 延续**纯 Python 标准库零运行时依赖（`dependencies = []`）**、**默认 100% 本地运行**与 **100% 向后兼容 v0.8.1**：

- **零依赖原生 `.docx` 与 `.pdf` 解析（`docx_parser.py`、`pdf_extract.py`）**：纯标准库解析 Word 标题（`Heading 1–6` / `标题 1–6`）、表格、修订模式（保留 `w:ins`、忽略 `w:del`）、Zotero/Mendeley CSL 引文域、边栏批注（`word/comments.xml`）及可复制文本 PDF 页码锚点；遇到加密或扫描版 PDF 给出清晰提示（本地已装 `pypdf` 时自动增强，不强制安装）。
- **克制清爽的双语 4 步本地浏览器工作台（`paperrigor serve`）**：主流程收敛为 **1. 精读与综述 → 2. 稿件自查 → 3. 两版对比（v1→v2）→ 4. 导师批注与审稿回复**，默认开启高风险聚焦（`ai_risks`）并提供一键复制/导出；把面向进阶用户或开发者的 `evidence_ledger.csv`、`metrics.json`、`data_claims.csv` 与 `recman` 桥接收进可展开的“进阶选项”抽屉。
- **诚实引文 DOI 核验（`paperrigor bib --verify-online`）**：显式联网查询 Crossref/OpenAlex（仅发送 DOI 字符串），输出结构化 `verification_coverage`，缺 DOI 报 `BIB-017`（`P2` 盲区，绝不当成假文献），图书/学位论文/技术报告/在投稿件自动豁免。
- **与 Zotero / `recman` 职责清晰互补**：不做完整文献库（尊重 Zotero/BibTeX），不做实验台账（通过 `evidence_bridge.csv` 只读消费 `recman v0.6+` 快照，优先校验完整 64 位 `sha256`，永不导入或执行 `recman.py`）。详见 [docs/RECMAN_BRIDGE_CONTRACT.md](docs/RECMAN_BRIDGE_CONTRACT.md)。
- **完整 Agent 原生直调（`paperrigor mcp`）**：**20 个 stdio MCP 工具**（**19 个严格本地** `openWorldHint: false` + **1 个显式联网** `verify_bibtex_online`）、**6 个只读资源**、**5 套工作流提示词**、**72 条规则**与 **8 套配置**。

---

## 1. 安装与运行（零运行时依赖，支持离线或在线）

仅需 **Python 3.10+**，**零第三方运行时依赖**（纯 Python 标准库）。

```bash
# 方式 A（推荐，完全离线）：安装随发布提供的预构建通用 wheel
pip install --no-index --no-deps paperrigor-0.9.2-py3-none-any.whl
paperrigor --version

# 方式 B：克隆或解压源码目录后本地安装（离线源码构建需本地已有 setuptools>=77.0）
git clone https://github.com/Kralie/PaperRigor.git
cd PaperRigor
pip install --no-build-isolation --no-deps .
# 或安装开发测试依赖（pytest）：
pip install -e ".[dev]"

# 方式 C（免安装直跑）：解压源码归档后直接运行
PYTHONPATH=src python3 -m paperrigor --help
```

Windows PowerShell（方式 C）：
```powershell
$env:PYTHONPATH="src"; python -m paperrigor --help
```

---

## 2. 快速上手——普通研究生 4 步实操（内置虚构示例 `examples/grad_workflow_demo/`）

### A. 启动双语 4 步本地浏览器工作台（无需记命令）

```bash
paperrigor serve --host 127.0.0.1 --port 8765
# 无桌面/SSH 环境请加 --no-open
```

浏览器打开 `http://127.0.0.1:8765`，直接拖入你的 `.pdf`、`.docx`、`.md`、`.tex` 或 `.bib` 即可运行。

### B. 命令行端到端体验（使用内置虚构示例）

```bash
# 第 1 步（S1）：精读 2 篇 PDF（或 Zotero 笔记）-> 综合矩阵 + 综述提纲 + citation_strength.csv
paperrigor read synthesize \
  examples/grad_workflow_demo/papers/chen2024_hydrogel.pdf \
  examples/grad_workflow_demo/papers/patel2025_sensor.pdf \
  --bib examples/grad_workflow_demo/references.bib \
  --output outline.md --matrix-csv matrix.csv --strength-csv citation_strength.csv

# 第 2 步（S2）：直接自查带修订痕迹的 Word (.docx) 草稿（零 CSV）
paperrigor check examples/grad_workflow_demo/draft_v2_revised.docx \
  --focus ai_risks \
  --bib examples/grad_workflow_demo/references.bib \
  --reading-notes citation_strength.csv

# 可选 L0：直接从 Word (.docx) 或 Markdown 抽取 5 分钟人工数字核对清单
paperrigor data audit-sheet examples/grad_workflow_demo/draft_v2_revised.docx --format markdown

# 第 3 步（S3）：对比 v1 与 v2 两版草稿 -> 导出发给导师的《稿件修改说明》
paperrigor diff examples/grad_workflow_demo/draft_v1.docx \
  examples/grad_workflow_demo/draft_v2_revised.docx \
  --lang zh --summary-output advisor_summary_zh.md

# 第 4 步（S4）：直接读取 Word 导师批注 -> 生成逐条回复模板 -> 审计覆盖率
paperrigor rebuttal scaffold examples/grad_workflow_demo/draft_v2_revised.docx --lang zh -o advisor_reply_zh.md
paperrigor rebuttal check advisor_reply_zh.md --comments examples/grad_workflow_demo/draft_v2_revised.docx

# 显式联网核验 DOI（仅发 DOI，输出诚实 verification_coverage）
paperrigor bib examples/grad_workflow_demo/references.bib --verify-online --mailto <your-email>
```

> 所有 v0.8.1 既有命令（`data check`、`bridge check`、`read decode`、`evidence`、`checklist`、`phrasebank`、`init`）保持 100% 向后兼容。

### C. 接入现代 AI Agent（Codex CLI / Claude Code / Cursor）

```bash
paperrigor init ./my_paper --profile ai_draft --with-agent
paperrigor agent --client codex   # 或 claude | cursor | zero-install
paperrigor mcp                    # 启动 20 工具零依赖 stdio MCP 服务
```

---

## 3. 经验证的本地优先与隐私数据流边界

1. **默认 100% 本地运行**：全部默认 CLI 命令与 **20 个 MCP 工具中的 19 个（`openWorldHint: false`）** 零出站网络请求；`paperrigor.registry` 严格懒加载，由 `tests/test_v030_regressions.py` AST 守卫静态验证。
2. **显式可控在线核验（`--verify-online` / MCP `verify_bibtex_online`）**：仅向 Crossref 与 OpenAlex 发送 **纯 DOI 字符串** 并本地缓存；绝不上传任何论文 PDF、Word 稿件、数据表、笔记或路径。
3. **安全解析与本地回环加固**：`.docx`/`.pdf` 解析强制 25 MiB 文件上限、200 页 PDF 上限并拒绝 XML `DOCTYPE`/`ENTITY` 注入；`paperrigor serve` 仅绑定 `127.0.0.1`、校验 `Host`/`Origin`/`Sec-Fetch-Site`、零外部 CDN/字体资源。

---

## 4. 许可证

- **维护者与仓库**：Kralie（`https://github.com/Kralie/PaperRigor`）
- **软件代码**：[PolyForm Noncommercial License 1.0.0](LICENSE)（`https://polyformproject.org/licenses/noncommercial/1.0.0`）
- **原创文档与教学示例**：[CC BY-NC-SA 4.0](LICENSE-DOCS)（`https://creativecommons.org/licenses/by-nc-sa/4.0/`）
- **必备声明**：分发或非商业修改须保留 [NOTICE](NOTICE) 中的 `Required Notice: Copyright 2026 Kralie (https://github.com/Kralie/PaperRigor)` 及对应许可文本。
- **适用范围与第三方声明**：本项目以源码公开、非商业使用（source-available / noncommercial）方式提供，并非 OSI 认证开源软件；商业用途请通过仓库 Issues 联系维护者 Kralie 获取单独授权。仓库内全部示例论文、PDF、Word 稿件、精读笔记、数据表与例句库均为原创虚构通用数据；所有外部工具、公开接口、协议规范与引用文献均保留原许可与原署名，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 与 [docs/LICENSING_AND_COMPLIANCE.md](docs/LICENSING_AND_COMPLIANCE.md)。
