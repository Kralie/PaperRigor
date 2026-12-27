# PaperRigor v0.7.1（简体中文说明）

**本地优先、Agent 原生的研究生科研全链路工作台：贯通论文精读、证据台账、可选定量主张核验、稿件自查、引文核验与同行评审答复**

[English README](README.md) · [简体中文说明](README.zh-CN.md) · [规则与期刊配置](docs/RULES_AND_PROFILES.md) · [安装与使用手册](docs/INSTALL_AND_USAGE.md) · [许可证与合规说明](docs/LICENSING_AND_COMPLIANCE.md) · [Agent Skill](skills/paperrigor/SKILL.md)

---

## 为什么做 PaperRigor？

研究生写论文时最常见的硬伤，往往早在**读文献与整理数据阶段**就埋下了：
- 精读英文论文时，把原作者的谨慎推测（如 `may partially account for`，L4）记成了排他证实（L1），写进引言就成了**引文断言膨胀**；
- 反复改稿后，源数据表里的有效样本数明明是 `n = 8`，摘要或正文却被误写成 `n = 7`，或者把绝对百分点 `5.0 pp` 误写成相对 `5.0%`，纯文本质检根本看不出来；
- Zotero / Obsidian 记了一堆卡片和批注，但写稿时和 `evidence_ledger.csv`、`.bib`、`.tex/.md` 割裂，最后不得不手工核对；
- 用 Codex CLI、Claude Code、Cursor 等现代 AI Agent 辅助改写 LaTeX/Markdown 时，Agent 写得很快，却缺乏**全能力可直调的确定性科研质检闭环**，容易悄悄引入幻觉 DOI、混用仿真与实测口径，或漏答审稿人子问题。

**PaperRigor v0.7.1** 以 **Epistemic & Numerical Continuity（断言强度与定量口径连续性）** 为主线，打通 **读（Read）→ 证（Evidence）→ 数（Data）→ 写（Write）→ 改（Revise）**，并实现 **CLI 与 MCP 100% 全能力直调对等**：

1. **学术英文精读与边界解码（`paperrigor read`）**：内置 **L1–L5 断言强度刻度** 与 **6 条读—写边界陷阱规则（`RDG-001`–`RDG-006`）**，提供 24 条原创跨学科合成例句库，支持解析单篇或多篇 Zotero/Obsidian Markdown 笔记（以 `citekey` 为主键，保留局限性备注并保守标记核验状态），安全导出至 `evidence_ledger.csv`（对非规范表头严格拒写，防止静默覆盖自定义列）。
2. **可选定量主张与来源表对照（`paperrigor data` / `--data-claims`，v0.7.x）**：采用**显式绑定、零自由猜测**策略，通过可选清单 `data_claims.csv` 与不可见行内注释标签（LaTeX `% pr:claim=ID`、Markdown `<!-- pr:claim=ID -->`）或唯一分句锚点（`manuscript_anchor`），使用精确十进制 `Decimal` 算术核验正文数值与本地 CSV/TSV/JSON 源表（`DAT-001`–`DAT-006`）。支持 17 种算子（`count`/`n`、`nunique`、`cell`、`sum`、`mean`、`sd`/`sd_pop`/`se`、`median`/`iqr`、`min`/`max`/`range`、`mean_sd`、`median_iqr`、`pct`）、精确舍入判定（`standard` 同时兼容 IEEE 偶舍入与四舍五入，整数样本数强制零误差）、SI/温标换算、严格区分 `pp` 与 `%`，并对未绑定数值（如前人文献 `n = 7`、未标记分组）永不强行匹配，遇到歧义直接保守弃权（`DAT-005`）。
3. **稿件规范与引文断言膨胀审计（`paperrigor check`）**：支持 LaTeX（含递归 `\input`/`\include`/`\subfile`）与 Markdown，内置 7 套期刊/学位论文配置（`general`、`optica`、`aps`、`aps_prl`、`ieee`、`nature`、`thesis`），CLI 与 MCP 均自动发现 `paperrigor.toml` 及其配套文件（含可选 `data_claims_file`），统一执行 **`CIT-005`** 引文断言膨胀检查、**`TRM-001`** 术语一致性检查与 **`DAT-001`–`DAT-006`** 定量来源核验。
4. **BibTeX 本地清洗 + 显式可选在线 DOI 核验（`paperrigor bib`）**：默认 100% 本地完成 12 项卫生审计（`BIB-001`–`BIB-012`，涵盖 `PTFE`/`PDMS`/`XPS`/`XRD` 等材料与表征缩写保护）与幂等自动修复（`--fix`）；仅当你显式传入 `--verify-online` 或调用 MCP `verify_bibtex_online` 时，才向 Crossref 与 OpenAlex 查询 **纯 DOI 字符串**（带本地 JSON 缓存），识别无效/幻觉 DOI（`BIB-013`）、已撤稿文献（`BIB-014`）、标题/年份错配（`BIB-015`）以及离线/注册表不可达状态（`BIB-016` + 显式 `network_audit` 溯源记录）。
5. **同行评审答复工作台（`paperrigor rebuttal`）**：解析中英文审稿意见（兼容 `1.`、`R1.1`、`### Comment 1.1`、`Comment 1.1:` 等常见格式）生成逐条答复骨架，核查 100% 覆写率、占位符、行号边界及礼貌/客观措辞（`REB-001`–`REB-006`）。
6. **现代 Agent 原生全工具协作（Three Ways In）**：
   - **零依赖 stdio MCP Server（`paperrigor mcp`）**：暴露 **18 个可直接调用的 JSON-RPC 2.0 工具**（包含 `audit_data_claims`、`scaffold_data_claims`，覆盖全部精读、定量核验、证据、稿件、术语、句式库、引文、审稿答复、清单、初始化与规则查询能力，协商支持 MCP `2024-11-05`–`2026-07-28` [默认 `2025-11-25`]，具备 `title`、`annotations` 与 `content` + `structuredContent` 双路输出）、**6 个只读资源**与 **5 套工作流提示词**；
   - **确定性 CLI + 机器可读输出**：全面支持 JSON（含 `rules`、`profiles`、`phrasebank`、`data check`）、SARIF 2.1.0、Markdown、独立 HTML 报告与 CI 退出码（`0`/`1`/`2`）；
   - **多客户端原生 Skill 与一键脚手架**：执行 `paperrigor init . --with-agent` 同步生成 Codex CLI（`.codex/config.toml`、`.agents/skills/paperrigor/SKILL.md`、`AGENTS.md`）、Claude Code（`.mcp.json`、`.claude/skills/paperrigor/SKILL.md`、`CLAUDE.md`）、Cursor（`.cursor/mcp.json`、`.agents/skills/paperrigor/SKILL.md`）与通用 `skills/paperrigor/SKILL.md`。

