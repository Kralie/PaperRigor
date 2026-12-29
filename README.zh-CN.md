# PaperRigor v0.8.1（简体中文说明）

**本地优先、Agent 原生的研究生科研质检工作台：做减法、聚焦 AI 辅助写作真实高风险——引文核验与语气偏移、无 CSV 改版自洽、5 分钟人工核对清单、可选定量核验与轻量 `recman` 桥接**

[English README](README.md) · [简体中文说明](README.zh-CN.md) · [规则与期刊配置](docs/RULES_AND_PROFILES.md) · [安装与使用手册](docs/INSTALL_AND_USAGE.md) · [recman 轻量桥接契约](docs/RECMAN_BRIDGE_CONTRACT.md) · [许可证与合规说明](docs/LICENSING_AND_COMPLIANCE.md) · [Agent Skill](skills/paperrigor/SKILL.md)

---

## 为什么做 v0.8.x 减法迭代？

真实使用 AI 辅助写论文时，低级拼写或表面格式很少是主要痛点，真正容易在投稿或答辩前“翻车”的风险集中在四件事：
- **引文核验盲区与语气偏移**：把原文献的谨慎推测（L4 `may partially account for`）改写成强断言（L1/L2 `proved/showed`）；或者 `.bib` 缺 DOI / 联网失败却被静默当成“通过”。
- **多轮 AI 改稿后的前后自相矛盾（即使手头根本没有 CSV 表）**：结果段改了 `n = 12` 或 `13.8 ms`，摘要或方法段还留着旧的 `n = 8`、`12.4 ms`，或同一指标前文写“仿真”后文写“实测”。
- **并非人人都会为每篇论文维护 CSV 表格**：强要求写 13 列 `data_claims.csv` 门槛太高，却又不能靠手写脆弱的 Excel 解析器来赌运气。
- **多论文/多版本目录中的过期证据**：稿件引用的图表或数据文件在 `recman` 中已被新版本取代，却忘记同步更新。

**PaperRigor v0.8.1** 坚持**做减法、零第三方运行时依赖、向后兼容 v0.7.1，且保持整洁的 18 个 MCP 工具不膨胀**：

1. **诚实引文核验与覆盖度报告（`paperrigor bib --verify-online`）**：本地卫生审计（`BIB-001`–`BIB-012`）与显式可选 Crossref/OpenAlex 在线 DOI 核验（`BIB-013`–`BIB-017`）。`@article`/`@inproceedings` 缺 DOI 明确报 **`BIB-017`（P2 核验盲区，绝不当成 P0 假文献）**；`@book`/`@phdthesis`/`@techreport`/`@misc` 及 `submitted`/`in prep` 干净豁免（`SKIPPED_NON_DOI_TYPE`，0 告警）；并输出结构化 **`verification_coverage`**，绝不把未核验条目显示为笼统 `PASS`。
2. **极简 3 列引文语气偏移核查（`CIT-005` + `paperrigor read`）**：既兼容完整 Zotero/Obsidian 精读笔记，也支持直接用极简 3 列 **`citation_strength.csv`**（`citekey,max_strength,source_quote_or_note`）自动捕获 `L3 -> L1`（P2）与无缓和 `L4/L5 -> L2`（P1）语气升级，并内置否定词、缓和词与“本文/我们”主语守卫，防止误报。
3. **无 CSV 稿件改版前后自洽检查（`CON-001`–`CON-003`）**：无需任何 CSV 即可自动核查跨章节总样本量漂移（`CON-001`，内置亚组/脱落/前人文献/仿真豁免）、同图/同表题注与正文 `n` 或 `mean ± SD` 冲突（`CON-002`）以及重复 `pr:metric=`/`pr:claim=` 标签与核心标题指标（`accuracy`/`AUROC`/`F1`/`sensitivity`/`RMSE`/`MAE`/`R²`/`efficiency`）跨段漂移（`CON-003`，支持 SI 单位换算与粗精度双向舍入容差，如摘要 `12.4 ms` 与正文 `12.42 ms` 正常通过，但 `12.4 ms` vs `14.1 ms` 报错）；配合 `--focus ai_risks` 或 `--profile ai_draft` 将 13 条表层润色规则折叠至 `folded_surface_findings`，优先聚焦高风险项。
4. **分层定量核对——L0 无表 / L1 极简 / L2 完整表（`paperrigor data`）**：
   - **L0（零 CSV）**：`paperrigor data audit-sheet manuscript.md` 一键抽取正文高风险数字（样本量、均值±标准差、百分比/`pp`、`p` 值、带单位指标）生成 5 分钟人工核对清单（Markdown/CSV/JSON）。
   - **L1（极简键值）**：可选 `metrics.json` 搭配 `% pr:metric=KEY` / `<!-- pr:metric=KEY -->` 或唯一锚点即可机器复核（`paperrigor data init --metrics` / `paperrigor check --metrics`）。
   - **L2（完整来源表）**：完整保留 v0.7.1 `data_claims.csv`（CSV/TSV/JSON + 精确 `Decimal` 算术，`DAT-001`–`DAT-006`）；**明确不手写 `.xlsx` 解析器**。
