# Product benchmark: Rulo, Spool.new and AUREN

**Review date:** 2026-12-28  
**Scope:** public product behavior, repository implementation, operator workflow and AUREN integration choices. This is a source-based product comparison, not a claim of independent performance testing.

## Executive assessment

Rulo and Spool solve different problems:

- **Rulo** makes an agent a persistent coworker: named identity, owner, schedule, durable actor lifecycle, persistent workstation, connected tools and chat presence.
- **Spool.new** makes agent work a durable engineering artifact: searchable session index, canonical records, summary, conversation/tool timeline, touched files, diff, sharing controls and provider-native continuation.
- **AUREN** already has the deeper engineering control plane: canonical task planning, graph/crew execution, supervisor-owned task state, Guard, approvals, progress journal, evidence, recovery, learning, local console and workspace adapters.

The gap is not to add another orchestrator. It is to make AUREN's existing capabilities feel like a coherent product: easier discovery, clear worker/workspace identity, useful session history, direct continuation, and a single operator workbench.

**Current decision:** retain AUREN's provider-neutral, local-first architecture; adopt Spool's inspectable session lineage and Rulo's persistent-worker/operator concepts only where they fit existing AUREN owners. Do not copy either product's provider lock-in, public-by-default sharing, or second execution state.

## 1. Product and implementation comparison

| Dimension | Rulo | Spool.new | AUREN today |
|---|---|---|---|
| Core product noun | Persistent coworker / loop | Session / shared engineering artifact | Governed task, agent role, session and evidence chain |
| Agent lifecycle | Long-lived actor, scheduled wakes, sleep/idle/busy/paused and workstation health states | Provider session indexed locally; share and resume create new session lineage | Durable ExecutionController tasks, supervisor, scheduler and graph workers |
| Workstation | Persistent per-loop workstation; Docker runtime seam; tools and repo state survive wakes | Uses the reader's local workspace for resume; shared session does not replace Git/source | Worktree/workspace coordinators and sandbox adapters; actual isolation depends on configured host |
| Agent identity | Named loop, owner, admin/member roles | Author identity and Team ownership of shared sessions | Versioned role/profile and task assignment; provider-neutral specialist personas |
| Team communication | Slack flagship, Telegram adapter, explicit recipient routing | Shared web pages, Team access and Explore/search | CLI, MCP, desktop and Engineering Console; no equivalent first-class Slack coworker fabric |
| Tool integration | Workspace connection catalog attached per loop | Provider session ingestion and local agent skill; share Hub | MCP/provider adapters, local clients, role-scoped tools and Guard |
| Session history | Loop turns and handoff notes in persistent lifecycle | Search, summary, conversation, tool activity, files and diff | Checkpoint, progress journal, task/evidence history and memory; no full provider transcript unless separately retained |
| Resume | Actor recovery after orchestrator restart; session rotation and persistent workstation | Native resume for supported Claude Code/Codex sessions, preserving source lineage | Durable task recovery and cross-chat handoff; provider-native session reconstruction is not universal |
| Security model | Workstation boundary, per-loop connections, owner/admin control | Explicit share flow, redaction scan, visibility and withdraw controls | Guard, caller identity, approvals, budgets, project binding and fail-closed evidence |
| Operator UX | Control room manages a fleet of coworkers and workstations | One-command local share, durable URL, layered session reader and resume | One-command auren up, browser console, task/session projections and CLI |
| Provider posture | Current coworker execution is Claude CLI-centric | Multiple provider session formats; native resume currently limited to Claude/Codex | Provider-neutral adapters and client integrations; configured hosts still require live acceptance |
| GitHub model | Loop uses git/gh inside its workstation; no mirrored PR dashboard by design | Git remains authoritative for code; session records provide context | GitHub integrations plus exact-head CI, review and guarded promotion |

## 2. What the source code demonstrates

### Rulo

The product vision defines a loop as a mission-driven coworker with its own name, computer, schedule, chat identity and accountable human owner. The implementation supports this model rather than treating it as a prompt wrapper:

- Manager boot loads persisted loops, interrupts dangling turns, reaps orphan processes and recreates actors.
- Each actor exposes meaningful states such as asleep, waking, busy, idle, draining, paused, workstation-down and capped.
- The workstation lifecycle is separate from the actor lifecycle. A workstation survives sleeps and pauses but is destroyed when its loop is deleted.
- The sandbox runtime is behind a replaceable seam. The accepted initial Docker runtime provides a persistent container and volume; bare execution is an explicit choice, not an implicit fallback.
- GitHub work is intentionally loop-native: a loop uses git/gh with its attached credentials. Rulo avoids becoming a second GitHub issue/PR dashboard.

