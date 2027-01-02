# Session archive, search and continuation

AUREN adopts useful session-product patterns from Spool.new without introducing a hosted session service, a second memory store, or provider-specific execution authority. Session records remain local and are projected from the canonical SessionStore and ProgressJournal.

## Commands

Run these from the project repository:

~~~bash
auren sessions list
auren sessions search "provider timeout"
auren sessions show <session-id>
auren sessions export <session-id> --output ./session-archive.json
auren sessions fork <session-id>
~~~

- list and search show verified sessions belonging to the selected project.
- show presents the checkpoint projection and a bounded allowlisted progress timeline.
- export creates a content-addressed JSON archive on the local filesystem. It does not publish or upload anything.
- fork creates a local continuation handoff. It never mutates the source session or starts an agent. The receiving operator must re-read canonical task state and revalidate policy before continuing.
- Original intent is excluded from exports and handoffs by default. The --include-intent flag is an explicit local-only opt-in for a handoff; common credential patterns are redacted.
- Existing source session, provider conversation and Git repository remain authoritative for their respective data. AUREN does not claim to reconstruct provider-native conversation records it did not persist.

## Integrity and privacy

- Session lookup validates the existing checkpoint digest and project binding.
- Progress events come from the canonical append-only journal and are filtered through an allowlist. Arbitrary metadata, prompts, provider output, credentials and local workspace paths are not exported.
- The archive manifest digest is SHA-256 over canonical JSON before the integrity field is added.
- Files are written atomically with owner-only permissions where the operating system supports them. Existing files are not overwritten without --overwrite.
- A handoff is untrusted navigation context. It cannot create tasks, grant approvals, bypass Guard, authorize external effects or establish success.
- No hosted sharing endpoint or public visibility is enabled. AUREN intentionally requires a separate future design for encrypted, access-controlled team sharing and revocation.

## Product benchmark decisions

| Reference capability | Adopt in AUREN | AUREN boundary |
|---|---|---|
| Spool layered session reading | Summary, safe timeline and digest-backed local export | Do not fabricate a transcript or export provider output that AUREN did not persist |
| Spool search and resume lineage | Project-scoped search and local continuation handoff | Fork is a new handoff artifact, not a replay of the source session |
| Spool share confirmation and redaction | Explicit local export, redaction, integrity and overwrite controls | No network publication in this implementation |
| Rulo persistent coworker lifecycle | Reuse AUREN's durable supervisor, task controller, scheduler and workbench | No second loop engine or scheduler |
| Rulo persistent workstation | Reuse existing workspace coordinator and sandbox adapters | Isolation strength remains a host/deployment property and must not be inferred from UI state |
| Rulo operator control room | Reuse the Engineering Console and canonical lifecycle projections | UI remains a projection; commands remain controller/Guard-owned |

## Verification

~~~bash
python -m unittest tests.test_session_control_center tests.test_session_recovery_metadata tests.test_session_archive -v
python -m unittest tests.test_dashboard_sessions tests.test_progress_journal -v
~~~

A local unit test does not establish production host isolation, hosted multi-user sharing, provider-native transcript fidelity, or independent evaluation. Those remain separate acceptance gates.
