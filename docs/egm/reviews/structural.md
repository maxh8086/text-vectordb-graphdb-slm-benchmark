## Structural review (Haiku Goldfish; Luna unavailable)

High
1. Central claim untraced: no error tally by cause. Evidence 6 lists 25 entries / 24 filings (SUBEX twice) vs "(30)". Several classes are not input: post-processing rejection (ATLANTAELE, POWERMECH, RVNL), event policy / gold ambiguity (ACMESOLAR, SEPC, ZAGGLE, IRB, DENTA, BCLIND, SUBEX, STLTECH, HLEGLAS). Add error-cause table (filing, class, input/code/model/gold) summing to 30; state "most" as a number.
2. No traceability evidence -> change: add table Evidence # -> phase/branch -> metric; define the 72% derivation (likely from 105-111 Schedule III count).
3. Phase gating invalidates baseline: P0a/P0b change Text input; P4 changes the model. Re-baseline after P0a and P0b; measure vs preceding run; decide quantization before dependent comparisons.
4. Gold change buried in feat branch P0b; split into own PR merged before measurement, then re-baseline.

Medium
5. Missing sections: Non-goals, Risks, per-phase rollback/kill criteria, dependency graph, glossary, alternatives considered; no ADR/schema location for typed graph.
6. Heading hierarchy mixed; single phase table (ID, branch, version, depends on, evidence refs, target, gate).
7. Noise not stated: Text-Graph gap is 3 filings; >=85% = +8 filings = oracle. State repeat count, variance, minimum effect in filings.
8. Q1: feed all three equally via P0b; 2x3 ablation (reader off/on x Text/Vector/Graph).

Low
9. P3 edge chain as one inline line; use a schema block.
10. Mark evidence as observed vs derived; cite script computing oracle/majority vote.

Answers: Q1 feed all equally + ablation; Q2 lighter graph first, gate typed Order layer on residual error after P0b; Q3 parser first, gold in separate PR with re-baseline; Q4 partly, needs variance and minimum effect.

Verdict: revise before approval.