**AUREN lesson:** persistent workers need stable identity, explicit ownership, clear lifecycle state, restart reconciliation and a workstation boundary that is real rather than implied by a UI badge.

### Spool.new

The repository shows a deliberate session pipeline:

- Provider-native JSONL records are canonicalized into content-addressed records.
- A sequence root binds the exact ordered record manifest.
- A derived view provides the summary/reader representation without replacing source records.
- Uploads are bounded by record count and byte size.
- A pre-share redaction gate scans records and reports findings before publication.
- The reader progressively exposes summary, conversation/tool activity, files and net diff.
- Resume verifies record hashes and the sequence root, materializes a new provider-native session, records source lineage and leaves the source unchanged.
- Local session search and inspection are available without publishing a session.

**AUREN lesson:** make prior work easy to inspect and continue, but preserve the distinction between summary, source record, code, and verification evidence. A handoff is not an approval or proof that the code still matches.

**Important privacy difference:** Spool's supported Claude Code and Codex CLI shares are Public by default in the current product flow. AUREN should not copy that default. Local-only must remain the default; any future network sharing should require explicit visibility, owner confirmation, redaction review, access control and revocation.

### AUREN

AUREN already has meaningful foundations that should be reused:

- The default local onboarding path is auren up, with project validation, provider readiness and local console startup.
- SessionStore provides digest-checked checkpoints. MuxinSessionAdapter projects them into a bounded, project-scoped session view.
- ProgressJournal is append-only, sequenced, locked across processes and connected to supervisor lifecycle events.
- The Session Control Center already has paginated session inventory, global search/status filters, lifecycle counts and workspace projections.
- Task execution, budgets, retries, cancellation, recovery and terminal status belong to the canonical controller/supervisor.
- Local Mission Workbench provides bounded parallel read-only work and serialized mutation; graph workspace coordination and sandbox adapters provide separate workspace ownership.
- Memory and searchable engineering history have an explicit canonical owner and provenance policy.

AUREN is therefore not missing an agent framework or a dashboard. The biggest usability gap is the bridge from "I know work happened" to "I can find the exact work, inspect its evidence, and continue it safely."

## 3. Usability comparison

### First five minutes

| User task | Rulo | Spool.new | AUREN target |
|---|---|---|---|
| Start | Install CLI, configure model login and create a loop | Install CLI, run spool in a project | Keep auren up as the single local startup path |
| Understand setup | Loop/workstation state and connection setup | Share preview and visibility confirmation | One readiness summary with actionable blockers and preserved existing client settings |
| Find work | Open coworker/control room | Search sessions or open a shared URL | Sessions list/search/show from the same project and console |
| Continue work | Wake the same loop and persistent workstation | Resume/fork into a new provider-native session | Continue the canonical task when eligible; otherwise create a lineage-bound, non-authoritative handoff |
| Know whether it worked | Actor/workstation state and loop narration | Inspect source records, files and diff | Canonical task state, exact revision, test/review receipts and unresolved risks |

### Interaction quality

Spool has the clearest narrow workflow: one command, preview what will leave the machine, inspect the session, then resume. Rulo has the clearest persistent-coworker mental model: one operator manages a fleet, not a collection of anonymous prompts.

AUREN should combine these strengths into one product journey:

1. Start AUREN once and select a repository.
2. Submit a mission or resume an existing one.
3. See named roles, current task, workspace, phase, budget, blockers and next action.
4. Open a session to inspect its safe timeline, changed files, diff and evidence.
5. Continue the same canonical task when recovery rules allow; otherwise create a new linked handoff.
6. Review changes and evidence before any integration or release action.

## 4. Capability gaps and implementation priorities