5. **与 `recman` 保持松耦合的轻量证据桥接（`paperrigor bridge check` / `--recman-bridge`）**：纯只读消费 `recman v0.6+` 12 列与 17 列 `evidence_bridge.csv` 快照（永不导入或执行 `recman.py`），明确定义连接键、稿件作用域（`--bridge-scope auto|manuscript|project`，防止多论文项目跨稿误报）、快照新鲜度（对比 `exported_at_utc`/文件 mtime 与稿件 mtime 及 `--bridge-max-age-hours`）、多跳 `superseded_by` 追踪、字段哈希自洽校验（`sha256` 与 `sha256_12` 矛盾即报 `BRG-003`）及可选只读 `--recman-root` SHA-256 校验（优先校验完整 64 位 `sha256`，保留 12 列 `sha256_12` 兼容，`BRG-001`–`BRG-004`）。详见 [docs/RECMAN_BRIDGE_CONTRACT.md](docs/RECMAN_BRIDGE_CONTRACT.md)。
6. **现代 Agent 原生直调与审稿答复闭环**：保留精确 **18 个 stdio MCP 工具**（17 个严格本地 `openWorldHint: false`，仅 `verify_bibtex_online` 显式联网）、**6 个只读资源**、**5 套工作流提示词**、**72 条规则**、**8 套配置**，以及完整同行评审答复（`REB-001`–`REB-006`）与双语本地浏览器工作台（`paperrigor serve`）。

---

## 1. 安装与运行（零运行时依赖，支持离线或在线）

仅需 **Python 3.10+**，**零第三方运行时依赖**（纯 Python 标准库）。

```bash
# 方式 A（推荐，完全离线）：安装随发布提供的预构建通用 wheel
pip install --no-index --no-deps paperrigor-0.8.1-py3-none-any.whl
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

## 2. 快速上手

### A. AI 辅助写稿高频场景（零 CSV → L0/L1 → 引文与桥接）

```bash
# 1. 高风险聚焦审计（自动运行 CON-001..003、CIT-005、L1 metrics.json 与 recman 桥接）
paperrigor check examples/ai_draft_revision/manuscript_ai_drift.md \
  --profile ai_draft --focus ai_risks \
  --bib examples/ai_draft_revision/references.bib \
  --reading-notes examples/ai_draft_revision/citation_strength.csv \
  --metrics examples/ai_draft_revision/metrics.json \
  --recman-bridge examples/ai_draft_revision/evidence_bridge.csv

# 2. 零 CSV：5 分钟人工核对清单（L0，支持 markdown / csv / json）
paperrigor data audit-sheet examples/ai_draft_revision/manuscript_clean.md --format markdown

# 3. 可选 L1 极简 metrics.json 或 L2 完整 data_claims.csv 核验
paperrigor data init metrics.json --metrics
paperrigor data check --metrics examples/ai_draft_revision/metrics.json \
  --manuscript examples/ai_draft_revision/manuscript_clean.md
paperrigor data check examples/classroom_data_claims/data_claims.csv \
  --manuscript examples/classroom_data_claims/manuscript_clean.md

