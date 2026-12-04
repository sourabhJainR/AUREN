# Guarded execution-boundary follow-up inventory

**Status:** partial implementation; not an isolation attestation.  
**Updated:** 2026-10-25

## Enforcement inventory

| Boundary | Existing route/control | What this change adds | Remaining proof required |
|---|---|---|---|
| Registered task handler | ExecutionController final Guard recheck and durable dispatch receipt (PR #978) | No change to controller boundary in this PR | Prove all production handler registrations are classified and nested actions cannot escape the boundary |
| Direct action gateway | ActionGovernanceGateway.execute; reviewed callsite registry in portable/execution_boundary.py; AST regression in tests/test_execution_boundary.py | Durable policy/version/identity/scope/approval/provider-operation/outcome evidence primitive; legacy unbound adapters now reject policy-classified external effects even when a ledger exists | Wire equivalent enforcement to every real provider/MCP/filesystem/network adapter and prove denial before the actual side effect |
| Provider operation | portable/provider_operation_lifecycle.py, portable/side_effect_ledger.py, gateway preflight | GuardActionEvidenceLedger records pending/unknown outcomes and refuses recovery from a broken chain | Wire the ledger to every real provider adapter and verify remote outcome before terminal success |
| MCP/tool dispatch | `portable/vibe_coding_host.py:MCPStdioToolAdapter`; `ProviderOperationLifecycle` wraps side-effect stages | Consequential MCP capabilities require host-derived context and an authorization bound to the exact configured tool name, executable argv digest, environment-allowlist digest, timeout, resolved arguments digest, request digest, task guard and matching provider-operation claim before `Popen`. Oversized stdout frames enforce both a character cap and a UTF-8 byte cap (defaulting to the same numeric budget), read in fixed chunks, and stop immediately when either limit is crossed instead of draining an untrusted stream. Oversize diagnostics contain bounded counts and a prefix digest, not sampled payload text. Read-only recovery uses explicit bounded reduction or chunk/merge contracts; separate aggregate character and UTF-8 byte budgets cap combined chunk results and merged output, and any overflow rejects the entire result rather than returning partial data. `tests/test_vibe_coding_host.py` covers bounded no-newline reads and aggregate-budget rejection. | The resolver must use host-owned identity/repository context and map the bound tool call to an explicit capability/action; remote outcome lookup/reconciliation and OS isolation remain separate gates |
| Subprocess | Existing supervised subprocess and sandbox adapters | Policy primitives can scope the authorized action before an adapter runs | Enumerate every subprocess launch API and prove argv, environment, cwd, credentials, timeout, cancellation, and child process behavior are mediated |
| Filesystem | Existing repository-relative path validation in authority-bound APIs | Resource matching and delegated capability scope can be captured in evidence | Cover direct open/read/write/delete, symlink traversal, path races, temporary files, and file descriptors; application checks alone are not containment |
| Network | Existing provider clients and adapters | Exact/glob network scope, validated IPv4/IPv6 CIDR policy matching against an explicit `network_ip` context, and durable rate-limit primitive | Still wire trusted destination resolution into every adapter; add DNS rebinding controls, socket-level enforcement, and per-adapter denial-before-connect tests. Missing/invalid `network_ip` with a CIDR rule fails closed. |

Onboarding's `resolve_local_mcp_url` performs one bounded 500 ms TCP reachability probe only after validating the registered URL as IPv4 loopback. It sends no application payload and does not establish MCP protocol health or OS-level network confinement. This callsite is explicitly listed in `DirectNetworkCallInventoryTests`; it remains a readiness hint, not an authorization decision.
| Policy lifecycle | portable/organization_guard.py | portable/guard_policy_management.py: inheritance, deny-overrides precedence, IANA timezone schedules, SQLite rate limits, compare-and-swap activation, integrity-checked rollback | Wire activation and rollback into every runtime entrypoint; audit/dry-run UI and IP/CIDR scopes remain open |
| Recovery/evidence | Durable side-effect and engineering evidence ledgers | Hash-chained Guard action events bind identity, delegated scope, policy version/digest, approval, provider operation, and explicit outcome | External signing/trust anchor, trusted storage, independent remote-outcome verification, revocation/restart fault injection |

## Fail-closed contracts

1. A missing or invalid active policy blocks action dispatch.
2. Policy activation uses compare-and-swap against the expected active version. Rollback requires the expected current version and an intact target digest.
3. A configured rate limit without a durable limiter denies the action. SQLite errors deny the action.
4. A missing action-evidence event, corrupted hash chain, or unresolved pending/unknown provider operation is not success. Reconcile the remote outcome before retrying; never blindly replay.
5. Inherited restrictions accumulate. The supported explicit precedence is deny_overrides; unknown precedence, missing parents, cycles, and excessive inheritance depth are rejected.
6. The hash chain detects inconsistent edits but is not a digital signature and does not prove the event writer's identity.

## Isolation claim boundary

AUREN's Python Guard and policy layer are application controls. They do not prove kernel-level containment. Do not claim that they prevent arbitrary filesystem, process, network, or IPC access. That requires independently tested OS/container controls, least-privilege credentials, and negative tests at the host boundary for each supported platform.

## Acceptance gates still required before claiming adapter-bypass closure

- AST/callsite inventory for provider, MCP, subprocess, filesystem, and network operations; every callsite has a reviewed disposition.
- Regression test for each actual adapter that proves denial occurs before its side effect, including revocation between preflight and dispatch.
- Restart tests for pending provider operations, active-policy corruption, policy revocation, rate-limit persistence, and evidence-chain corruption.
- A supported-platform isolation matrix proving filesystem/process/network/IPC restrictions independently of the Python Guard.
- Exact-head CI and authorized review. Passing unit tests alone does not establish external containment or universal mediation.


## Follow-up implementation note (2026-10-25)

The policy evaluator now validates and canonicalizes IPv4/IPv6 CIDR selectors and evaluates them against an explicit `network_ip` context. A CIDR-bearing policy rejects missing or malformed IP context rather than silently treating it as a non-match. This is policy matching only: it does not resolve hostnames, prevent DNS rebinding, inspect sockets, or prove that every network adapter supplies a trusted address. Those adapter and host-boundary acceptance gates remain open.


## Subprocess launch inventory gate (2026-10-25)

A regression tripwire now inventories direct `subprocess.Popen` callsites under
`portable/` and `.ai-harness/` against an explicit reviewed adapter registry.
Adding a new direct Popen callsite or changing its containing function without a disposition fails the test. The registry
records important limitations (for example, a host process is not a security sandbox and
a container launch is only as strong as its runtime policy).

This is deliberately a **discovery gate**, not proof that every callsite within
an already-listed module is authorized, nor that subprocess aliases, `os.exec*`,
shell wrappers, filesystem access, MCP, provider SDKs, network sockets, or IPC
are fully inventoried. Remaining work is to move from path-level to exact
function/callsite dispositions, add denial-before-side-effect tests to every
adapter, and cover those other execution mechanisms. Do not claim adapter-bypass
closure until those gates and host isolation evidence pass.

Rollback: revert the inventory-test commit if it causes unrelated CI instability;
do not remove the existing execution-boundary controls. Any registry update must
include the callsite review and a regression test in the same change.


## Mandatory binding for unbound external-effect paths (2026-10-25)

The gateway now exposes `unbound_external_effect_preflight()`. It uses the gateway's own classification (`risk == "external_effect"` or an action in the configured `external_effect_actions`), emits a denial event, and returns `execution_authority_binding_required`. The governed sandbox, coding-agency bridge, and team orchestrator call this preflight on legacy paths after durable-ledger preflight. A durable ledger is necessary for safe external effects, but it does not replace immutable run/task/actor/scope/revision/budget binding.

Legacy read/write calls remain compatible when the gateway policy does not classify them as external effects. Authority-bound calls continue through `execute_bound_action`.

Rollback: do not restore unbound external-effect dispatch. If this gate causes an operational regression, disable or deny the affected action route while correcting the caller; keep the preflight and denial-before-handler tests in place.


## Consequential MCP stdio launch boundary (2026-10-25)

The local host classifies configured MCP capabilities before building adapters, and `MCPStdioToolAdapter` itself defaults to authority-bound mode. Direct callers must explicitly opt out only for an operator-verified read-only tool; provider-operation status lookup is marked read-only at its dedicated call site. Repository, environment, design, test execution, browser, deployment, preview, release and rollback tools require authority binding by default; a known consequential capability cannot disable that requirement. Other configured MCP tools may opt into the same gate with `external_effects: true`.

`MCPStdioToolAdapter` refuses to launch its child process when the trusted authority dispatcher is absent. The host derives workflow/task identity, project/workspace roots, repository revision, worktree digest and stable budget ID from the active workflow, then passes that context to the operator resolver. The resolver contract must not derive those fields from agent-controlled request data. The action authorization is also bound to a digest of the configured MCP tool name, executable argv, resolved arguments and exact request. A consequential call must match an active `executing` record in the same canonical SQLite ledger; the ledger payload digest is recomputed from provider, operation ID and exact stage intent. The action request binds the provider operation ID, provider idempotency key, request digest and configured-call digest (including environment allowlist and timeout). Each tool call gets a distinct deterministic gateway action ID and ledger key, so multiple MCP tools in one stage cannot collide while sharing the same canonical SQLite store. The adapter exposes a one-shot launch callback so the authorized process can be started at most once. Denial, resolver errors, mismatched identity, mismatched tool configuration, missing active claim, external-effect classification without a provider operation, or missing durable-ledger support leave the process unlaunched.

Product/research/web-search/accessibility/task-planning/independent-review/observability capabilities are read-only by default. Security tools default to authority-bound mode and may set `external_effects: false` only when the operator has verified that the configured tool is read-only. The resolver must be created from trusted host identity and repository state; agent-supplied state is not a trusted identity source. Read-only calls without a provider operation bind their action ID to the exact request digest. Any non-read action requires a durable provider operation ID and idempotency key. The gate does not prove OS/container isolation or remote provider outcome. Deployment/release still require provider-native idempotency, authoritative lookup and evidence-backed reconciliation.

Rollback: if host resolver integration is unavailable or fails, keep consequential MCP tools blocked and use the last-known-good workflow with those capabilities disabled. Do not remove the pre-launch gate or restore unbound MCP dispatch.


## MCP read-only launch working-directory boundary (2026-10-25)

The MCP stdio adapter now requires an explicit trusted workspace root whenever a
caller opts out of authority binding for a declared read-only tool. Before
launch, it rejects missing workspace identity, a missing trusted root, and any
resolved working directory outside that root. Host-built MCP adapters and
provider-operation status lookups pin this root to the host-owned isolated
workspace. Regression tests assert that missing and escaping paths are denied
before `subprocess.Popen`.

This narrows the read-only MCP bypass surface; it does not prove that a remote
tool is actually read-only, authorize its arguments, or provide OS-level
filesystem/network isolation. Read-only classification remains an operator
configuration trust boundary and needs independent provider/tool capability
verification.

Rollback: revert the workspace-root parameter and associated checks only if
they break a documented supported invocation; keep authority binding enabled by
default and do not restore unpinned unbound dispatch.


## Provider dispatch receipt binding gate

A provider dispatch response marked `completed` is rejected unless it binds the
exact AUREN operation ID, idempotency key, provider name, and canonical intent
digest. A remote `provider_operation_id` remains required and is treated as the
provider's identifier, not as AUREN's operation ID. Missing or conflicting
binding moves the durable operation to `reconcile_required`; a subsequent call
must not dispatch again.

This is request/receipt binding, not cryptographic provider attestation.
Interrupted outcomes still require trusted provider lookup and independently
verified evidence. If an adapter does not emit these fields, migrate the adapter
and tests; do not restore acceptance of unbound completed receipts.


## Independent OpenShell isolation acceptance probe

`scripts/verify_openshell_isolation.py` is a real-runtime acceptance probe, not
a mock. It requires an explicit non-empty policy and an installed OpenShell CLI.
On Linux, it first confirms the host can reach a selected network target; inside
the sandbox it probes writes outside the curated workspace, network egress, and
visibility of a host-only process marker through `/proc`. It also verifies
that a host-only sentinel remains unchanged. It refuses to claim success when
the network precondition is unavailable or a probe fails.

Run against the reviewed deployment policy:

```bash
python scripts/verify_openshell_isolation.py --policy /path/to/reviewed-policy.yaml
```

This probe has not been run against a real OpenShell runtime in this change.
Until an authorized environment records a successful run, OS isolation remains
**unproven**. A successful run proves only the tested Linux filesystem, egress,
and PID-namespace probes for the recorded policy digest; it does not prove all
syscalls, IPC, kernel escape resistance, or Windows/macOS isolation.

Rollback: retain fail-closed sandbox launch. Do not replace runtime evidence with
unit tests or application Guard decisions.


## Network boundary coverage and remaining direct clients

The bounded pinned HTTPS helper is now used by the GitHub Actions check poller,
the upstream agency-sync fetcher, and the new denial-before-DNS/socket tests.
The PR integration guard is a bootstrap dependency of the CI conflict gate; it
validates HTTPS URLs against `api.github.com` and refuses cross-host redirects,
but still uses the standard library transport and is **not DNS-pinned**. This
exception is explicit so a transport failure cannot silently disable the
merge-safety gate. The local observation/MCP host also performs bounded readiness
GETs to its own literal `127.0.0.1` listeners. Those probes carry no credentials,
accept no caller-supplied URL, and reject redirects; they do not establish
remote-host or DNS-pinning assurance.

The portable updater's archive download and the optional local-LLM endpoint
still have direct network callsites. Updater metadata requests now use the pinned
HTTPS helper with an explicit GitHub host allowlist. They are not considered covered
by the new helper until they are migrated and tested at their actual boundary.
The local-LLM client needs a separate contract because it supports local HTTP
providers as well as optional embedded inference. OS egress policy remains the
backstop for all subprocesses and SDKs that bypass Python-level clients.

Next migration gates: (1) bounded guarded download with an explicit redirect
host chain for the updater; (2) local-LLM endpoint policy that defaults to
loopback and requires an explicit host scope for remote endpoints; (3) an AST
inventory that fails on new direct network APIs without a reviewed disposition.


## Evidence export network scope

The configured HTTPS evidence sink now uses the pinned transport with the exact
operator-configured hostname as its host scope. Public endpoints must resolve
only to public addresses. Private or loopback sinks are denied unless the
operator explicitly configures `AUREN_EVIDENCE_SINK_ALLOWED_CIDRS` with the
approved CIDR range(s). Redirects are not followed, and the request body and
response size remain bounded. The bearer token is sent only to the configured
hostname over verified TLS.


## Automated Docker OS isolation acceptance

`scripts/verify_docker_isolation.py` exercises the real
`DockerIsolatedEvaluatorExecutor` with an immutable Python image digest. The
workflow `.github/workflows/docker-isolation-acceptance.yml` pulls that exact
digest, launches a non-root container through the production adapter, inspects
the live container's runtime configuration, and probes host-sentinel visibility,
read-only rootfs, writable restricted tmpfs, network isolation, PID namespace
separation, resource limits, dropped capabilities, and cleanup.

A passing workflow run is runtime evidence for that image digest and the
observed Docker configuration. It does not prove kernel escape resistance,
all syscall behavior, alternate images, Windows/macOS isolation, or other
providers. The OpenShell probe remains separate and must be run against an
approved OpenShell policy before making OpenShell-specific claims.

Rollback: if Docker is unavailable or the digest cannot be verified, the job
must fail or block; do not replace this gate with unit tests or application
Guard decisions.


## MCP stdio process-tree containment (2026-10-28)

On Windows, `MCPStdioToolAdapter` now starts the MCP server suspended and assigns it to a kill-on-close `WindowsKillJob` before resuming it. If Job Object setup fails, the adapter kills the suspended direct child and fails closed rather than launching an uncontained server. Cleanup terminates the job so descendants cannot outlive the stdio parent. POSIX continues to use a dedicated process group and group termination.

The Windows regression starts a descendant that would leave a marker after the MCP request returns; the test asserts the marker is never written. This covers the adapter's process-tree cleanup contract, not arbitrary host filesystem/network containment or every direct subprocess callsite.

Rollback: revert the `MCPStdioToolAdapter` Job Object integration, its Windows descendant regression, and this note together. Do not fall back to direct-child-only termination for MCP tools that may spawn descendants; block the affected adapter until a supported containment path is available.


## MCP stdio response-memory bound (2026-10-28)

MCP stdout protocol buffering now uses a fixed-capacity response queue. If an untrusted server floods notifications faster than the caller can consume them, the adapter fails closed with a queue-overflow error instead of accumulating an unbounded number of strings. Stderr is consumed in fixed-size reads and only a bounded number of redacted diagnostic fragments are retained. Oversized protocol frames remain rejected. This limits application-side queue and diagnostic retention; it is not a full OS memory sandbox, and the child process still requires timeout/process-tree containment. Roll back the queue/reader changes together with the flood regression if compatibility issues are demonstrated; do not restore unbounded buffering.


## Bounded read-only oversized-response adaptation (2026-10-28)

An operator may configure a reducer for an explicitly read-only MCP tool. When its response exceeds the configured frame cap, AUREN may narrow the query, reduce a page/batch size, or select fewer fields and retry, with at most two reductions (three calls total). Every attempt remains subject to the same hard frame limit. The reducer must produce different JSON-safe arguments; malformed, unchanged, still-oversized, or failed responses stop with a blocker. Consequential/authority-bound calls cannot use this adaptation because retrying may duplicate side effects. Prefer deterministic pagination/chunking when supported; sampling is exploratory only and cannot replace complete security, policy, acceptance, holdout, or independent-verification checks.

Rollback: revert the bounded retry loop, its regression test, and this note together. Keep the hard frame cap and fail-closed oversized-response behavior.

## Fatal MCP reader paths remain nonblocking (2026-10-28)

Oversized frames and response-queue floods now share a fail-closed signaling path: buffered notifications are discarded, a bounded failure marker is inserted without blocking, and the caller tears down the process tree. This prevents a full queue from delaying delivery of an oversized-frame error. The existing queue-flood regression covers nonblocking overflow signaling; the configured frame limit remains enforced for oversized protocol frames. These controls bound protocol buffering; they do not claim OS-level memory isolation.


## Oversized MCP frame diagnosis and safe recovery (2026-10-28)

The MCP stdout reader now samples only the bounded prefix already read when a frame
crosses the configured limit. It records observed character and byte lower bounds, a SHA-256 digest of the
bounded observed prefix, and whether the prefix ended at a newline. It never
retains or logs sampled payload text, and the digest does not represent the complete frame.
Sampled payload text is not copied into raised exception messages.

The reader immediately signals a fatal protocol condition and the caller terminates
the process tree; it never drains an untrusted stream that might omit its newline.
Oversized frames remain rejected, and no partial JSON-RPC result is parsed or accepted.
A caller may use the diagnostic size/digest to choose a narrower read-only query or
smaller page on a new safe attempt. There is no automatic replay: consequential actions
with uncertain outcomes require provider-native lookup and reconciliation first.

Rollback: revert the diagnostic metadata, tests, and this note together. Keep bounded
reads, immediate fail-closed signaling, and process-tree cleanup.

## Bounded MCP response recovery (2026-10-28)

The MCP stdio adapter keeps the configured per-frame character ceiling as a hard
limit. It never accepts truncated JSON, raises the ceiling automatically, or
replays a consequential call to recover output. For operator-declared read-only
tools only, an optional adapter-owned `read_only_response_reducer` may make one
recovery attempt after an oversized response: reduce page/batch size, project
only needed fields, request a bounded sample, or narrow the query. The reduced arguments must be JSON-safe and different from the prior arguments;
the normal frame cap and timeout apply unchanged. Recovery allows at most two
reductions (three calls total), all within one overall deadline; a still-oversized
response fails closed.

This is a controlled adaptation hook, not a universal MCP pagination protocol.
Each configured reducer must match that tool's documented argument schema and
must preserve the question's meaning. Sampling must be labeled as a sample;
it cannot be used as complete evidence for security, evaluation, or release
gates. Batch splitting and streaming belong in tool-specific adapters when the
provider exposes cursors/chunks. Chunk recovery is bounded to 2–8 distinct chunks;
both the aggregate character budget and aggregate UTF-8 byte budget apply to all
serialized chunk results and the merged output. Merge partial results only when
ordering, deduplication, completeness, and provenance are defined. If a tool has no safe
reduction mechanism, narrow the request explicitly or leave the action blocked.

Regression coverage proves that a read-only oversized response can be retried
once with smaller arguments and that the recovery hook is rejected for
authority-bound/consequential tools. This is not permission to bypass output
limits, resource controls, authorization, or independent-evaluation gates.

Rollback: remove the optional reducer wiring and its tests; retain bounded
frame reads, immediate termination on oversized frames, queue bounds, and
fail-closed behavior. Do not increase the default response ceiling to mask
oversized payloads.


## Adaptive MCP recovery total deadline (2026-10-29)

Read-only reducer and chunk/merge recovery now share one overall wall-clock deadline capped at three configured per-call timeouts and 300 seconds. Each subprocess initialization and tool response uses the smaller of the normal per-call timeout and the remaining overall budget. Once the shared budget expires, AUREN stops launching further chunks/reductions and rejects the result; no partial merged result is returned. The hard per-frame and aggregate-output limits remain unchanged, and consequential/authority-bound calls remain ineligible for adaptive replay.

Regression coverage injects an expired deadline after the first oversized response and verifies no second recovery call is launched. Rollback: revert the shared-deadline plumbing, regression, and this note together; retain per-frame limits and fail-closed oversized-frame handling.

## MCP stderr chunk-drain correctness (2026-10-28)

The stderr reader drains an oversized diagnostic line in fixed-size chunks and stops at that line's newline. It must not consume the next diagnostic line or wait on it because an escaped newline was compared as literal backslash-plus-n. Stdout frame limits, queue limits, and the one-shot read-only reducer remain unchanged.

Regression coverage verifies that a long line already ending in newline triggers no additional read, and that an unterminated oversized line is drained only with bounded reads until its terminator. Rollback: revert the helper, call-site, tests, and this note together; do not remove the bounded read limits.

## Assigned-agent MCP process boundary (2026-10-29)

A valid task resource selector and trusted working directory do not confine an MCP
server process to the assigned agent's scope. The MCP adapter therefore checks the
active assignment scope before authority resolution and before `Popen`. Assigned
agents cannot launch this adapter until a host-enforced, assignment-aware sandbox
covers filesystem, network, and credential access and has independent boundary
tests. Unassigned workflows retain existing adapter behavior.

This is deliberately a capability blocker, not a prompt-level restriction. Do not
allow a manager, role label, read-only declaration, or model output to waive it.
Route eligible work through an independently verified scoped executor when one is
available; otherwise record the blocked action and next step. This prevents the
resource-selector check from being mistaken for process isolation.

Regression: under an active assignment scope, a matching resource selector still
must fail before process creation. The test patches `subprocess.Popen` and asserts
it is never called.

Rollback: do not revert to launching unconfined MCP children for assigned tasks.
Any replacement must prove host-enforced scope, network and credential boundaries,
cancellation/cleanup, and denial-before-launch under fault injection before use.

## Assigned-agent provider and local-offload subprocess boundaries (2026-10-29)

The same process-isolation rule now covers the local offload broker and the two
standalone provider launchers (`.ai-harness/provider.py` and
`.ai-harness/resilient_provider.py`). They deny an active assignment scope before
provider validation side effects, thread-pool dispatch, or child-process creation.
The local-offload batch path checks in the caller because Python context variables
do not automatically propagate into `ThreadPoolExecutor` workers; direct single-job
calls also check their own boundary.

Blocked jobs return an explicit `rejected` result where the API returns job results,
and provider CLIs return a security-gate exit code. No automatic retry, larger output
limit, or trusted working directory overrides this decision. The runtime-resilience
workflow now includes the regression file and treats these launchers as runtime
sensitive paths.

Rollback: do not remove the checks until the execution host propagates an
authenticated assignment envelope into a verified OS sandbox and independently
tests filesystem, network, credential, cancellation, and process-tree containment.


## ChatGPT Secure MCP tunnel subprocess and readiness boundaries (2026-11-15)

The optional local ChatGPT tunnel adapter has two direct foreground child-process
launches in `portable/chatgpt_tunnel.py::_run`: the AUREN local host and the
operator-installed OpenAI tunnel client. The callsite inventory records the
exact count of two. Both use fixed argument arrays with no shell. The AUREN
child receives a copied environment with `CONTROL_PLANE_API_KEY` removed; the
tunnel client inherits the operator environment because the tunnel control
plane key is required by that client. The readiness gate runs before either
tunnel client launch. Cleanup sends terminate, waits for a bounded interval,
then kills and waits if the child does not exit.

The readiness probe uses `guarded_loopback_http_get`, not a general URL
opener. It accepts only explicit IPv4 loopback HTTP, does not resolve hostnames,
does not follow redirects, and caps response bytes. Invalid or remote targets
fail closed. Regression tests assert that non-loopback readiness targets are
rejected.

This inventory is a reviewed callsite disposition, not proof of OS-level
process isolation or a substitute for independent egress and credential
controls. Keep the inventory tripwire enabled and review any change to argv,
environment inheritance, launch order, or cleanup behavior.

## Network recovery probe disposition

`portable/network_resilience.py::NetworkConnectivityMonitor.probe` is an explicit bounded TCP reachability probe. It uses deployment-configured endpoints, a per-connection timeout, and a minimum interval between probes. Its result is advisory only: it does not establish remote service health, TLS/application correctness, or whether a remote side effect committed. Consequential operations still require provider idempotency, operation lookup, and authenticated receipts. This probe is not a replacement for `guarded_network` when performing application-level HTTP requests.
