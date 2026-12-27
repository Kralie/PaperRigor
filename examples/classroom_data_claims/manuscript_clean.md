---
title: "Synthetic Classroom Sensor Benchmark for Quantitative Claim Verification"
---

## Abstract

We evaluated a benchtop resistive humidity sensor across valid trials (n = 8) <!-- pr:claim=DC-01 --> using a standardized temperature-controlled chamber protocol at 25.0 °C <!-- pr:claim=DC-07 -->. Across the valid cohort, the mean response time was 12.4 ± 0.27 ms <!-- pr:claim=DC-03 --> with an 87.5% pass rate <!-- pr:claim=DC-04 --> and a 5.0 pp sensitivity gain <!-- pr:claim=DC-06 --> relative to the uncoated baseline. These benchtop findings provide a clean synthetic benchmark for deterministic prose-to-table verification.

## 1. Introduction

Previous benchtop calibration reports examined small pilot cohorts (n = 7) under narrow ambient conditions, leaving room for automated consistency checks between prose and source data tables. However, existing text-only linters cannot verify whether reported counts, units, or summary statistics still match the underlying tabular outputs after manuscript edits.

## 2. Methods

Nine fabricated sensor coupons were prepared; one coupon (S09) failed baseline continuity inspection and was excluded before statistical aggregation, leaving eight valid coupons (n = 8) <!-- pr:claim=DC-01 --> split evenly between Cohort A (n = 4) and Cohort B (n = 4). Independent repeatability trials covered 8 unique subjects across three runs each (n = 8) <!-- pr:claim=DC-02 -->. Substrate thickness averaged 1.50 mm <!-- pr:claim=DC-05 --> across the valid cohort.

## 3. Results and Limitations

Valid coupons achieved a mean response time of 12.4 ± 0.27 ms <!-- pr:claim=DC-03 -->, a pass rate of 87.5% <!-- pr:claim=DC-04 -->, and an absolute gain of 5.0 pp <!-- pr:claim=DC-06 -->. Because all records in this example are synthetic classroom fixtures collected at a single ambient calibration setpoint (25.0 °C) <!-- pr:claim=DC-07 -->, the reported numbers do not represent physical device performance and are restricted to demonstrating deterministic verification boundaries.

## Data Availability

All synthetic classroom tables (`data/classroom_trials.csv`, `data/repeated_runs.csv`, and `data/summary_metrics.json`) and the opt-in verification manifest (`data_claims.csv`) are bundled directly inside this example directory for reproducible local checking.
