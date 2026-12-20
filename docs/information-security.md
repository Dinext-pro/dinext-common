# Information Security in Dinext Desk

Open **Information Security** to search the application journal, review administrative activity, configure audit policy and manage journal generations. Use the standard Frappe user, role and permission forms from the same workspace.

## Give people access

Assign one or more of the four standard Frappe roles directly or through a Role Profile. Each role opens the workspace.

| Role | Access |
| --- | --- |
| Information Security Auditor | Read both audit journals and view deletion snapshots. |
| Information Security Policy Manager | Manage audit, consent, personal data sources and role conflicts. View integrity status. |
| Information Security Archive Operator | View journal generation status and request archival. |
| Information Security Audit Exporter | Export events from a journal the user currently has permission to read. |

Standard forms and reports apply their own permissions. Layout editing uses the native `System Manager` and `Workspace Manager` roles. Journal access is governed by the journal's own permissions.

When audit is enabled, Frappe requires the user's active sessions to end before account deletion. The administrative journal records a denied deletion and a later confirmed deletion separately.

## Investigate an event

In either audit journal, choose **Open Context** on the event. The dialog shows the available subject and target IDs, the initiator, effective user and reporter, and the authentication method. It also shows the HTTP method, route template, observed status, result code, connection and client IPs, destination IP, and trace and gateway request IDs when recorded.

Filter on an exact **Subject ID**, **Target ID**, **Trace ID** or **Gateway Request ID** to find related events. You can also search by the displayed event, local request or session ID. Entity IDs survive native renames. A merge keeps the receiving entity's ID, and an entity created under a previously used name receives a new ID.

Use **Audit Export** to download permitted results as JSON. Journal searches and JSON exports apply the current journal permissions. Each JSON event includes its investigation `context`. Search closed generations during the configured retention period.

An audited CSV, XLSX or JSON export can record `context.export`, which identifies the report type, format, number of returned rows and opaque `selection_id`. The site computes this ID from the normalized authorized selection and effective user. Each JSON journal page has its own row count and shares the selection ID with the other pages in that selection.

## Configure the site

1. Open **Information Security Settings**. Add coverage for supported Frappe DocTypes, Pages or Reports. To audit reads of a Page or Report, choose its name in **Target Type** and set the operation to `read`. Use **Target Name** to restrict a DocType rule to one document. Scope can also be restricted by app or role. Choose the document types whose deletion history the site preserves in the separate archive settings.
2. Set the event limit for a generation and retention in days. To rotate generations, configure a verified archive adapter. Set the desired collector and integrity checker, then enable security audit. Verify that the scheduled `maintain_audit` job is running.
3. Set document types and routes that apply to the site. Sign-in, administrative and output events are included by the matching adapters while auditing is enabled. For protected forms, the Desk boot payload selects cached forms that must reload from the server when opened again. Reopen existing Desk tabs after a scope change to load the new coverage.
4. Open **Workspace Layout** on the Information Security dashboard to edit its shared widgets. Change their order, disable a card or select the roles allowed to see it. A role on a widget only controls visibility. Report permissions, audit checks and export restrictions still apply.

### Consent and personal data

1. In **Personal Data Sources**, choose the DocType and how its record belongs to a user. Choose the User record itself, a direct Link to User, or one intermediate Link followed by a Link to User. Select the fields to disclose. Standard Frappe row and field permissions apply unless you explicitly allow the linked subject to receive permitted level-zero fields without document read access.
2. Enable **Managed Personal Data Downloads** in **Information Security Settings**. Requests use the Frappe **Personal Data Download Request** DocType and belong to the signed-in subject. A background job prepares a private JSON file. If policy or permission changes invalidate a file, request a new copy.
3. Create a **Privacy Resource** for the data source. Select native document access, a Website route or a registered whitelisted method. Website paths can include one `{name}` segment for a record key. Use private attachments for protected DocTypes. For custom handlers, the journal marks unverifiable owners and fields as unknown. A trusted server handler can confirm its actual response projection by calling `confirm_returned_rows(doctype, rows)` in `dinext_common.infosec.privacy_access` after applying native permissions.
4. Create a **Privacy Consent Policy**. Create a **Privacy Consent Version** for it with terms, audience roles and protected resources. Submit the version and enable **Privacy Controls** in **Information Security Settings**. Publish a new version to change the terms. Manage this switch independently from managed downloads.
5. Under **Incompatible Roles**, choose two assignable roles per row. To activate a new pair, resolve any conflicts in existing users or profiles and save again.

