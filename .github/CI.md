# GitHub validation

Checks run on pull requests and maintained branches using the public Dinext validation support, or the private owning repository for Docs and Control Center. App unit tests use a disposable bench with local MariaDB and Redis. CI receives no production credentials.

Imported upstream workflows are retained under `imported-workflows-disabled` for review. Deployment, publishing, live production smoke checks, paid agents and external notifications remain disabled. The private migration archive retains source settings and CI records.

For app tests, the Actions log records the source and support revisions. The portable select-control wheel retains its existing package checks; CRM retains its frontend unit tests.

## External fork reference namespace

Company-maintained external fork branches use exactly one `dinext/` prefix, including `dinext/main/<line>`, `dinext/vendor/<line>` and `dinext/feature/<task>`. Trusted admission permits only the exact integration lines in `development-repositories.json`. During migration, exact legacy targets are accepted only while GitHub reports an unprefixed default branch; renaming the default ends that repository's legacy allowance. External contributors may use their own branch names, including `patch-1`; compatibility and Cypress evidence must still succeed for the current revision.

After migration, the trusted registry contains only the exact current `dinext/main/*` lines. Historical Frappe v16 is retained read-only: it contains pure upstream publishing workflows and has no activated Dinext acceptance profile. It requires a separate reviewed compatibility/CI activation before further work; namespace migration does not enable it.

## Common acceptance pilot

The `Prepare Common CI images` workflow publishes separate Bench images for the unit and Workflow profiles from accepted changes on `develop`. Its two receipt artifacts contain the same input key and the respective image digests. Combine the two records into one JSON object and set `DINEXT_COMMON_CI_IMAGES` to it.

Set `DINEXT_COMMON_CI_PILOT_PR` to the Common PR number to exercise the prepared environments. GitHub reports each group's JUnit under its suite, index and attempt. Re-running failed jobs uses the original revision and updates the result of each restarted group.

Set `DINEXT_COMMON_CI_ENABLED` to `true` after recording coverage parity and the five timing measurements in the [OpenSpec change](https://github.com/Dinext-pro/dinext-docs/tree/docs/openspec/changes/accelerate-common-ci). For recovery, clear that variable and the pilot PR variable to select the full fresh Bench path. A missing digest or a different input key also selects that path.

The Dev Compose rollout is measured separately and uses the normal deployment lock and recovery image.
