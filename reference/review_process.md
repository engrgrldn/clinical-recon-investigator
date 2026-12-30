# Review and sign-off process (pilot)

An investigator report is advice for a person. It is never the record of a decision. Before a report is acted on,
it passes four controls in order. Each control is independent of the one before it.

| Step | Who | What it decides | Can it be overridden? |
|---|---|---|---|
| 0 Investigate | Investigator agent | Writes the report from the rule engine output | n/a |
| 1 Check | `recon-review check` (code, no model) | Does the report match a fresh engine run: statuses, figures, hashes, citations, structure, no result values, nothing obeyed from the evidence, arithmetic | **No.** A FAIL blocks approval |
| 2 Review | Reviewer agent | Is the reasoning sound: Demonstrated, Hypothesis and Missing evidence labelled correctly, no overreach, nothing omitted, next step owned by a human | A person may approve over a CONCERNS or FAIL verdict, with a written reason |
| 3 Verify | Verifier agent | Re-derives every figure from the engine before reading the report, then compares claim by claim | Same as step 2 |
| 4 Sign-off | A named person | Accepts, rejects or asks for more evidence | The decision is the person's |

## Rules

1. Agents never sign, approve, close or correct anything. `recon-review signoff` refuses signer names that look like an agent or a generic account.
2. The sign-off binds to the exact report file (SHA-256) and to the evidence files (a fingerprint of their SHA-256 values). If the report or an evidence file changes afterwards, `recon-review verify-signoff` reports it and the sign-off no longer stands.
3. Approval needs: no FAIL from step 1, and a recorded reviewer and verifier verdict **for that exact report**. A verdict recorded for an earlier version of the report does not count.
4. Approving over a verdict that is not PASS needs an override reason of at least 20 characters. It is stored in the record.
5. Rejecting or asking for more evidence needs a comment. A rejected report goes back to the investigator. It is not edited by hand and re-signed.
6. Overall status `BLOCKED`: nobody opens a data file. The sign-off acknowledges the escalation to the unblinded data owner. It does not clear the block.
7. Overall status `COMPARISON_NOT_ESTABLISHED`: the sign-off acknowledges that no variance was attributed and the right artefact must be obtained.
8. Records are new files under `<case>/investigation/`. Nothing is overwritten. The latest sign-off for a report is the one that counts.

## What the agents can reach

The reviewer and verifier agents have no shell. They use the read-only MCP tools of `recon-mcp` (`run_check`, `check_report`, `list_cases`, `get_rules`). Recording a verdict and signing stay on the `recon-review` command line below and are done by a person. The investigator agent still has a narrow shell for its audit copy.

## Commands

```bash
# 0. the investigator agent writes a report. Save it as a file, for example report.md
recon-review check          --case-dir cases/S2-mapping-exclusion --report report.md
# 2 and 3. run each agent on the report, save its JSON output, then record it
recon-review record-verdict --case-dir cases/S2-mapping-exclusion --report report.md --role reviewer --verdict-file reviewer.json
recon-review record-verdict --case-dir cases/S2-mapping-exclusion --report report.md --role verifier --verdict-file verifier.json
recon-review status         --case-dir cases/S2-mapping-exclusion --report report.md
# 4. a person signs
recon-review signoff        --case-dir cases/S2-mapping-exclusion --report report.md \
    --signer "Full Name" --role "Study data manager" --decision APPROVE --comment "Read the report and the evidence." --confirm-read
recon-review verify-signoff --case-dir cases/S2-mapping-exclusion --report report.md
```

## What this does not give you

- **No identity.** The signer name is typed in. Anyone with shell access can type any name. This is not a 21 CFR Part 11 or EU Annex 11 electronic signature. A real deployment needs authenticated sign-in, access control and a tamper-proof audit store.
- **No proof the person read it.** `--confirm-read` is a declaration.
- **The agents have not been run** by the author of this repository. Their definitions are tested only through the checker and the seeded-defect set in `evaluation/`.
- **The checker does not judge reasoning.** It cannot tell that an unproven cause has been labelled Demonstrated if the citation looks valid. That is the reviewer's job, and why the reviewer exists.
- **Not GxP-validated.** The rules are illustrative.