#### For System Users in Desk

After sign-in, Desk shows pending consents in a dialog over the current page. Select **Don't remind me again** for a policy to mute reminders for its current version. A new version can prompt you again. Access to protected data still requires consent.

Open the user menu and select **My Personal Data → Privacy consents → Manage consents** to review every applicable policy, restore a reminder, give consent, or withdraw it. Use **Consent History → View terms** to see the text that applied to a past decision. History keeps the policy, version, decision and date after a new version is published or the policy audience changes.

Under **Personal Data Downloads**, select **Request Data**, then **Refresh** to check the status. Select **Download JSON** once the request is **Ready**. A subject can request their data with no active consent. The source configuration and current permissions control which fields the file contains.

To rename, move or hide the entry, add a **Route** item for `/app/my-personal-data` to **Navbar Settings → Settings Dropdown**. Edit its label, reorder it or set it to **Hidden**. The app supplies a default entry while either feature is available and respects a saved entry for the same route.

#### For Website Users

Open **Privacy consents** or **Personal Data Downloads** in the account sidebar. Website Users can also use `/privacy-consents` and `/personal-data-downloads` directly. Each link is controlled by its own feature switch.

The standard Frappe Web Form `/request-data` stays available. With managed downloads disabled, it uses the standard email flow. With managed downloads enabled, submitting the form shows a link to the managed download channel for the current user. Users who have yet to sign in receive the sign-in link.

Protected lists use synchronous native exports so the current consent can be verified at delivery.

The application journal records privacy access and deliveries when auditing is enabled. Policy changes and consent decisions appear in the administrative journal. A privacy access event includes the outcome, the relationship to the data owner and confirmed field names where available. The investigation context can contain a separate opaque `data_owner_id` for the person whose record was requested.

### Security metrics

Open **Information Security Metrics** and select a date range in the site's time zone. Add a **Privacy Resource** to narrow the number of disclosures. Counts include published events across retained journal generations. The report shows pending and quarantined events so the auditor can identify an incomplete total.

Users who can currently read the Application Audit Journal and have **Information Security Audit Exporter** can download the summary with **Download Metrics as Excel**. Analytics clients with the same permissions can POST to `dinext_common.infosec.privacy_metrics.export_security_metrics` with a `filters` object containing `from_date`, `to_date` and an optional `resource` key. Dates use `YYYY-MM-DD` and include both dates. The response contains totals and publication status.

### Request provenance

Set `information_security_trusted_proxy_cidrs` to a JSON list containing the CIDR ranges of your trusted reverse proxies. The default `[]` records the direct connection address as the client IP. When the connection peer is trusted, Dinext can take the client IP from `X-Forwarded-For`, a gateway request ID from `X-Request-ID`, and a trace ID from a valid W3C `traceparent` header. Dinext inspects forwarded addresses from the nearest hop and takes the first address outside the trusted ranges. If the chain is absent or invalid, the peer address serves as the client IP. Configure the proxy at the trust boundary to replace incoming versions of these headers with values it can verify. Every audited HTTP request can also use its Dinext request ID for local correlation.

Use `information_security_destination_ip` for a fixed IPv4 or IPv6 destination address. Otherwise Dinext uses the server address exposed by WSGI when available.

A site behind one trusted proxy can use settings like these in `site_config.json`.

```json
{
  "information_security_trusted_proxy_cidrs": ["192.0.2.10/32"],
  "information_security_destination_ip": "192.0.2.20"
}
```

### Built-in destinations

Set these deployment options in the site's server configuration before selecting the corresponding identifier in **Information Security Settings**.

| Identifier | Server configuration and behavior |
| --- | --- |
| `private_directory` | `information_security_archive_directory` points to a pre-existing absolute archive directory outside the site directory. Provision it with independent retention controls and limit write access to the audit service. Each generation is atomically published as JSON and reread to confirm its manifest. |
| `https_collector` | `information_security_collector_url` points to the HTTPS event endpoint. `information_security_collector_token` is an optional bearer credential. The collector acknowledges durable receipt with HTTP 200 and the matching `event_id`. |
| `configured_files` | `information_security_integrity_files` maps approved component identifiers to absolute `path` and expected `sha256`. Select those identifiers and set the check interval. The result records which components failed validation without exposing the path or file contents. |

