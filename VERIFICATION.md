# Validation

This file describes the checks used for Powerall and their limits. Tests use temporary databases, synthetic accounts and fake provider responses. Real household data and live Bright credentials are not required for automated checks.

## Coverage

| Area | What is checked |
| --- | --- |
| Consumption and costs | Decimal calculations, VAT, standing charges, manual overrides, missing readings and unknown prices |
| Dates and tariffs | UK clock changes, repeated BST/GMT hours, overnight windows, weekday/free-hour rates and effective dates |
| Dashboard and exports | Custom ranges, comparisons, CSV gaps/zero values, formula-safe text, chart breakdowns and touch gesture logic |
| Local API | Origin/Host checks, request bounds, mutation tokens, imports and corrections |
| Hosted accounts | Invitations, separate registration/sign-in budgets, bounded password work, password rules, encrypted credentials, session revocation, household isolation and deletion |
| PostgreSQL integration | Forced row-level security, worker concurrency/ownership, retry recovery, migrations, shared throttling and password-work limits across replicas |
| Recovery | Encrypted backup integrity, restoration, deletion-ledger application and invalidation of restored access |
| Upgrade utility | Command order, replica preservation, failed-step handling, locking and consistent release versions |

Commands for running the checks are in [CONTRIBUTING.md](CONTRIBUTING.md). The normal backend suite skips PostgreSQL-specific tests unless the disposable integration stack is used. The Docker integration script creates its own containers and volumes and removes them afterward.

## Limits

- Passing tests do not establish a production capacity limit or replace an independent security review.
- Provider availability, consent and actual meter data vary by account. A successful API response can contain no readings.
- Gesture tests simulate event handling. Physical iPhone and other browser/device combinations need broader coverage.
- Deployment-specific proxy routing, firewall rules, certificates and recovery procedures must be checked by the operator.
- Dependency scans are point-in-time checks, not a guarantee that dependencies or base images are free of vulnerabilities.
- Per-account sign-in throttling intentionally remains to resist distributed password guessing. Repeated failed logins can temporarily block new sign-ins for that username; existing sessions remain usable. Public-proxy abuse controls and MFA require separate consideration.

## Release candidate 0.2.2

- The backend suite passed 86 tests locally. All 14 PostgreSQL integration tests passed in Docker. Three additional backup tests covered authenticated multi-chunk archives, damage and incorrect formats.
- Standalone HTTPS and NPM-style integration tests passed, including tenant isolation, request controls and encrypted backup restoration with deletion protection.
- All 13 dashboard tests, TypeScript, lint and the standalone production build passed.
- A disposable PostgreSQL 17.11 cluster was updated to 17.12. Its original volume, cluster identifier, test account, erasure record and deployment secrets were preserved. Tests also cover incompatible versions, an unexpected volume, failed backups and a changed cluster.
- npm and pip-audit reported no known vulnerabilities in the checked dependencies.
- Trivy found no high or critical vulnerabilities with published fixes in the local API and frontend images. It reported 21 high findings in the Caddy image and 30 high or critical findings in the PostgreSQL image’s gosu helper. These are package matches. Reachability depends on the code paths used and deployed image.
- Container checks fail on scanner errors and fixable high or critical findings in application images. Gateway and database findings produce review warnings. GitHub-hosted checks and other CPU architectures still require verification.
