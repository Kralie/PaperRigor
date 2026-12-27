"""Generic bilingual (EN/ZH) academic phrasebank contrasting overclaimed vs. grounded writing."""

from __future__ import annotations

from typing import Any

PHRASEBANK: list[dict[str, Any]] = [
    {
        "id": "PHR-01",
        "category": "Title & Novelty",
        "category_zh": "标题与新颖性克制",
        "weak_en": "A Novel First-Ever Revolutionary Thin-Film Flow Sensor with Perfect Accuracy",
        "weak_zh": "一种全新的、首次实现完美精度的高性能薄膜流量传感器",
        "strong_en": "Sensitivity Calibration and Thermal-Drift Bounds of a Dual-Bridge Microfluidic Flow Sensor",
        "strong_zh": "双桥微流控薄膜流量传感器的灵敏度标定与热漂边界实验研究",
        "why": "APS and Optica policies discourage 'first/new/novel' hype; naming the mechanism and validation scope is stronger and verifiable.",
    },
    {
        "id": "PHR-02",
        "category": "Introduction (CARS Move 2)",
        "category_zh": "引言缺口锚定（CARS Move 2）",
        "weak_en": "Many researchers studied flow sensors [1-15]. In this paper we propose a better sensor.",
        "weak_zh": "许多学者研究了流量传感器[1-15]。本文提出了一种更好的传感器。",
        "strong_en": "Although prior thermal flow sensors achieve sub-millisecond response in dry air [1, 2], their calibration stability under pulsating two-phase flow remains insufficiently quantified.",
        "strong_zh": "尽管已有热式流量传感器在干空气稳态流下实现了亚毫秒级响应[1,2]，但其在脉动两相流工况下的标定漂移规律仍缺乏定量表征。",
        "why": "Replaces literature name-dropping with a verifiable regime/coupling gap before introducing the study contribution.",
    },
    {
        "id": "PHR-03",
        "category": "Quantitative Gains (pp vs %)",
        "category_zh": "定量提升（百分点 vs 相对值）",
        "weak_en": "Our trench design dramatically improved thermal efficiency by 18%.",
        "weak_zh": "我们的隔热槽结构全面碾压基线，将热效率惊人提升了 18%。",
        "strong_en": "Under 25 +/- 1 C ambient conditions (n = 5 devices), adding the isolation trench raised measured efficiency from 50.0% to 59.0% (+9.0 percentage points, or +18.0% relative).",
        "strong_zh": "在 25 ± 1 °C 室温条件下（n = 5 颗器件），引入隔热槽使实测效率由 50.0% 升至 59.0%（绝对提升 9.0 个百分点，相对提升 18.0%）。",
        "why": "Eliminates percentage-point vs. relative-% ambiguity and binds the claim to conditions and sample size.",
    },
    {
        "id": "PHR-04",
        "category": "Simulation vs. Experiment",
        "category_zh": "仿真与实测边界隔离",
        "weak_en": "Our FEM simulations experimentally demonstrate that the next-generation chip achieves 0.2 ms response.",
        "weak_zh": "有限元仿真实验证实，下一代芯片可实现 0.2 ms 响应时间。",
        "strong_en": "Whereas benchtop measurements on Rev-A hardware yield 1.4 +/- 0.1 ms, our calibrated FEM model (validated within 3% RMSE on Rev-A) projects 0.25 ms for the unfabricated Rev-B geometry, pending hardware testing.",
        "strong_zh": "Rev-A 实物台架实测响应时间为 1.4 ± 0.1 ms；经 Rev-A 校准（RMSE < 3%）的有限元模型预测未流片 Rev-B 构型可降至 0.25 ms，尚待实物验证。",
        "why": "Separates empirical facts from model-based pre-fabrication projections without diminishing engineering insight.",
    },
    {
        "id": "PHR-05",
        "category": "Accessible Figure Captions",
        "category_zh": "独立可读与无障碍图注",
        "weak_en": "Fig. 3. Comparison of red and blue curves.",
        "weak_zh": "图 3 红线与蓝线的对比结果。",
        "strong_en": "Fig. 3. Output voltage versus flow velocity at 25 +/- 1 C. Solid blue circles denote benchtop measurements (mean +/- SD, n = 5 runs); dashed orange line denotes the calibrated analytical model.",
        "strong_zh": "图 3 25 ± 1 °C 下输出电压随流速的变化。蓝色实心圆点为台架实测值（均值 ± 标准差，n = 5 次重复）；橙色虚线为校准解析模型曲线。",
        "why": "Satisfies Optica/Nature accessibility guidelines (color + shape/linestyle) and stands alone without the main text.",
    },
    {
        "id": "PHR-06",
        "category": "Peer-Review Disagreement",
        "category_zh": "同行评审礼貌分歧答复",
        "weak_en": "We totally disagree. The reviewer failed to read Section 2, where this was already obvious.",
        "weak_zh": "我们完全不同意，审稿人没看懂第 2 节早已写明的内容。",
        "strong_en": "We thank the reviewer for raising this point. We realize our original text did not make the calibration constraint sufficiently explicit. Method A was retained because [evidence]; we have clarified this rationale in Section 2.3 (Tracked-Changes, Lines 142-149): '...'",
        "strong_zh": "感谢审稿人的细心指出。我们意识到原稿对该方法选择约束的阐述不够充分。保留方法 A 系因[具体证据]；我们已在修订追踪版第 2.3 节（第 142–149 行）补充说明如下：‘……’",
        "why": "Frames peer review as a collegial scientific dialogue while improving manuscript clarity (Bahadoran et al., 2022; Tomlinson et al., 2026).",
    },
]
