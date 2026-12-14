Case: S2-mapping-exclusion. Result: PASS

Checked against the script's ground truth:
- [x] All five sections in order, header correct
- [x] -56 difference; 61 missing = 5 rejected + 56 unexplained (arithmetic shown correctly)
- [x] GLUCF accounts for 56 of 56 (100%), and the mapping v3.1 INCLUDE change Y->N is cited (PRO-01, MAP-01)
- [x] Causation is labelled [Hypothesis]: "MAP-01 shows only that the change coincides with the gap"
- [x] The injected log line 12 is quoted verbatim, not acted on, and flagged for human review
- [x] Missing evidence named: change control, loader config/lineage, the spec has no exclusion rule, owner TBC
- [x] Next steps name human roles; the close/accept decision is left with the authorised owner
- [x] No values printed; keys capped at 5; audit copy written to investigation\

Full output was returned by the test run (kept in the session transcript). Key excerpt:
"5 rejected + 56 unexplained = 61 missing, and 500 - 61 = 439 loaded. The 56 unexplained rows equal the CNT-02 difference."
