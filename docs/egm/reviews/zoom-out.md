## Zoom-out review (Haiku Goldfish; Luna unavailable)

High
1. Scope: five phases for a defect the doc locates in the parser. P2/P3 speculative until P0 is measured; P4 is perf, not accuracy. Ship P0a, re-measure, gate P0b; plan P2/P3 only if Text still misses target; drop P4 from this plan.
2. Reuse not acknowledged: graph_store.py:147-149 already builds RegulatoryDisclosure blocks; table_optimization.py:36-48 has extract_numeric_value / extract_duration. Rewrite P0b as "extend table_optimization + block builder to detect key-value tables by content and return candidates with scale/currency/tariff flags".
3. Graph design not justified: evidence 3 blames relevance ordering and mangled tables (input problems). Cheap fix first: reading-order evidence within budget + section heading; adopt typed edges only if a failure class remains (e.g. the 10 Graph-only failures).
4. Targets below noise floor: 85% = +8 filings; 19 filings wrong in >=80% of runs; "within 1 point" = 1-2 filings; no sec/filing baseline. Define noise band from repeated runs of 47b841cb; targets as deltas with a minimum effect size.

Medium
5. Q1: report reader standalone accuracy as its own row; Graph deterministic answers as separate arm, not merged into "Graph".
6. Q3: freeze gold version, re-score existing output, then P0a, then P0b; each phase vs the preceding run. P0b's FX gold review conflicts with the constraint unless done first.
7. P0a bundles five independent changes; one measured change per PR or one benchmark run per change.

Low
8. Unverified figures (table text twice, 5.2k vs 4.6k chars, MCLOUD 13.9k): cite the run.

Answers: Q1 feed all arms or report separately; Q2 lighter graph first; Q3 parser first, freeze gold and re-baseline after each change; Q4 deltas over a measured noise band.

Verdict: reduce to P0a + re-measured P0b (extending existing functions); defer P2-P4 until measurement justifies them; fix Graph evidence ordering before any schema change.