---

## 1. 安装与运行（零运行时依赖，支持离线或在线）

仅需 **Python 3.10+**，**零第三方运行时依赖**（纯 Python 标准库）。

```bash
# 方式 A（推荐，完全离线）：安装随发布提供的预构建通用 wheel（与源码包并列分发）
pip install --no-index --no-deps paperrigor-0.7.1-py3-none-any.whl
paperrigor --version

# 方式 B：克隆或解压源码目录后本地安装（离线源码构建需本地已有 setuptools>=77.0）
git clone https://github.com/Kralie/PaperRigor.git
cd PaperRigor
pip install --no-build-isolation --no-deps .
# 或安装开发测试依赖（pytest）：
pip install -e ".[dev]"

# 方式 C（免安装直跑，无需 pip 或 setuptools）：解压源码归档后直接运行
PYTHONPATH=src python3 -m paperrigor --help
```

Windows PowerShell（方式 C）：
```powershell
$env:PYTHONPATH="src"; python -m paperrigor --help
```

---

## 2. 快速上手

### A. 读 → 证 → 数 → 写 → 改 命令行全流程

```bash
# 1. 实时解码英文学术句段的断言强度（L1-L5）与逻辑边界陷阱
paperrigor read decode --text "There was no statistically significant difference (p = 0.14), proving no effect."

# 2. 生成标准 3 层 Zotero/Obsidian 精读笔记模板（以 citekey 关联）
paperrigor read note wang2022 --title "固态电解质界面稳定性研究" --lang zh -o notes/wang2022.md

# 3. 初始化空白规范台账并将 Zotero/Obsidian 精读笔记安全导入 CSV
paperrigor evidence --init /tmp/ledger_from_notes.csv --empty
paperrigor read import examples/zh_battery_thesis/reading_notes --to-ledger /tmp/ledger_from_notes.csv --append

# 4. 可选定量主张与来源表对照（复现课堂 n=8 误写为 n=7 及 pp 与 % 混用拦截）
paperrigor data scaffold examples/classroom_data_claims/data/classroom_trials.csv --filter "status==valid"
paperrigor data check examples/classroom_data_claims/data_claims.csv \
  --manuscript examples/classroom_data_claims/manuscript_clean.md
paperrigor check examples/classroom_data_claims/manuscript_n7_bug.md \
  --data-claims examples/classroom_data_claims/data_claims.csv --profile general

# 5. 审计中文学位论文草稿（同时联动 BibTeX、证据台账与精读笔记，触发 CIT-005）
paperrigor check examples/zh_battery_thesis/thesis_excerpt_draft.md \
  --bib examples/zh_battery_thesis/references.bib \
  --ledger examples/zh_battery_thesis/evidence_ledger.csv \
  --reading-notes examples/zh_battery_thesis/reading_notes \
  --profile thesis

# 6. 审计英文期刊论文草稿（Optica 配置 + 精读笔记联动）
paperrigor check examples/en_thermal_sensor/manuscript_draft.tex \
  --bib examples/en_thermal_sensor/references.bib \
  --ledger examples/en_thermal_sensor/evidence_ledger.csv \
  --terminology examples/en_thermal_sensor/terminology.csv \
  --reading-notes examples/en_thermal_sensor/reading_notes \
  --profile optica

# 7. 本地清洗 BibTeX 或显式联网核验 DOI（仅发送 DOI，不上传稿件）
paperrigor bib examples/zh_battery_thesis/references.bib --fix --strip-internal-notes -o /tmp/refs_zh_clean.bib
paperrigor bib references.bib --verify-online --mailto <your-email>

# 8. 生成并自查中文审稿答复信，或检索中英学术改写句式库
paperrigor rebuttal scaffold examples/zh_battery_thesis/reviewer_comments_zh.txt --lang zh -o /tmp/rebuttal_zh.md
paperrigor rebuttal check examples/zh_battery_thesis/rebuttal_clean_zh.md \
  --comments examples/zh_battery_thesis/reviewer_comments_zh.txt \
  --manuscript examples/zh_battery_thesis/thesis_excerpt_clean.md
paperrigor phrasebank --format text
```

