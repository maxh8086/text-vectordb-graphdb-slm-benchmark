## Comprehension review (Haiku Goldfish; Luna unavailable)

High
1. Targets lack baselines/units: "~half seconds/filing", ">=30% fewer prompt tokens" give no current figures. Add a 47b841cb baseline table (sec/filing, prompt tokens per method).
2. Undefined terms: gold, row fully correct, oracle, majority vote, review flag, draft, ensemble pass, Schedule III/Para B/SEBI Reg 30, Q4_K_M, bge-m3/e5, BM25, cross-encoder, Kuzu, Chroma. Add glossary; state row = one filing.
3. Core hypothesis ("most errors are structural") not quantified. Give count per error class and how "structural" was decided.
4. Mixed phase numbering (Phase 0/P0a/P0b/P1-P4 + branches). One table mapping phase, method, branch, PR.
5. Unstated whether baseline 47b841cb is re-run after P0a/P0b change shared input.

Medium
6. Open Q1 unclear about which comparison; P1 already applies the Schedule III block to Text. State whether P0b feeds all three methods equally.
7. "~72% deterministic" has no derivation; cite the count.
8. P3 specifies full typed graph while Q2 asks about lighter option; current Kuzu schema not described. Describe it; mark P3 pending Q2.
9. Ticker lists: say whether examples or full set.
10. Glob path for benchmark JSON; give the exact path.

Low
11. "0.67 points" -> "0.67 percentage points (1/149)".
12. State why gold policy must precede measurement.
13. Name the version file for bumps.

Open questions: Q1 shared reader feeds all methods, so comparison measures retrieval/presentation; re-measure baseline. Q2 needs current schema + sketch of both. Q3 state dependency. Q4 add baselines, units, procedure.

Verdict: clear in outline; metrics, baselines and terms must be defined first.