| Priority | Gap | Benchmark lesson | AUREN action | Acceptance evidence |
|---|---|---|---|---|
| P0 | Searchable, portable session continuity | Spool | Implemented in PR #1480: sessions list/search/show/export/fork; content-addressed local archive; safe event allowlist; explicit intent opt-in | Focused tests, exact-head CI, source immutability and privacy checks |
| P1 | Session detail experience | Spool | Extend existing Session Control Center cards with detail view, timeline, changed files, diff and evidence deep links | Browser tests for search-to-detail, paging, stale/blocked states and keyboard/mobile access |
| P1 | Unified parallel-agent workbench | Rulo control room + AUREN #1217 | Complete the existing workbench issue; no second task database or orchestrator | Three-agent wave in isolated worktrees, conflict tests, fresh-context QA and durable recovery |
| P1 | Stable worker identity and ownership | Rulo | Bind role/profile, owner, task scope, provider profile and workspace identity to durable task assignment | Restart, stale policy, delegated-scope and cross-workspace denial tests |
| P1 | Persistent workstation semantics | Rulo | Reuse workspace coordinator and sandbox runtime seam; make lifecycle and isolation level explicit in UI | Host-enforced isolation tests, process cleanup, network/filesystem policy and reconnect evidence |
| P2 | Human-to-agent communication surfaces | Rulo | Consider provider-neutral chat-surface adapters after operator workbench is complete | Explicit recipient routing, ownership, storm controls and revocable credentials |
| P2 | Team session sharing | Spool | Separate future opt-in encrypted sharing design; no public-by-default publication | Threat model, visibility confirmation, secret scan, access tests, withdraw/revoke and audit trail |
| P2 | Session-to-learning path | Both | Promote reviewed outcomes into canonical memory/evaluation datasets, not raw transcript dumps | Provenance, verification status, deduplication, retraction and holdout isolation tests |

## 5. Non-negotiable architecture decisions

1. **One execution authority:** ExecutionController/supervisor remains the owner of task admission, dispatch, cancellation, budgets, recovery and terminal status.
2. **One memory fabric:** use MemoryOrchestrator and the existing evidence graph. Do not add a Spool-style independent session database as a second truth.
3. **Git remains code truth:** a session archive may contain references and a diff snapshot, but the checked-out repository and exact commit SHA determine current code.
4. **Provider neutrality:** session metadata and handoff formats must not require Claude, Codex or a proprietary agent runtime. Provider-native resume is an optional adapter capability.
5. **Local privacy by default:** no transcript or project artifact leaves the machine without an explicit, reviewed action.
6. **No UI authority:** buttons issue typed requests to the canonical controller; the dashboard never invents task state or approves its own worker.
7. **Isolation claims require host evidence:** a worktree is not a sandbox, a subprocess limit is not a VM, and a UI status is not proof of containment.
8. **Evidence before promotion:** independent verification, exact-head CI, Guard and approvals remain required.

## 6. Known limits after PR #1480

PR #1480 adds local archive and continuation handoff, not full provider-session replication. AUREN intentionally does not export raw prompts, provider completions, terminal output or arbitrary tool payloads that are not already held in a trusted canonical source. The fork command writes a handoff file and does not start a worker or mutate the source task.

The next implementation slice is the Session Control Center detail experience and integration of the existing #1217 workbench lifecycle. Hosted sharing, Slack/Telegram coworker surfaces, provider-native session materialization and production host isolation remain separate projects with their own acceptance gates.

## References

- Rulo product vision: https://github.com/enes-alatas/rulo/blob/main/docs/VISION.md
- Rulo actor lifecycle: https://github.com/enes-alatas/rulo/blob/main/internal/loop/actor.go
- Rulo manager restart recovery: https://github.com/enes-alatas/rulo/blob/main/internal/loop/manager.go
- Rulo Docker sandbox decision: https://github.com/enes-alatas/rulo/blob/main/docs/adr/0010-sandbox-runtime-docker-first.md
- Rulo GitHub-native work decision: https://github.com/enes-alatas/rulo/blob/main/docs/adr/0019-github-is-loop-native-work.md
- Spool source and product model: https://github.com/paperboytm/spool
- Spool share pipeline: https://github.com/paperboytm/spool/blob/main/apps/cli/src/hub/share-pipeline.ts
- Spool resume: https://github.com/paperboytm/spool/blob/main/apps/cli/src/commands/resume.ts
- Spool read and resume guide: https://spool.new/docs/guides/reading-resuming/
- AUREN local onboarding: LOCAL_FIRST_RUNTIME_AND_ONBOARDING.md
- AUREN local workbench: LOCAL_MISSION_WORKBENCH.md
- AUREN memory/history contract: UNIFIED_AGENT_MEMORY_HISTORY_SECURITY.md
- AUREN unified graph/crew runtime: UNIFIED_GRAPH_CREW_RUNTIME.md
- AUREN parallel workbench issue: https://github.com/sourabhJainR/AUREN/issues/1217
