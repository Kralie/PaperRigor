# PaperRigor v0.10.0（简体中文说明）

**本地优先、Agent 原生的科研论文全生命周期证据与质量工作台——覆盖写作前论点证据图谱、精读与综述综合、写作中统计/表格/引文核验、三方审稿修改闭环与抗改写多 Agent 持续审查**

[English README](README.md) · [简体中文说明](README.zh-CN.md) · [规则与期刊配置](docs/RULES_AND_PROFILES.md) · [安装与使用手册](docs/INSTALL_AND_USAGE.md) · [recman 轻量桥接契约](docs/RECMAN_BRIDGE_CONTRACT.md) · [许可证与合规说明](docs/LICENSING_AND_COMPLIANCE.md) · [Agent Skill](skills/paperrigor/SKILL.md)

---

## v0.10.0 独立验收与发布

- Windows Python 3.12 下 176 项测试全部通过，包含 SciPy 数值对照和 15 种闭环状态映射检查。
- Edge 独立验收：四步流程、16 项页面/宽度组合与无 BibTeX 的保守同文献关联通过；实际闭环区分成功、警告、需人工确认。
- 独立验收修订了 Lab 候选的闭环展示缺陷：状态颜色与含义一致，非文字修改待人工确认时不再误显示全部通过。
- 以上为合成案例功能验证，不代表全面安全审计或真实论文科学评审。

