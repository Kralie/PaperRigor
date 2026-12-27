"""Curated cross-disciplinary academic English reading corpus and L1-L5 epistemic scale.

All 24 examples (S01-S06, H01-H06, R01-R06, E01-E06) are original synthetic STEM and
biomedical sentences authored for PaperRigor (noncommercial use; see LICENSE,
LICENSE-DOCS, and NOTICE).
"""

from __future__ import annotations

from typing import Any

EPISTEMIC_SCALE: list[dict[str, Any]] = [
    {
        "level": "L1",
        "en_label": "Strong Assertion / Exclusive Confirmation",
        "zh_label": "强断言 / 排他证实",
        "verbs": ["demonstrate", "establish", "confirm", "prove"],
        "modifiers": ["unambiguously", "exclusively", "conclusively"],
        "evidence_threshold": "Direct observation, exclusive controls, or formal mathematical proof.",
        "zh_equivalent": "明确证实、确证、严格表明",
    },
    {
        "level": "L2",
        "en_label": "Moderate-Strong Support",
        "zh_label": "中强支持 / 稳健指向",
        "verbs": ["show", "reveal", "indicate", "provide strong evidence that"],
        "modifiers": ["consistently", "markedly", "substantially"],
        "evidence_threshold": "Adequate sample size, multiple replicates, or statistically significant measurements.",
        "zh_equivalent": "表明、揭示、有力支持",
    },
    {
        "level": "L3",
        "en_label": "Neutral / Conditional Indication",
        "zh_label": "中性指向 / 条件相容",
        "verbs": ["suggest", "point to", "be consistent with", "support the view that"],
        "modifiers": ["typically", "generally", "under [condition]"],
        "evidence_threshold": "Compatible with a mechanism without exclusive decoupling.",
        "zh_equivalent": "提示、倾向于表明、与……相容",
    },
    {
        "level": "L4",
        "en_label": "Cautious Speculation / Partial Attribution",
        "zh_label": "谨慎推测 / 部分归因",
        "verbs": ["may account for", "could arise from", "likely reflects"],
        "modifiers": ["may", "could", "likely", "at least in part", "partially"],
        "evidence_threshold": "Indirect evidence or unexcluded confounding factors.",
        "zh_equivalent": "可能源于、至少部分可能归因于",
    },
    {
        "level": "L5",
        "en_label": "Open Hypothesis / Tentative Explanation",
        "zh_label": "弱猜想 / 开放假设",
        "verbs": ["one plausible explanation is", "we hypothesize", "we speculate", "remains to be tested"],
        "modifiers": ["plausibly", "potentially", "tentatively"],
        "evidence_threshold": "Discussion-level hypothesis requiring direct future verification.",
        "zh_equivalent": "一种可能的解释是、推测、尚待检验",
    },
]


