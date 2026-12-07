# Session learnings: local MCP setup and HACPM-168601

This note captures observed issues and durable engineering guidance from the AUREN setup and HACPM-168601 sessions. It distinguishes observations from verified fixes.

## Local MCP setup

- Document local host startup followed by Claude Code user-scope registration.
- In the observed setup, the dashboard was on port 8765 and MCP on 8766. Port assignments are configurable; verify the actual printed endpoints.
- The local bearer token is in `~/.auren/mcp/local-operator.token`, or the corresponding path under configured `AUREN_HOME`.
- Registration reporting Connected is not sufficient: readiness requires an authenticated read-only protocol/tool call and a host-side readiness probe. The MCP auth-probe RuntimeError remains an unresolved verification item until a reproduced fix and test evidence exist.

## Windows ACL handling

Observed defects in `portable/windows_acl.py`:
- `RemoveAccessRuleAll` invocation must guard null values.
- `Remove-TypeData` interfered with identity-reference access and should not be used as a workaround.
- Verification should preserve and report the underlying SetAccessControl failure, including access denied/non-elevated context, rather than replacing it with a secondary verification error.
- Local credential setup must not require administrator elevation when the user owns the target path. Do not classify ordinary user-owned ACL updates as elevation-only.
- Fixes must be upstreamed; clone-local patches are lost during pull/update. Prefer an upstream change and regression test, or a narrowly scoped re-apply script with explicit drift detection.

## HACPM-168601 design lessons

- Sliding TTL alone is not a hard expiry. Store a load/creation timestamp and enforce a fixed maximum age alongside sliding refresh.
- Metadata caches do not prove caller access, scenario type or create-status. Filter candidate suggestions through authorization and eligibility checks before exposing names.
- Cache invalidation should be expressed at the cache owner boundary through declared dependencies; avoid cross-module hooks.
- Tenant Admin reflects public static ItemType values, so new ItemType values are discoverable through that reflection path.
- Template deletion must invalidate Template_Metadata; add coverage for this lifecycle.
- Restore and enforce `[RequiresAiAccess]`; a commented-out authorization attribute is not enforcement.

## Repository and verification discipline

- Preserve repository CRLF conventions. Avoid broad sed edits that normalize line endings. For files without local modifications, restore with git checkout; inspect the diff before doing so.
- Narrow searches to relevant directories or run them asynchronously; avoid repository-wide searches that can time out.
- Test-project restore may fail with NU1008 under central package management. Full API builds may fail on EUB xcopy with undefined solution-directory context. A targeted project build using `-p:BuildProjectReferences=false` may be a useful diagnostic, but report each limitation precisely.
- Trace relevant source and call paths before reporting findings.
- State clearly which checks were run, which passed, and which were unavailable or not run. Do not report implementation as complete before verifying it.
- Keep changes scoped; prefer DI/interfaces, avoid new static dependencies and caller-module hooks, and do not touch unrelated legacy code.
- Do not build, commit or stage local setup files unless the task explicitly requests it.