Events in the journal export, archive, reserve and collector share `schema_version: 2`, the investigation `context` and the original `event_id`. The journal exports the fields available to an authorized journal query. The reserve and the collector carry the full event envelope. Archived records include their generation and sequence in addition to the event envelope. Acknowledgments and retries use the original `event_id`.

Audit maintenance queues delivery on Frappe's `long` queue by default. To dedicate worker capacity to delivery, set `information_security_collector_queue` to a queue registered in the bench's `workers` configuration and give it a separate worker. Keep the application's workers subscribed to their own queues.

Each job can send up to 250 events. It stops starting HTTPS requests after five seconds and has a 20-second worker timeout. Later jobs retry outstanding events with the same `event_id`. The receiver should acknowledge the same ID after it has already stored the event.

Dinext retains invalid queue entries for investigation and continues processing valid entries. The journal warns when a result page skips an invalid record. JSON export returns an error if the requested page contains an invalid record. Rotation keeps a generation with invalid records sealed and reports **Invalid Records in Sealed Generation**. Investigate the reported failure before retrying the archive.

| Information | Fields in `context` |
| --- | --- |
| Subject and target | `subject_type`, `subject_id`, `target_kind`, `target_id`, `data_owner_id` |
| Authenticated identities | `initiator_id`, `effective_user_id`, `reporter_id`, `auth_method` |
| Request and outcome | `http_method`, `route`, `http_status`, `result_code` |
| Network path | `peer_ip`, `client_ip`, `destination_ip` |
| Cross-system correlation | `trace_id`, `gateway_request_id` |
| Export metadata | `export.report_type`, `export.format`, `export.row_count`, `export.selection_id` |

The `context` object of a denied API request can contain these fields along with verified identities.

```json
{
  "auth_method": "api_key",
  "http_method": "GET",
  "route": "/api/resource/{doctype}/{name}",
  "http_status": 403,
  "result_code": "http_403",
  "client_ip": "198.51.100.22",
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736"
}
```

Receipts and failures appear in the journal and the rotation status. The archive worker closes a generation only after verifying the count, digest and receipt. Keep its destination and the local reserve on separate storage when required by the site's availability policy. Set `information_security_spool_path` to a private base directory for the reserve. Dinext creates a separate subdirectory for each site. When the option is unset, each site uses its own private `audit-intake` directory. Protect the reserve as you would the database. If both paths for audit observations become unavailable, new sign-ins and protected reads pause until a durable path is restored. Critical administrative changes require the database audit transaction.

## Integrate a source or extend the workspace

Register an **External Source** in Settings. Use one service user per source and give it only the allowed event types. Send a POST to `dinext_common.infosec.external_events.ingest_external_event` through the native authenticated Frappe RPC route. Pass `payload` with the configured `source_id`, the source's stable `event_id`, a `kind`, an `outcome`, an ISO 8601 `occurred_at` and allowed `details`. The context records the authenticated account as `reporter_id` when its identity is resolved and classifies a source's declared subject as `external_claim`. Retries with the same logical event return the original event identifier and preserve its accepted context.

If a retry returns HTTP 503 because newly resolved identity information could not be stored, resend the same payload after storage recovers. The reserved event retains its original identifier and context.

For physical output, capture the `X-Dinext-Audit-Operation` header on the standard download or print view. For `output.printed` and `output.written`, pass that value as `operation_id`. The application inherits the subject, target and session from verified server delivery. The request provenance describes the confirmation. Supply a printer or device identifier for successful printing, and the permitted device, directory and filename for successful writing. Retry the same payload until receipt is confirmed. Retries preserve the context on the first accepted event.

A client app may add a report through the native Dinext catalog and read permitted audit data through `read_audit_events(stream, filters, cursor)`. Use `subject_id`, `target_id`, `trace_id` and `gateway_request_id` as exact-match filters in this method and in `export_audit_events`. Pass the returned `next_cursor` with the same filters for the next page. When a page omits invalid records, the read response reports their count in `skipped_invalid`. Define a site extension event with a `client.` prefix in **Information Security Settings**, or register an app-specific event schema through `information_security_event_types`. Approve the event kind for each source before sending it. Deployments can also register approved archive, collector and verifier callables through the `information_security_adapters` Frappe hook. The worker compares archive receipts with the emitted manifest and collector receipts with the event ID.

## Verify operation

Use synthetic users and documents for integration tests. Check rejected and accepted access, role revocation and output correlation. Exercise an archive retry before using a new archive adapter. Validate physical print, file writes, directory events and retention capacity with the site's real integrations and workload.
