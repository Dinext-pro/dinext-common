# Information Security in Dinext Desk

Open **Information Security** to search the application journal, review administrative activity, configure audit policy and manage journal generations. Use the standard Frappe user, role and permission forms from the same workspace.

## Give people access

Assign one or more of the four standard Frappe roles directly or through a Role Profile. Each role opens the workspace.

| Role | Access |
| --- | --- |
| Information Security Auditor | Read both audit journals and view deletion snapshots. |
| Information Security Policy Manager | Edit audit settings and view integrity status. |
| Information Security Archive Operator | View journal generation status and request archival. |
| Information Security Audit Exporter | Export events from a journal the user currently has permission to read. |

Standard forms and reports apply their own permissions. Layout editing uses the native `System Manager` and `Workspace Manager` roles. Journal access is governed by the journal's own permissions.

On upgrade, existing user and Role Profile assignments to earlier roles retain their original grants. Dinext removes unreferenced earlier role definitions. Assign the Auditor role explicitly to grant combined access to both journals and deletion snapshots.

Filters in the two journal views can correlate records using the displayed event, request or session identifier. Use the export tool to download JSON with the same protected filters. Closed generations are searchable until their retention period expires.

When audit is enabled, Frappe requires the user's active sessions to end before account deletion. The administrative journal records a denied deletion and a later confirmed deletion separately.

## Configure the site

1. Open **Information Security Settings**. Add coverage for supported Frappe DocTypes, Pages or Reports. Scope can be restricted to an app, document, operation or role. Choose the document types whose deletion history the site preserves. These are separate settings.
2. Set the event limit for a generation and retention in days. To rotate generations, configure a verified archive adapter. Set the desired collector and integrity checker, then enable security audit. Verify that the scheduled `maintain_audit` job is running.
3. Set document types and routes that apply to the site. Sign-in, administrative and output events are included by the matching adapters while auditing is enabled. For protected forms, the Desk boot payload selects cached forms that must reload from the server when opened again. Reopen existing Desk tabs after a scope change to load the new coverage.
4. To customize navigation, open the named **Information Security** record in **Dinext Workspace Settings**. Reorder cards, hide a default by disabling it and add the site's own reports or forms. Grants remain in the associated roles. The catalog preserves these changes across upgrades.

### Built-in destinations

Set these deployment options in the site's server configuration before selecting the corresponding identifier in **Information Security Settings**.

| Identifier | Server configuration and behavior |
| --- | --- |
| `private_directory` | `information_security_archive_directory` points to a pre-existing absolute archive directory outside the site directory. Provision it with independent retention controls and limit write access to the audit service. Each generation is atomically published as JSON and reread to confirm its manifest. |
| `https_collector` | `information_security_collector_url` points to the HTTPS event endpoint. `information_security_collector_token` is an optional bearer credential. The collector acknowledges durable receipt with HTTP 200 and the matching `event_id`. |
| `configured_files` | `information_security_integrity_files` maps approved component identifiers to absolute `path` and expected `sha256`. Select those identifiers and set the check interval. The result records which components failed validation without exposing the path or file contents. |

Receipts and failures appear in the journal and the rotation status. The archive worker closes a generation only after verifying the count, digest and receipt. Keep its destination and the local reserve on separate storage when required by the site's availability policy. The site configuration key `information_security_spool_path` can point to the private durable reserve. Protect this directory as you would the database. On loss of both paths for audit observations, new sign-ins and protected reads pause until a durable path is restored. Critical administrative changes require the database audit transaction.

## Integrate a source or extend the workspace

Register an **External Source** in Settings. Use one service user per source and give it only the allowed event types. For physical output, capture the `X-Dinext-Audit-Operation` header on the standard download or print view. Send a POST to `dinext_common.infosec.external_events.ingest_external_event` through the native authenticated Frappe RPC route. Pass `payload` with the configured `source_id`, the source's stable `event_id`, a `kind`, an `outcome`, an ISO 8601 `occurred_at` and allowed `details`. For `output.printed` and `output.written` pass the returned value as `operation_id`. The application inherits the document, user and session from verified server delivery. Supply a printer or device identifier for successful printing, and the permitted device, directory and filename for successful writing. Retry the same payload until receipt is confirmed.

A client app may add a report through the native Dinext catalog and read permitted audit data through `read_audit_events(stream, filters, cursor)`. Use the returned `next_cursor` for the next page. Define a site extension event with a `client.` prefix in **Information Security Settings**, or register an app-specific event schema through `information_security_event_types`. Approve the event kind for each source before sending it. Deployments can also register approved archive, collector and verifier callables through the `information_security_adapters` Frappe hook. The worker compares archive receipts with the emitted manifest and collector receipts with the event ID.

## Verify operation

Use synthetic users and documents for integration tests. Check rejected and accepted access, role revocation and output correlation. Exercise an archive retry before using a new archive adapter. Validate physical print, file writes, directory events and retention capacity with the site's real integrations and workload.