### B. 接入现代 AI Agent（Codex CLI / Claude Code / Cursor）

```bash
# 一键初始化适配 Codex / Claude Code / Cursor 的论文仓库与 Skill
paperrigor init ./my_thesis --profile thesis --with-agent

# 输出可直接复制的客户端 MCP 配置片段
paperrigor agent --client codex
paperrigor agent --client claude
paperrigor agent --client cursor
paperrigor agent --client zero-install
```

### C. 启动双语本地浏览器工作台（6 大标签页）

```bash
paperrigor serve --host 127.0.0.1 --port 8765
# 无桌面/SSH 环境请加 --no-open
```

支持中英文界面一键切换，集成 **精读解码与笔记导出**、**稿件审计（含 CIT-005 联动）**、**BibTeX 清洗**、**证据台账**、**审稿答复工作台** 与 **24 句精读例句库 & 学术句式库**。

---

## 3. 经验证的本地优先与联网数据流边界

PaperRigor 不承诺“绝对零隐私风险”（整体隐私还取决于操作系统、浏览器扩展、同步盘以及你自行接入的外部 AI 客户端），而是明确验证并公开自身的数据流边界：

1. **默认 100% 本地运行**：未显式开启在线核验时，全部默认 CLI 命令、浏览器工作台与 **18 个 MCP 工具中的 17 个（`openWorldHint: false`）** 均不发起任何出站网络请求；`paperrigor.registry` 采用严格懒加载（包初始化时不导入），并由 `tests/test_v030_regressions.py` 的 AST 静态守卫自动验证除 `registry.py` 外的全部源码零网络/子进程/动态导入。
2. **显式可控的在线 DOI 核验（`--verify-online` / MCP `verify_bibtex_online`）**：仅向 Crossref（`api.crossref.org`）与 OpenAlex（`api.openalex.org`）公开元数据接口发送 **DOI 字符串**，写入本地缓存文件（默认 `.paperrigor_registry_cache.json`）；若离线或接口不可达，会显式报告 `BIB-016` 与 `network_audit` 溯源信息，**绝不上传未发表稿件正文、本地数据表、精读心得或本地路径**。
3. **加固本地回环 Web 服务**：默认绑定 IPv4 `127.0.0.1`，校验 `Host`/`Origin`/`Sec-Fetch-Site` 与 `Content-Type: application/json`，限制单次请求体 ≤ 2 MiB，零外部 CDN 脚本/字体，严格 `Content-Security-Policy`。
4. **目录限定文件读取**：LaTeX `\input`/`\include`/`\subfile`、证据台账 `file:` 路径以及 `data_claims.csv` 的 `source_file` 均限制在各自根目录内，阻止越界路径读取（`PRV-003`、`EVD-006`、`DAT-001`）。

---

## 4. 许可证

- **维护者与仓库**：Kralie（`https://github.com/Kralie/PaperRigor`）
- **软件代码**：[PolyForm Noncommercial License 1.0.0](LICENSE)（`https://polyformproject.org/licenses/noncommercial/1.0.0`）
- **原创文档与教学示例**：[CC BY-NC-SA 4.0](LICENSE-DOCS)（`https://creativecommons.org/licenses/by-nc-sa/4.0/`）
- **必备声明**：分发或非商业修改须保留 [NOTICE](NOTICE) 中的 `Required Notice: Copyright 2026 Kralie (https://github.com/Kralie/PaperRigor)` 及对应许可文本。
- **适用范围与第三方声明**：本项目以源码公开、非商业使用（source-available / noncommercial）方式提供，并非 OSI 认证开源软件；商业用途请通过仓库 Issues 联系维护者 Kralie 获取单独授权。仓库内全部示例论文、精读笔记、数据表与例句库均为原创虚构通用数据；所有外部工具、公开接口、协议规范与引用文献均保留原许可与原署名，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 与 [docs/LICENSING_AND_COMPLIANCE.md](docs/LICENSING_AND_COMPLIANCE.md)。