# 4. 显式联网核验 DOI（输出 verification_coverage，缺 DOI 报 BIB-017 P2 盲区而非假文献）
paperrigor bib examples/ai_draft_revision/references.bib --verify-online --mailto <your-email>

# 5. 独立检查 recman 导出的 evidence_bridge.csv（只读，按当前稿件作用域过滤）
paperrigor bridge check examples/ai_draft_revision/evidence_bridge.csv \
  --manuscript examples/ai_draft_revision/manuscript_clean.md --bridge-scope manuscript

# 6. 传统精读/中文学位论文/审稿答复工作流（100% 兼容 v0.7.1）
paperrigor read decode --text "There was no statistically significant difference (p = 0.14), proving no effect."
paperrigor check examples/zh_battery_thesis/thesis_excerpt_draft.md \
  --bib examples/zh_battery_thesis/references.bib \
  --ledger examples/zh_battery_thesis/evidence_ledger.csv \
  --reading-notes examples/zh_battery_thesis/reading_notes \
  --profile thesis
paperrigor rebuttal check examples/zh_battery_thesis/rebuttal_clean_zh.md \
  --comments examples/zh_battery_thesis/reviewer_comments_zh.txt \
  --manuscript examples/zh_battery_thesis/thesis_excerpt_clean.md
```

### B. 接入现代 AI Agent（Codex CLI / Claude Code / Cursor）

```bash
paperrigor init ./my_paper --profile ai_draft --with-agent
paperrigor agent --client codex   # 或 claude | cursor | zero-install
paperrigor mcp                    # 启动 18 工具零依赖 stdio MCP 服务
```

### C. 启动双语本地浏览器工作台（6 大标签页）

```bash
paperrigor serve --host 127.0.0.1 --port 8765
# 无桌面/SSH 环境请加 --no-open
```

---

## 3. 经验证的本地优先与联网数据流边界

1. **默认 100% 本地运行**：全部默认 CLI 命令（`check`、`data`、`bridge`、`read`、`bib`、`evidence`、`rebuttal`、`checklist`、`phrasebank`、`init`、`serve`、`mcp`）与 **18 个 MCP 工具中的 17 个（`openWorldHint: false`）** 零出站网络请求；`paperrigor.registry` 严格懒加载，由 `tests/test_v030_regressions.py` AST 守卫静态验证。
2. **显式可控在线核验（`--verify-online` / MCP `verify_bibtex_online`）**：仅向 Crossref 与 OpenAlex 发送 **纯 DOI 字符串** 并写入本地缓存；离线或不可达时显式报告 `BIB-016` 与 `network_audit`，缺 DOI 显式报告 `BIB-017` 与 `verification_coverage`，**绝不上传稿件正文、数据表、精读笔记或本地路径**。
3. **目录限定只读 I/O 与本地回环加固**：LaTeX `\input`/`\subfile`、台账 `file:`、`data_claims.csv` `source_file` 以及可选只读 `--recman-root` SHA-256 校验均严格限制在各自根目录内（`PRV-003`、`EVD-006`、`DAT-001`、`BRG-001`）。

---

## 4. 许可证

- **维护者与仓库**：Kralie（`https://github.com/Kralie/PaperRigor`）
- **软件代码**：[PolyForm Noncommercial License 1.0.0](LICENSE)（`https://polyformproject.org/licenses/noncommercial/1.0.0`）
- **原创文档与教学示例**：[CC BY-NC-SA 4.0](LICENSE-DOCS)（`https://creativecommons.org/licenses/by-nc-sa/4.0/`）
- **必备声明**：分发或非商业修改须保留 [NOTICE](NOTICE) 中的 `Required Notice: Copyright 2026 Kralie (https://github.com/Kralie/PaperRigor)` 及对应许可文本。
- **适用范围与第三方声明**：本项目以源码公开、非商业使用（source-available / noncommercial）方式提供，并非 OSI 认证开源软件；商业用途请通过仓库 Issues 联系维护者 Kralie 获取单独授权。仓库内全部示例论文、精读笔记、数据表与例句库均为原创虚构通用数据；所有外部工具、公开接口、协议规范与引用文献均保留原许可与原署名，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 与 [docs/LICENSING_AND_COMPLIANCE.md](docs/LICENSING_AND_COMPLIANCE.md)。
