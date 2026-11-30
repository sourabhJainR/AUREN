# AUREN control-center browser QA

This is a bounded, read-only browser acceptance suite for the AUREN control-center
page. It runs against a local static preview and synthetic API responses. It does
not start agents, submit tasks, make approval decisions, access personal browser
profiles, or use external credentials, market data, or trading decisions.

The suite covers:
- Synthetic snapshot rendering and escaping of hostile text.
- Read-only live panel rendering.
- Filtering and keyboard activation of navigation/details.
- The browser-local planning card boundary (no agent starts).
- Mobile layout and accessible-name smoke checks.
- API outage handling without treating missing data as zero or success.

The real live-panel script is served from the repository checkout. All API
requests are intercepted and backed by deterministic fixtures; non-GET requests
are denied and recorded as a test failure boundary.

## Reproducible command

From the repository root:

```bash
cd experiments/browser_qa
npm install --no-package-lock
npx playwright install --with-deps chromium
npm test
```

Direct dependency version is pinned in `package.json`; a package lock is not
checked in yet, so transitive npm versions are not fully locked. CI retains the
JSON report, screenshots, video and traces on failure for seven days.

The CI evidence manifest records the checked-out commit SHA and PR head SHA
separately. The suite is smoke acceptance, not a full accessibility audit,
independent security review, runtime integration test, or deployment approval.