[详细更新记录](CHANGELOG.md#0100---2026-12-31) · [下载](https://github.com/Kralie/PaperRigor/releases/tag/v0.10.0)

---


## 为什么做 v0.10.0？

PaperRigor 不是代写、润色或一次性查错脚本，而是贯穿科研论文全生命周期的本地证据与质量工作台，纯 Python 标准库零运行时依赖（`dependencies = []`），直接从手头的 `.pdf`、`.docx`、`.md`、`.tex`、`.bib` 与 Zotero 笔记出发：

1. **写作前：论点—文献—数据证据图谱（`claim_graph.py`、`synthesis.py`，`CGH-001`–`CGH-005`）**：
   - 解析本地 PDF 与 Zotero/Obsidian 笔记，输出带页码的综合矩阵、综述提纲与 `citation_strength.csv`。
   - 脚手架生成并审计 **`claim_graph.json`**（`ResearchQuestion -> Claim -> EvidenceNode`），在动笔前揪出证据缺口、断裂的 `bib:`/`file:`/`recman:`/`data_claim:` 链接、断言强度越界、未回应的反证文献与无支撑研究问题，并支持导出 Markdown 提纲或 Mermaid 图。
2. **写作中：纯标准库统计复算、结构化表格一致性与引文核验（`stats_table.py`、`consistency.py`，`STT-001`–`STT-003`、`TBL-001`–`TBL-002`、`CON-001`–`CON-004`）**：
   - 纯 Python 标准库数值特殊函数（对数域 `math.lgamma` 不完全 Gamma/Beta）复算正文中的 `t`、`F`、`chi2`、`r`、`z` 统计量与 p 值（支持四舍五入区间传播、单双尾双向检验与多重校正保守弃权）。
   - 解析 Markdown、LaTeX（`\multicolumn`/`\multirow`）与 Word `.docx`（`w:gridSpan`/`w:vMerge`）结构化表格，核验正文与表格冲突（`TBL-001`）、列完整性与合计行校验（`TBL-002`），并保留跨章节数字漂移（`CON-001`–`CON-003`）、非显著过度拔高提示（`CON-004`）、引文语气偏移（`CIT-005`）与 5 分钟人工数字核对清单（L0）。
3. **改稿闭环：导师与审稿意见三方修改闭环核验（`revision_loop.py`、`diff_engine.py`，`REV-001`–`REV-004`、`REB-001`–`REB-006`）**：
   - 解析 Word 导师批注（`word/comments.xml`）与审稿意见，支持跨格式 `v1 → v2` 对比，并联合 `comments + 回复信 + v1 + v2` 开展**三方闭环核验**，精准抓出“回复信声称已改但正文未改 / 仍为 v1 原文”（`REV-001`）、引文漂移（`REV-002`）、无证据礼貌敷衍（`REV-003`）与 `v2` 新引入退化（`REV-004`）。
4. **多 Agent 持续审查：抗改写定位锚点与持久审查账本（`review_ledger.py`、`reporters.py`）**：
   - 每条发现自动附带 W3C `TextQuoteSelector` 风格锚点与跨章节指纹，经 4 级重定位算法抵抗增删段落与重编号。
   - 在单一 `.paperrigor/review_ledger.json` 中统一记录确定性发现、带复合证据哈希失效机制的人工豁免（`waived | resolved | open`）、修改轮次以及经严格 Tier 1–3 反幻觉闸门与 P0 隔离准入的外部 AI Agent 审查建议，支持按角色导出交接包（Handoff Packet）与升级版 SARIF 2.1.0。

**PaperRigor v0.10.0** 保持**零运行时依赖（`dependencies = []`）**、**默认 100% 本地运行**与 **100% 向后兼容 v0.9.2**：

- **双语本地浏览器工作台（`paperrigor serve`）**：延续清爽的 4 步主流程，新增可选 Claim Graph 抽屉、`[Deterministic]`/`[AI Agent]` 来源徽章与第 4 步三方闭环核验按钮，保持 `320px`/`390px` 窄屏零溢出与零外部资源。
- **诚实引文 DOI 核验（`paperrigor bib --verify-online`）**：显式联网查询 Crossref/OpenAlex（仅发 DOI），输出 `verification_coverage`，缺 DOI 报 `BIB-017`（`P2` 盲区，绝不当假文献）。
- **与 Zotero / `recman` 清晰解耦**：只读消费 `recman` 12/17 列 `evidence_bridge.csv`（优先完整 64 位 `sha256`），永不导入或执行 `recman.py`。详见 [docs/RECMAN_BRIDGE_CONTRACT.md](docs/RECMAN_BRIDGE_CONTRACT.md)。
- **完整 Agent 原生直调（`paperrigor mcp`）**：**24 个 stdio MCP 工具**（**23 个严格本地** `openWorldHint: false` + **1 个显式联网** `verify_bibtex_online`）、**6 个只读资源**、**5 套工作流提示词**、**87 条规则**与 **8 套配置**。

---

## 1. 安装与运行（零运行时依赖，支持离线或在线）

仅需 **Python 3.10+**，**零第三方运行时依赖**（纯 Python 标准库）。

```bash
# 方式 A（推荐，完全离线）：安装随发布提供的预构建通用 wheel
pip install --no-index --no-deps paperrigor-0.10.0-py3-none-any.whl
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

## 2. 快速上手——全生命周期实操

### A. 启动本地浏览器工作台（无需记命令）

```bash
paperrigor serve --host 127.0.0.1 --port 8765
# 无桌面/SSH 环境请加 --no-open
```

浏览器打开 `http://127.0.0.1:8765`，直接拖入 `.pdf`、`.docx`、`.md`、`.tex`、`.bib` 或 `claim_graph.json` 即可运行。

### B. 命令行端到端体验

```bash
# 支柱 1：精读综合与写作前 Claim Graph
paperrigor read synthesize paper1.pdf paper2.pdf --bib refs.bib -o outline.md --strength-out citation_strength.csv
paperrigor claim-graph scaffold --cards notes/ --bib refs.bib -o claim_graph.json
paperrigor claim-graph check claim_graph.json --bib refs.bib
paperrigor claim-graph export claim_graph.json --format mermaid -o claim_graph.mmd

# 支柱 2：自查 Word/Markdown/LaTeX 草稿（统计复算 STT、表格 TBL、跨章 CON、引文 CIT-005）
paperrigor check draft_v2.docx --focus ai_risks --bib refs.bib --reading-notes citation_strength.csv --claim-graph claim_graph.json
paperrigor data audit-sheet draft_v2.docx --format markdown

# 支柱 3：两版对比与三方审稿修改闭环核验（REV-001..004）
paperrigor diff draft_v1.docx draft_v2.docx --lang zh --summary-output advisor_summary_zh.md
paperrigor closure reviewer_comments.txt response_to_reviewers.md --v1 draft_v1.md --v2 draft_v2.md --bib refs.bib --ledger .paperrigor/review_ledger.json

# 支柱 4：抗改写多 Agent 审查账本
paperrigor ledger sync draft_v2.md --bib refs.bib --rev v2
paperrigor ledger handoff --role stats_agent
paperrigor ledger adjudicate <FINDING_ID> waived --rationale "已在 Methods 说明 Bonferroni 校正"

# 显式联网核验 DOI（仅发 DOI，输出诚实 verification_coverage）
paperrigor bib refs.bib --verify-online --mailto <your-email>
```

> 所有 v0.9.2 既有命令保持 100% 向后兼容。

### C. 接入现代 AI Agent（Codex CLI / Claude Code / Cursor）

```bash
paperrigor init ./my_paper --profile ai_draft --with-agent
paperrigor agent --client codex   # 或 claude | cursor | zero-install
paperrigor mcp                    # 启动 24 工具零依赖 stdio MCP 服务
```

---

## 3. 经验证的本地优先与隐私数据流边界

1. **默认 100% 本地运行**：全部默认 CLI 命令与 **24 个 MCP 工具中的 23 个（`openWorldHint: false`）** 零出站网络请求；`paperrigor.registry` 严格懒加载，由 `tests/test_v030_regressions.py` AST 守卫静态验证。
2. **显式可控在线核验（`--verify-online` / MCP `verify_bibtex_online`）**：仅向 Crossref 与 OpenAlex 发送 **纯 DOI 字符串** 并本地缓存；绝不上传任何论文 PDF、Word 稿件、数据表、笔记或路径。
3. **安全解析与本地回环加固**：`.docx`/`.pdf` 解析强制 25 MiB 文件上限、200 页 PDF 上限并拒绝 XML `DOCTYPE`/`ENTITY` 注入；`paperrigor serve` 仅绑定 `127.0.0.1`、校验 `Host`/`Origin`/`Sec-Fetch-Site`、零外部 CDN/字体资源。

---

## 4. 许可证

- **维护者与仓库**：Kralie（`https://github.com/Kralie/PaperRigor`）
- **软件代码**：[PolyForm Noncommercial License 1.0.0](LICENSE)（`https://polyformproject.org/licenses/noncommercial/1.0.0`）
- **原创文档与教学示例**：[CC BY-NC-SA 4.0](LICENSE-DOCS)（`https://creativecommons.org/licenses/by-nc-sa/4.0/`）
- **必备声明**：分发或非商业修改须保留 [NOTICE](NOTICE) 中的 `Required Notice: Copyright 2026 Kralie (https://github.com/Kralie/PaperRigor)` 及对应许可文本。
- **适用范围与第三方声明**：本项目以源码公开、非商业使用（source-available / noncommercial）方式提供，并非 OSI 认证开源软件；商业用途请通过仓库 Issues 联系维护者 Kralie 获取单独授权。仓库内全部示例论文、PDF、Word 稿件、精读笔记、数据表与例句库均为原创虚构通用数据；所有外部工具、公开接口、协议规范与引用文献均保留原许可与原署名，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 与 [docs/LICENSING_AND_COMPLIANCE.md](docs/LICENSING_AND_COMPLIANCE.md)。