READING_EXAMPLES_BANK: list[dict[str, str]] = [
    {
        "example_id": "S01",
        "module": "syntax",
        "module_zh": "长难句拆解",
        "subpattern": "Multiple post-modifiers + nominalized subject",
        "discipline": "Materials & Catalysis",
        "epistemic_level": "NEUTRAL",
        "original_sentence": (
            "The gradual degradation of catalytic selectivity observed in porous "
            "metal-organic frameworks exposed to humid air over extended cycles "
            "remains poorly understood."
        ),
        "core_meaning_zh": "多孔金属有机框架在潮湿空气中经长循环后，其催化选择性渐进退化的机理目前仍不清楚。",
        "syntax_breakdown": "Core: The gradual degradation ... remains poorly understood | Modifiers: of catalytic selectivity | observed in porous MOFs | exposed to humid air over extended cycles",
        "cn_pitfall": "把离谓语最近的 cycles 误当主语，丢失中心词 degradation。",
        "en_rewrite_improved": (
            "When porous metal-organic frameworks undergo extended cycling in humid air, "
            "their catalytic selectivity gradually degrades through a mechanism that remains poorly understood."
        ),
        "key_takeaway": "Locate the finite main verb (remains) first, then trace back to the head noun (degradation).",
    },
    {
        "example_id": "S02",
        "module": "syntax",
        "module_zh": "长难句拆解",
        "subpattern": "Parenthetical contrast separating subject and verb",
        "discipline": "Biomedical / Transcriptomics",
        "epistemic_level": "L2",
        "original_sentence": (
            "Single-cell RNA sequencing, unlike bulk transcriptomic profiling—"
            "which averages gene expression across heterogeneous cell populations—"
            "enables the identification of rare transcriptional states."
        ),
        "core_meaning_zh": "与将异质细胞群基因表达平均化的批量测序不同，单细胞 RNA 测序可识别稀有转录状态。",
        "syntax_breakdown": "Core: Single-cell RNA sequencing enables ... | Parenthetical: unlike bulk ... —which averages ...—",
        "cn_pitfall": "被双破折号隔断后错配主语。",
        "en_rewrite_improved": (
            "Unlike bulk transcriptomic profiling, which averages expression across heterogeneous "
            "cell populations, single-cell RNA sequencing resolves rare transcriptional states."
        ),
        "key_takeaway": "Skip em-dash/comma parentheticals first to connect subject directly to main verb.",
    },
    {
        "example_id": "S03",
        "module": "syntax",
        "module_zh": "长难句拆解",
        "subpattern": "Leading past participle + result/constraint chain",
        "discipline": "Fluids & Heat Transfer",
        "epistemic_level": "L2",
        "original_sentence": (
            "Evaluated under steady laminar flow conditions, the microchannel heat sink "
            "achieved a 24% reduction in peak wall temperature, thereby alleviating localized "
            "thermal stress without incurring an excessive pressure drop."
        ),
        "core_meaning_zh": "在稳态层流条件下，该微通道散热器使最高壁温降低 24%，在不引发过高风阻的前提下缓解局部热应力。",
        "syntax_breakdown": "Condition: Evaluated under steady laminar flow | Core: heat sink achieved 24% reduction | Result: thereby alleviating ... | Constraint: without incurring ...",
        "cn_pitfall": "混淆句首过去分词的逻辑主语与结果链。",
        "en_rewrite_improved": (
            "Under steady laminar flow, the microchannel heat sink reduced peak wall temperature "
            "by 24%, relieving localized thermal stress without an excessive pressure-drop penalty."
        ),
        "key_takeaway": "A leading past participle shares the main clause subject; thereby + -ing and without + -ing state benefit and trade-off.",
    },
    {
        "example_id": "S04",
        "module": "syntax",
        "module_zh": "长难句拆解",
        "subpattern": "Concession + partial negation scope",
        "discipline": "Machine Learning / Time Series",
        "epistemic_level": "L2",
        "original_sentence": (
            "While transformer-based architectures do not consistently outperform simpler "
            "linear baselines on short-horizon univariate time series, their advantage becomes "
            "pronounced when modeling irregular multivariate dependencies."
        ),
        "core_meaning_zh": "在短时域单变量序列上，Transformer 并不总是优于简单线性基线；但在不规则多变量依赖建模中优势明显。",
        "syntax_breakdown": "Partial negation: do not consistently outperform (not always, NOT never) | Scope 1: short-horizon univariate | Scope 2: irregular multivariate",
        "cn_pitfall": "将 not consistently 误读为“始终不如”（全盘否定）。",
        "en_rewrite_improved": (
            "Transformer architectures do not consistently outperform linear baselines on "
            "short-horizon univariate series, whereas they provide clear gains on irregular multivariate tasks."
        ),
        "key_takeaway": "not consistently / not always / not necessarily express partial negation, never total negation.",
    },
    {
        "example_id": "S05",
        "module": "syntax",
        "module_zh": "长难句拆解",
        "subpattern": "Fronted 'Only' inversion + exclusive prerequisite",
        "discipline": "Biostatistics / Biomarkers",
        "epistemic_level": "L2",
        "original_sentence": (
            "Only after controlling for batch-level technical variation and baseline age "
            "did the association between biomarker concentration and disease progression "
            "reach statistical significance."
        ),
        "core_meaning_zh": "仅在校正批次技术变异与基线年龄后，标志物浓度与疾病进展的关联才达到统计学显著。",
        "syntax_breakdown": "Exclusive condition: Only after controlling for ... | Inversion: did [subject] reach statistical significance",
        "cn_pitfall": "漏掉“仅在……之后才”的排他前提（暗含未校正时不显著）。",
        "en_rewrite_improved": (
            "The association between biomarker concentration and disease progression reached "
            "statistical significance only after adjusting for batch effects and baseline age."
        ),
        "key_takeaway": "Only + fronted adverbial triggers inversion and implies the claim failed before the condition was met.",
    },
    {
        "example_id": "S06",
        "module": "syntax",
        "module_zh": "长难句拆解",
        "subpattern": "Double 'that' appositive + 'rather than' focus contrast",
        "discipline": "Sensing & Instrumentation",
        "epistemic_level": "L2",
        "original_sentence": (
            "The observation that sensor drift scales with relative humidity rather than "
            "ambient temperature challenges the prevailing assumption that thermal expansion "
            "alone governs zero-point instability."
        ),
        "core_meaning_zh": "“传感器漂移随相对湿度而非环境温度变化”的观测，质疑了“热膨胀单独主导零点不稳定”的主流假设。",
        "syntax_breakdown": "Subject: The observation [that ... A rather than B] | Verb: challenges | Object: the prevailing assumption [that ... alone]",
        "cn_pitfall": "丢失 rather than 排他对比与 alone 唯一性限定。",
        "en_rewrite_improved": (
            "Because sensor drift scales with relative humidity rather than ambient temperature, "
            "thermal expansion alone cannot explain the observed zero-point instability."
        ),
        "key_takeaway": "In double-that sentences, grab the central verb (challenges) first to split claim from target assumption.",
    },
    {
        "example_id": "H01",
        "module": "hedge",
        "module_zh": "语气强弱辨析",
        "subpattern": "L1 strong assertion / exclusive confirmation",
        "discipline": "Analytical Chemistry",
        "epistemic_level": "L1",
        "original_sentence": (
            "Isotope-labeling experiments unambiguously demonstrate that oxygen atoms in "
            "the product originate exclusively from water rather than dissolved O2."
        ),
        "core_meaning_zh": "同位素示踪实验以排他性直接证据证实，产物氧原子完全来自水而非溶解氧。",
        "syntax_breakdown": "Evidence: Isotope-labeling | L1 boosters: unambiguously demonstrate + exclusively",
        "cn_pitfall": "人为削弱排他性直接实测证据，或在存在交叉污染时滥用 L1。",
        "en_rewrite_improved": (
            "Isotope-labeling experiments indicate that the majority of oxygen atoms in the "
            "product (>96%) originate from water rather than dissolved O2."
        ),
        "key_takeaway": "Reserve unambiguously/exclusively (L1) for airtight direct controls; downgrade to L2 with % if any cross-contamination remains.",
    },
    {
        "example_id": "H02",
        "module": "hedge",
        "module_zh": "语气强弱辨析",
        "subpattern": "L2 moderate-strong support + temporal precedence (not causality)",
        "discipline": "Clinical Imaging",
        "epistemic_level": "L2",
        "original_sentence": (
            "Longitudinal imaging across 180 participants provides compelling evidence that "
            "early cartilage thinning precedes radiographic joint-space narrowing."
        ),
        "core_meaning_zh": "180 人纵向影像为“早期软骨变薄先于关节间隙变窄”提供有力证据，但未宣称因果。",
        "syntax_breakdown": "Sample: 180 participants | L2 cue: provides compelling evidence | Temporal verb: precedes (not causes)",
        "cn_pitfall": "把时序动词 precedes 误译或误引为因果关系 causes。",
        "en_rewrite_improved": (
            "Longitudinal imaging of 180 participants indicates that early cartilage thinning "
            "consistently precedes radiographic joint-space narrowing."
        ),
        "key_takeaway": "Distinguish temporal order (precedes) from causality (causes) when citing observational cohorts.",
    },
    {
        "example_id": "H03",
        "module": "hedge",
        "module_zh": "语气强弱辨析",
        "subpattern": "L3 neutral conditional indication",
        "discipline": "Electrochemistry / Energy Storage",
        "epistemic_level": "L3",
        "original_sentence": (
            "Under moderate cycling rates, these impedance spectra suggest that interfacial "
            "resistance, rather than bulk diffusion, limits capacity retention."
        ),
        "core_meaning_zh": "在中等循环倍率下，阻抗谱提示界面电阻而非体相扩散限制容量保持率，但非排他证实。",
        "syntax_breakdown": "Condition: Under moderate cycling rates | L3 verb: suggest that",
        "cn_pitfall": "引用时丢弃倍率条件并将 suggest 拔高为“证明”。",
        "en_rewrite_improved": (
            "At moderate cycling rates, the impedance spectra are consistent with interfacial "
            "resistance—rather than bulk diffusion—limiting capacity retention."
        ),
        "key_takeaway": "Never inflate an L3 'suggest' or 'consistent with' source claim into an L1 'prove' citation.",
    },
    {
        "example_id": "H04",
        "module": "hedge",
        "module_zh": "语气强弱辨析",
        "subpattern": "L4 cautious speculation + partial attribution",
        "discipline": "Environmental Physics",
        "epistemic_level": "L4",
        "original_sentence": (
            "The attenuated nocturnal warming observed in irrigated valleys may arise, "
            "at least in part, from enhanced latent heat flux."
        ),
        "core_meaning_zh": "灌溉谷地夜间增温趋缓至少部分可能源于潜热通量增强，仍留出其他因素空间。",
        "syntax_breakdown": "L4 double scope: may arise + at least in part",
        "cn_pitfall": "抹去情态缓冲直接写成因果，或堆砌 might possibly perhaps。",
        "en_rewrite_improved": (
            "Enhanced latent heat flux may partially account for the attenuated nocturnal "
            "warming observed in irrigated valleys."
        ),
        "key_takeaway": "Use single clean hedges (may partially account for); avoid stacked hedges like 'might possibly'.",
    },
    {
        "example_id": "H05",
        "module": "hedge",
        "module_zh": "语气强弱辨析",
        "subpattern": "L5 open hypothesis / untested speculation",
        "discipline": "Computational Neuroscience",
        "epistemic_level": "L5",
        "original_sentence": (
            "One plausible explanation is that transient synaptic pruning modulates network "
            "sparsity during early learning, although this hypothesis remains to be tested directly."
        ),
        "core_meaning_zh": "作者提出一种合理解释，并明示该假说尚未直接检验。",
        "syntax_breakdown": "L5 markers: One plausible explanation is + remains to be tested directly",
        "cn_pitfall": "文献综述中把 L5 开放猜想引作已证实结论。",
        "en_rewrite_improved": (
            "Transient synaptic pruning may modulate network sparsity during early learning; "
            "however, direct perturbation experiments are needed to test this mechanism."
        ),
        "key_takeaway": "Always tag L5 hypotheses ('plausible', 'remains to be tested') in reading notes to prevent citation inflation.",
    },
    {
        "example_id": "H06",
        "module": "hedge",
        "module_zh": "语气强弱辨析",
        "subpattern": "Evidence-tone inversion + redundant double hedge",
        "discipline": "General Computing & Engineering",
        "epistemic_level": "L1",
        "original_sentence": (
            "Our preliminary simulations clearly prove that the algorithm will definitely work "
            "in all real-world settings, though it might possibly show slight delays."
        ),
        "core_meaning_zh": "初步仿真仅支撑基准工况有效性，原句存在证据与语气倒挂及双重冗余弱化。",
        "syntax_breakdown": "Mismatch: preliminary simulations × clearly prove / definitely / all real-world | Redundant hedge: might possibly",
        "cn_pitfall": "照单全收失衡表述。",
        "en_rewrite_improved": (
            "Preliminary simulations indicate that the algorithm performs effectively across "
            "the tested benchmarks, although hardware validation is required to quantify latency "
            "under real-world operating conditions."
        ),
        "key_takeaway": "Match epistemic verb strength to evidence tier: preliminary simulations pair with 'indicate'/'suggest', never 'prove'.",
    },
    {
        "example_id": "R01",
        "module": "result",
        "module_zh": "结果与推断边界",
        "subpattern": "Comma + present participle smuggling mechanism inference",
        "discipline": "Biochemistry / Enzymology",
        "epistemic_level": "L1",
        "original_sentence": (
            "Adding 5 mM Mg2+ increased catalytic turnover by 3.2-fold (p < 0.001), "
            "confirming that divalent cations stabilize the transition state."
        ),
        "core_meaning_zh": "实测仅得转化数提高 3.2 倍；“稳定过渡态”属于未经本句直接测量的机理推断。",
        "syntax_breakdown": "Observation: increased turnover 3.2-fold | Smuggled inference: , confirming that ...",
        "cn_pitfall": "把伴随分词里的机理推断当成直接实测。",
        "en_rewrite_improved": (
            "Adding 5 mM Mg2+ increased catalytic turnover by 3.2-fold (p < 0.001). "
            "This rate enhancement is consistent with divalent-cation stabilization of the "
            "transition state, although direct structural evidence is required."
        ),
        "key_takeaway": "Audit every ', confirming/proving that ...' clause: separate measured outcome from mechanistic hypothesis.",
    },
    {
        "example_id": "R02",
        "module": "result",
        "module_zh": "结果与推断边界",
        "subpattern": "Past-to-present tense shift marking observation vs inference",
        "discipline": "Condensed Matter Physics",
        "epistemic_level": "L2",
        "original_sentence": (
            "Electrical resistivity dropped sharply below 42 K, which indicates that a phase "
            "transition alters the dominant carrier-scattering mechanism."
        ),
        "core_meaning_zh": "过去时 dropped 报告本次观测曲线拐点；现在时 indicates/alters 标志作者转向一般性物理推断。",
        "syntax_breakdown": "Past (observation): dropped sharply below 42 K | Present (inference): which indicates ... alters",
        "cn_pitfall": "倒置实测结果与推论因果方向。",
        "en_rewrite_improved": (
            "The measured resistivity dropped sharply below 42 K, suggesting a phase transition "
            "that modifies the dominant carrier-scattering mechanism."
        ),
        "key_takeaway": "In Results sections, past tense usually marks this study's measurement; present tense shifts to interpretation.",
    },
    {
        "example_id": "R03",
        "module": "result",
        "module_zh": "结果与推断边界",
        "subpattern": "Hidden causal attribution via 'due to'",
        "discipline": "Clinical / Public Health",
        "epistemic_level": "L2",
        "original_sentence": (
            "Hospital readmission rates fell by 14% after the digital follow-up rollout "
            "due to improved medication adherence."
        ),
        "core_meaning_zh": "再入院率在随访上线后下降 14% 是时间先后观测；“因服药依从性提升”则是未在本句实测的因果归因。",
        "syntax_breakdown": "Observation: fell by 14% after rollout | Hidden causal leap: due to improved medication adherence",
        "cn_pitfall": "把前后时间变化直接当成已验证中介因果。",
        "en_rewrite_improved": (
            "Hospital readmission rates declined by 14% following the digital follow-up rollout; "
            "whether this reduction reflects improved medication adherence or concurrent care "
            "changes remains to be established."
        ),
        "key_takeaway": "Whenever reading 'due to / driven by', verify whether the mediator was directly measured.",
    },
    {
        "example_id": "R04",
        "module": "result",
        "module_zh": "结果与推断边界",
        "subpattern": "Non-significance (p > 0.05) conflated with proof of no effect",
        "discipline": "Tribology / Statistics",
        "epistemic_level": "L1",
        "original_sentence": (
            "No statistically significant difference was detected between the two coatings "
            "(p = 0.18, n = 6 per group), proving that surface roughness has no effect on wear rate."
        ),
        "core_meaning_zh": "每组 n = 6 时未检出显著差异（p = 0.18）是统计发现，但小样本低功效下绝不能推论“无效应”。",
        "syntax_breakdown": "Statistical finding: p = 0.18, n = 6 | Fallacy: proving that ... has no effect",
        "cn_pitfall": "犯“缺证据即无效应（absence of evidence = evidence of absence）”谬误。",
        "en_rewrite_improved": (
            "Wear rates did not differ significantly between the two coatings (p = 0.18, "
            "n = 6 per group); however, the small sample size limits statistical power to rule out "
            "moderate roughness effects."
        ),
        "key_takeaway": "Non-significant p-values never prove 'no effect' without an equivalence test or power/CI analysis.",
    },
    {
        "example_id": "R05",
        "module": "result",
        "module_zh": "结果与推断边界",
        "subpattern": "High goodness-of-fit (R^2) over-interpreted as sole mechanism",
        "discipline": "Chemical Engineering",
        "epistemic_level": "L1",
        "original_sentence": (
            "The kinetic dataset is well described by a pseudo-second-order model (R² = 0.994), "
            "which demonstrates that chemisorption is the sole rate-limiting step."
        ),
        "core_meaning_zh": "拟二级方程高 R² 只是数学拟合结果，不能唯一反推化学吸附为唯一控速步骤。",
        "syntax_breakdown": "Fit: well described by ... (R² = 0.994) | Overclaim: demonstrates ... sole rate-limiting step",
        "cn_pitfall": "将曲线拟合吻合等同于物理机理唯一性。",
        "en_rewrite_improved": (
            "A pseudo-second-order model fits the kinetic dataset closely (R² = 0.994); while "
            "compatible with chemisorption control, spectroscopic or activation-energy measurements "
            "are needed to identify the rate-limiting mechanism."
        ),
        "key_takeaway": "High R² establishes model compatibility, not unique mechanistic proof.",
    },
    {
        "example_id": "R06",
        "module": "result",
        "module_zh": "结果与推断边界",
        "subpattern": "Benchtop test extrapolated to field/real-world guarantee",
        "discipline": "Control & Robotics",
        "epistemic_level": "L1",
        "original_sentence": (
            "In indoor benchtop tests at 20 °C, the controller maintained tracking error below "
            "0.8 mm over 100 cycles, ensuring reliable autonomous operation in outdoor field environments."
        ),
        "core_meaning_zh": "室内 20 °C 台架 100 次循环误差 < 0.8 mm 是受控实测；“保证户外现场可靠运行”属于跨工况外推承诺。",
        "syntax_breakdown": "Measured scope: indoor benchtop 20 °C, 100 cycles | Extrapolation: ensuring reliable outdoor operation",
        "cn_pitfall": "忽略室内台架与户外复杂扰动的工况边界。",
        "en_rewrite_improved": (
            "In indoor benchtop tests at 20 °C, the controller maintained tracking error below "
            "0.8 mm across 100 cycles, establishing a baseline for subsequent field trials under "
            "outdoor disturbances."
        ),
        "key_takeaway": "Keep measured scope explicit; frame future transfer as 'establishing a baseline for', not 'ensuring'.",
    },
    {
        "example_id": "E01",
        "module": "equation",
        "module_zh": "公式与图注精读",
        "subpattern": "Equation 4-slot check: identity, symbols, evaluation point, validity",
        "discipline": "Transport / Porous Media",
        "epistemic_level": "L3",
        "original_sentence": (
            "The effective diffusivity D_eff is approximated by D_eff = (ε / τ) D_0, where ε denotes "
            "the open porosity, τ represents the tortuosity factor (τ ≥ 1), and D_0 is the bulk "
            "molecular diffusivity evaluated at the operating temperature T, valid in the continuum regime (Kn << 1)."
        ),
        "core_meaning_zh": "在连续介质区（Kn ≪ 1），有效扩散系数可近似为开口孔隙率与曲折因子之比乘以温度 T 下的体相扩散系数。",
        "syntax_breakdown": "Identity: is approximated by | Symbols: ε, τ≥1, D_0 | Eval point: evaluated at T | Validity: valid in Kn << 1",
        "cn_pitfall": "丢掉近似身份、τ≥1 与 Kn≪1 失效边界。",
        "en_rewrite_improved": (
            "The effective diffusivity D_eff is approximated by D_eff = (ε / τ) D_0, where ε denotes "
            "open porosity, τ is the tortuosity factor (τ ≥ 1), and D_0 is the bulk diffusivity "
            "evaluated at temperature T, valid for Kn << 1."
        ),
        "key_takeaway": "Always extract 4 slots from equation prose: identity (exact/approx), symbols, evaluated-at point, and valid-for regime.",
    },
    {
        "example_id": "E02",
        "module": "equation",
        "module_zh": "公式与图注精读",
        "subpattern": "Asymptotic limits, scaling law, and feasible domain",
        "discipline": "Applied Mathematics / Optimization",
        "epistemic_level": "L1",
        "original_sentence": (
            "In the limit as λ → 0, the regularized objective J(θ) = L(θ) + λ‖θ‖₂² reduces to "
            "the unpenalized empirical loss L(θ), whereas for large λ the penalty term dominates "
            "and shrinks ‖θ‖₂ inversely with λ, subject to θ ∈ Θ."
        ),
        "core_meaning_zh": "在约束 θ ∈ Θ 下，λ → 0 时目标函数退化为经验损失；λ 很大时惩罚项主导并使参数范数随 λ 反比收缩。",
        "syntax_breakdown": "Limit 1: reduces to L(θ) | Limit 2: dominates & scales inversely with λ | Constraint: subject to θ ∈ Θ",
        "cn_pitfall": "未读懂 reduces to（退化为）与 scales inversely with（反比标度）。",
        "en_rewrite_improved": (
            "As λ → 0, J(θ) reduces to L(θ); conversely, in the large-λ regime, regularization "
            "dominates and drives ‖θ‖₂ to scale inversely with λ over the feasible set Θ."
        ),
        "key_takeaway": "Track math verbs carefully: reduces to, dominates, scales inversely with, subject to.",
    },
    {
        "example_id": "E03",
        "module": "equation",
        "module_zh": "公式与图注精读",
        "subpattern": "Integration, dimensionless normalization, and apparent parameter extraction",
        "discipline": "Reaction Kinetics",
        "epistemic_level": "L2",
        "original_sentence": (
            "Integrating the rate law with respect to time from t = 0 to t yields the normalized "
            "concentration C(t)/C_0 = exp(−kt), where the apparent first-order rate constant k (s⁻¹) "
            "is extracted from the slope of ln[C(t)/C_0] versus t."
        ),
        "core_meaning_zh": "对速率方程从 0 积到 t 得归一化指数衰减，其中表观一级速率常数 k（s⁻¹）由对数曲线斜率提取。",
        "syntax_breakdown": "Operation: Integrating w.r.t. time | Normalized ratio: C(t)/C_0 | Qualifier: apparent k (s⁻¹) | Extraction: negative slope of ln plot",
        "cn_pitfall": "漏掉 apparent（表观非本征）、ln 对数变换与负斜率符号。",
        "en_rewrite_improved": (
            "Integrating the rate law from t = 0 to t gives C(t)/C_0 = exp(−kt), where the apparent "
            "first-order rate constant k (s⁻¹) equals the negative slope of ln[C(t)/C_0] plotted against t."
        ),
        "key_takeaway": "Flag 'apparent' (effective, not intrinsic) and 'normalized' (dimensionless) when recording parameters from papers.",
    },
    {
        "example_id": "E04",
        "module": "equation",
        "module_zh": "公式与图注精读",
        "subpattern": "Curve caption 5 slots: encoding, replicates, SD vs CI, fit, normalization",
        "discipline": "Life Sciences / Kinetics",
        "epistemic_level": "L2",
        "original_sentence": (
            "Fig. 3. Recovery kinetics following thermal shock across three salinity levels. "
            "Solid lines and shaded bands represent the mean and ±1 SD of n = 5 independent biological "
            "replicates; dashed curves indicate two-parameter exponential fits. The vertical dotted line "
            "marks the onset of recovery (t = 0 min). Data are normalized to pre-shock baseline values."
        ),
        "core_meaning_zh": "实线/阴影为 n = 5 独立生物学重复的均值±1 SD，虚线为双参数指数拟合，数据以热激前基线归一化。",
        "syntax_breakdown": "Encoding: solid=mean±SD, dashed=fit, dotted=t=0 | Stats: n=5 biological replicates | Normalization: pre-shock baseline",
        "cn_pitfall": "混淆 SD 与 95% CI，混淆实测曲线与拟合曲线。",
        "en_rewrite_improved": (
            "Fig. 3. Recovery kinetics following thermal shock across three salinity levels. Solid lines "
            "and shaded bands denote the mean ± 1 SD of n = 5 independent biological replicates, whereas "
            "dashed curves show two-parameter exponential fits; data are normalized to pre-shock baselines."
        ),
        "key_takeaway": "Check every curve caption for error-band definition (SD vs SEM vs CI), replicate type, fit vs raw data, and normalization.",
    },
    {
        "example_id": "E05",
        "module": "equation",
        "module_zh": "公式与图注精读",
        "subpattern": "Box-plot caption: center line, IQR whiskers, control reference, post hoc test",
        "discipline": "Materials Testing / Biostatistics",
        "epistemic_level": "L2",
        "original_sentence": (
            "Fig. 5. Comparison of tensile modulus across fabrication batches (a) and annealing "
            "temperatures (b). Box plots show the median (center line), interquartile range (IQR; box limits), "
            "and 1.5× IQR whiskers; individual circles denote single specimens (n = 12 per group). "
            "Asterisks denote statistically significant differences relative to the as-cast control "
            "(*p < 0.05, **p < 0.01; Kruskal-Wallis test with Dunn's post hoc correction); n.s., not significant."
        ),
        "core_meaning_zh": "箱线为中位数与 IQR/1.5×IQR 须线（每组 n = 12），星号为经多重校正后相对铸态对照的显著差异。",
        "syntax_breakdown": "Geometry: median + IQR + 1.5xIQR | Reference: relative to as-cast control | Test: Kruskal-Wallis + Dunn post hoc",
        "cn_pitfall": "把中位数/IQR 误读为均值/SD，把相对固定对照误读为任意两两比较。",
        "en_rewrite_improved": (
            "Fig. 5. Tensile modulus across fabrication batches (a) and annealing temperatures (b). "
            "Boxes span the IQR around the median with 1.5× IQR whiskers, overlaid with individual "
            "specimens (n = 12 per group); asterisks indicate significance versus the as-cast control "
            "(*p < 0.05, **p < 0.01; Kruskal-Wallis test with Dunn's post hoc correction)."
        ),
        "key_takeaway": "Verify box-plot geometry (median vs mean), comparison baseline ('relative to'), and multiple-testing correction.",
    },
    {
        "example_id": "E06",
        "module": "equation",
        "module_zh": "公式与图注精读",
        "subpattern": "Microscopy caption: controls, inset scale bar, and 'Note that' artifact caveat",
        "discipline": "Materials Characterization / Imaging",
        "epistemic_level": "L2",
        "original_sentence": (
            "Fig. 2. Cross-sectional SEM micrographs of pristine (a) and cycled (b) electrodes. "
            "White arrowheads highlight interfacial microcracks; the inset in (b) shows a 4× magnified "
            "view of the boxed region. Note that bright edge contrast along the top surface arises from "
            "charging artifacts rather than compositional enrichment. Scale bars, 10 μm (main panels) and 2 μm (inset)."
        ),
        "core_meaning_zh": "对比原始与循环电极 SEM，白箭头示微裂纹；顶缘亮衬度系电镜荷电伪影而非成分富集；主图/插图标尺不同。",
        "syntax_breakdown": "Panels: pristine (a) vs cycled (b) | High-risk caveat: Note that ... charging artifacts | Dual scale bars: 10 μm & 2 μm",
        "cn_pitfall": "忽略末尾 Note that 伪影备注而把亮边误读为元素富集。",
        "en_rewrite_improved": (
            "Fig. 2. Cross-sectional SEM micrographs of pristine (a) and cycled (b) electrodes. "
            "White arrowheads mark interfacial microcracks, and the inset in (b) magnifies the boxed "
            "region 4×. Note that bright contrast along the top edge reflects charging artifacts rather "
            "than compositional enrichment. Scale bars, 10 μm (main panels) and 2 μm (inset)."
        ),
        "key_takeaway": "Always scan captions for 'Note that...' / 'artifact' / dual scale bars before citing visual evidence.",
    },
]


def list_reading_examples(module: str | None = None) -> list[dict[str, str]]:
    """Return curated reading examples optionally filtered by module."""
    if not module or module.lower() == "all":
        return list(READING_EXAMPLES_BANK)
    mod = module.strip().lower()
    return [ex for ex in READING_EXAMPLES_BANK if ex["module"].lower() == mod]


def get_reading_example(example_id: str) -> dict[str, str] | None:
    """Lookup a single curated example by ID (case-insensitive)."""
    target = example_id.strip().upper()
    for ex in READING_EXAMPLES_BANK:
        if ex["example_id"].upper() == target:
            return ex
    return None
