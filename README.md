[Русский](README.ru.md)

<!-- dinext-presentation:start -->
<p align="center">
  <a href="https://dinext.pro"><img src="docs/assets/readme/dinext-logo.png" alt="Dinext" width="128"></a>
</p>
<h1 align="center">Dinext Common</h1>

<hr>

<p align="center">Shared branding, navigation, settings and reusable interface components for Dinext applications.</p>

<p align="center">
  <img src="docs/assets/readme/overview.png" alt="Shared Dinext navigation and workspace cards." width="960">
</p>
<p align="center"><sub>Shared Dinext navigation and workspace cards.</sub></p>

<p align="center">
  <a href="https://dinext.pro">Website</a> · <a href="https://docs.dinext.ru">Documentation</a>
</p>
<!-- dinext-presentation:end -->

# Dinext Common

`dinext_common` is the shared Frappe application of the Dinext platform. It installs in an existing [Bench](https://github.com/frappe/bench) with Frappe and ERPNext and centralizes branding, site settings, reusable Desk behavior, configurable workspace hubs, the What's New feed, on-demand frontend libraries, data cleanup and the shared parallel Workflow approval engine.

The application is installed on multiple sites together with other Dinext applications.
Domain applications (`dinext_*`) consume its API and assets and provide their own dashboard widgets.

## Contents

- [Overview and responsibilities](#-overview-and-responsibilities)
- [Features](#-features)
- [Installation](#-installation)
- [Usage](#-usage)
  - [Corporate Portal](#corporate-portal)
  - [Organization chart in Dinext Portal](#organization-chart-in-dinext-portal)
  - [My Company](#my-company)
  - [Dinext Dashboard](#dinext-dashboard)
  - [Portal data sources](#portal-data-sources)
  - [Desk attendance](#desk-attendance)
- [Technologies](#-technologies)
- [Configuration](#-configuration)
- [Requirements](#-requirements)
- [Development and maintenance](#-development-and-maintenance)
- [Documentation](#-documentation)
- [Changelog](#-changelog)
- [Repository structure](#-repository-structure)
- [Interaction diagram](#-interaction-diagram)
- [License](#-license)

## 📖 Overview and responsibilities

In practice, the application does the following:

- applies shared site configuration through fixtures: `Website Settings`,
  `Navbar Settings`, `Web Page`, `Data Cleanup Rules`, `Server Script`.
- includes shared Desk assets from `hooks.py`;
- curates the workspace menu: `Dinext` and `Settings` roots, dashboards with cards,
  page lists and personal DocType lists;
- publishes and synchronizes the `Dinext News Feed` for Desk What's New;
- provides the standard site theme and Dinext branding assets;
- supplies reusable JS/CSS libraries that other applications
  load on demand;
- provides a Desk tool for previewing and analyzing fixtures across all
  installed applications.
- provides the task-based parallel Workflow engine, My Approvals and standard Workflow RPC overrides.
- provides the Information Security workspace and configurable site audit.

Functionality is divided among applications in the Dinext ecosystem:

| Application | Responsibility |
| --- | --- |
| `dinext_common` | Branding, Desk UX, workspace menus and dashboards, News Feed, Fixture Analysis, data cleanup, shared JS/CSS, Dinext chart of accounts template.  Shared parallel Workflow approval and My Approvals. |
| Domain applications (`dinext_projects`, etc.) | Their own DocTypes, workspaces and dashboard widgets. Register contributions through `dinext_dashboard_providers`. |
| ERPNext | Required dependency (`required_apps`). Chart of Accounts and Company are overridden only for the `Dinext` template. |

This README is the entry point for installation and maintenance. Common Dinext agent rules
are not copied here: see [AGENTS.md](AGENTS.md).

## ✨ Features

- Shared Dinext branding for Desk and the website through `app_logo_url`, `app_icon` and
  `website_context` in `dinext_common/hooks.py`.
- Site configuration through fixtures: `Website Settings`, `Navbar Settings`,
  `Data Cleanup Rules`, homepage content, enabled `Server Script`,
  `Client Script`, `Custom Field` records in the `Dinext Common` module, `Holiday List` «Праздники и выходные РФ» (Russian Public Holidays and Weekends).
- Desk workspace curation:
  - public root workspaces `Dinext` and `Settings`;
  - hiding public workspaces that do not belong to `dinext_*` modules;
  - ERPNext `Home` remains a hidden record but is not shown in the Desk menu
    (including Workspace Manager) and is not a landing page: `/app/home` → `/app/dinext`;
  - nesting `Users`, `Tools`, `Integrations`, `Build`, `Website` under `Settings`;
  - assigning `Dinext` as `default_workspace` for new users.
- [**Dinext Dashboard**](docs/dashboard.md) provides personal and shared pages, a widget
  catalog, navigation cards, page history, quick actions and personal lists.
- [**Information Security**](#information-security) workspace for audit journals,
  deletion snapshots, account and permission administration, and audit policy.
- Registration of cards, section limits and DocType contributions from domain applications
  through `dinext_dashboard_providers`.
- **Dinext News Feed**: publisher DocType, guest API and daily synchronization
  of the local `Changelog Feed`; the standard weekly Frappe changelog fetch
  is disabled.
- Global Desk improvements through `app_include_js` / `app_include_css`:
  - `workspace_slug_redirects.js` redirects old Russian workspace slugs and
    `/app/home` → Dinext without checking the target during boot (`set_route` in the live Desk);
  - `breadcrumbs_update.js`;
  - `listview_resize.js`;
  - `dinext-desk.js`;
  - `dashboard_filters_fix.js`;
  - `workspace_sidebar_hover.js` + `workspace_sidebar_hover.css`.
- `sticky-datatable.js` for the `Project` DocType only, through `doctype_js`.
- Standard `Dinext Theme` site theme.
- On-demand frontend libraries: **DinextTable** (AG Grid 35 Community),
  Form Conflict Merge, `DinextCharts`, Frappe DataTable, HyperList, Frappe Gantt,
  ECharts.
- **Fixture Analysis** Desk page (`/app/fixture-analysis`).
- Configurable daily data cleanup through `Data Cleanup Rules` and six
  child rule tables.
- **Dinext** chart of accounts template: overrides of `Company` and ERPNext methods
  for CoA selection.
- Shared `workflow_approval.js` and `workflow_approval.css` provide the parallel approval Desk gate when `enable_parallel_workflow_approval` is enabled in boot.
- Parallel Workflow supports `Any` / `All` / `Minimum`, the `Workflow Task` queue, bulk actions, signed email and terminal-round retention. My Approvals opens at `/app/my-approvals`; the engine is off until enabled in `site_config`.

## 🚀 Installation


The application is installed into an existing Bench with Frappe and ERPNext. Use
the actual Git URL and branch of your distribution.

```bash
cd /path/to/your/bench
bench get-app <git-url> --branch <branch>
bench --site your-site.local install-app dinext_common
bench --site your-site.local migrate
```

After installation or an update, rebuild assets to apply Desk resources:

```bash
bench build --app dinext_common
bench --site your-site.local clear-cache
```

After installation (`after_install`) and every migration (`after_migrate`), the application
also:

- calls `configure_workspace_menu()` — creates/updates the `Dinext` and
  `Settings` roots, nests Settings workspaces and migrates `Настройки` to `Settings`.
- runs `setup_dinext_news_feed()` — disables the built-in Frappe changelog
  fetch and synchronizes What's New.

When a new user has no `default_workspace`, the
`User.after_insert` hook assigns the `Dinext` workspace. The `/app/home` and
`/app/workspaces/home` routes open `Dinext` without a boot-time `slug_exists` check
(in the live Desk through `frappe.set_route`, without reloading the page);
existing `default_workspace` values remain unchanged.

If the deployment does not yet have Dinext branding files, they must be present in
`dinext_common/public/images/` before `bench build`:

- `DI_SQ_NBG.png`
- `DINEXT_2.png`
- `DINEXT_FAVICON.ico`

If the web process runs with Gunicorn `--preload`, restart the web worker after
Python changes; otherwise Desk will continue serving the old code.

## 🛠️ Usage

### Branding and shared UI

After installation and migration:

- Desk uses the Dinext application's logo and favicon from `hooks.py`;
- the website uses the Dinext splash image and `Dinext Theme`;
- the homepage route is defined by a `Web Page` fixture with route `homepage`;
- the navbar's Help menu includes a documentation link to `https://docs.dinext.ru`.

### Desk scripts

The application adds shared behavior to all Desk sessions:

- `workspace_slug_redirects.js` redirects legacy Russian workspace slugs
  (for example, `/app/мои-задачи` → `/app/my-tasks`) after checking the target during boot;
  `/app/home` and `/app/workspaces/home` open `Dinext` without `slug_exists`
  through `frappe.set_route` in the live Desk (without `location.replace`, to
  preserve session `frappe.route_history` / Recent Pages);
  `location.replace` is used only if `set_route` is not yet available;
  updates `localStorage.current_page`;
- `breadcrumbs_update.js` preserves workspace context in breadcrumbs and
  supports copying the last item;
- `listview_resize.js` saves list column widths in `localStorage`;
- `dinext-desk.js` configures the About dialog and displays installed application
  versions;
- `dashboard_filters_fix.js` improves dynamic dashboard filtering for
  `_assign` and `_liked_by`;
- `workspace_sidebar_hover.js` provides a workspace menu icon rail throughout Desk: on
  Workspaces, the sidebar button toggles the full view and icon strip; on
  List/Form/other screens, the collapsed rail is forced. Hovering
  temporarily opens the menu **over** the content (without moving the main
  column). The collapsed state on Workspaces is stored in `localStorage`. The menu DOM
  is always in the active page's `.row.layout-main > .layout-side-section`.

For the `Project` DocType, `sticky-datatable.js` provides a virtualized
table with pinned rows, based on `frappe-datatable.min.js` and `hyperlist.js`.

### Corporate Portal

Open **Settings → Corporate Portal** as a System Manager or Workspace Manager. **Cabinets** links to **My Cabinet**, **My Team** and **My Company**. Employee directory, search and attendance cards appear according to the installed features and your permissions.

Choose **Edit Shared Dashboard** from the workspace menu to arrange cards, add permitted links or widgets, set their roles or disable them. Open the corresponding cabinet to edit its own layout. The [Dashboard guide](docs/dashboard.md) covers shared layouts, personal copies and the widget catalog.

### Organization chart in Dinext Portal

Open `/app/dinext-org-chart` in Desk. The chart shows ERPNext companies, branches and departments, with employee portraits, designations and reporting lines from `Employee.reports_to`.

- Use the multi-select filters for company, branch, department, designation and employee. The level selector controls which types of cards appear.
- Choose **Copy Chart Link** from the page menu to share the current filters, levels and orientation. Each viewer sees records according to their permissions.
- Expand branches, pan and zoom with the toolbar and miniature navigator, or download the current view as a PNG.

System Managers can open **Dinext Organization Chart Settings** to use a readable staff directory. The directory must link to `Employee`. Map its display name, designation and photo fields as needed. With the directory field empty, the chart uses the standard Employee permissions.

### Employee and manager cabinets

Open **My Cabinet** or **My Team** from the Desk sidebar. The Dinext Portal Workspaces provide separate widgets for personal payroll, leave, training and Helpdesk requests, and for team leave, approvals, goals and feedback.

Both default desktop layouts start with a full-width profile. **My Cabinet** then shows your main goal and task deadlines. **My Team** places **Team Today** beside absence approvals and 360° feedback. Both pages show utilization next to working hours when available. The utilization chart starts with the selected reporting month. On a phone, the cards stack. Add **My Approvals**, **Team Calendar**, or **Salary Slips** from the widget catalog.

Workspace roles control who can open each cabinet. The team timeline shows approved HRMS leave for permitted reports. For companies using legacy plans, select an optional **Leave Plan DocType** with an Employee link and From Date and To Date fields in the timeline widget. Use the widget editor to set periods, leave types or saved calendar views. To add a service catalog, choose its Workspace in a cabinet action widget or add a **Navigation Card**.

**My Cabinet** shows leave balances and the next matching absence, quarterly earnings, training, calendar events and requests. When Energy Points are enabled, the balance comes from the Frappe profile. Monthly change, weekly activity and recent achievements use readable entries in `Energy Point Log`. Select any **My Calendar** row to open the event. Readers can view its details in a dialog if their Desk role lacks the Event form route. The widget respects Event permissions and recurrence rules. Set the category, period and record limit in the widget.

**My Requests** uses the colors configured in `HD Ticket Status` for ticket rows and counts. Select one or more values in the **Statuses** and **Priorities** settings. A request must match at least one value in each field you fill in. Click a status count to narrow the list to that status. Click it again to restore the list based on your saved filters.

In **My Team**, **Absence Approvals** combines pending leave decisions from Dinext Workflow and HRMS and counts each document once. Feedback has its own queue. **Team Today** shows team size, current absences and the busiest leave date. Each permitted team member appears once with a photo, available work details and approved leave. Return dates use the employee's holiday list when available. The record limit and leave window are configurable. The separate leave timeline starts at four weeks and switches to a year. Training and employee events use the viewer's team scope and existing permissions.

Use the Dashboard editor to change titles, descriptions, visibility, sources, periods and layout. Cards set to **Fit Height to Content** grow with the data they display. Saved positions and sizes take precedence. The following apps contribute widgets through `dinext_dashboard_providers` when installed together with a compatible version of Dinext Common.

| App | Widgets and source records |
| --- | --- |
| Dinext Goals | Personal goal, tree and team risks from `Dinext Goal` |
| Dinext Timesheets | Working time and utilization from `Worker`, `Worker Utilization Table` and `User Timesheet`. Only approved timesheets contribute to actual utilization. |
| Dinext Project Workload Assignment | Weekly capacity and forecast from Projects Workload Report |
| Dinext Projects | Upcoming and overdue `Task` and `Issue` assignments from `ToDo` |

#### Leave planning

In **My Cabinet**, open **New Leave Application**, select a leave type and dates, then save the draft. Choose **Request Leave Plan Approval** or **Request Unplanned Leave** from the Dinext Workflow actions. **Leave History** lists all your requests, including drafts.

| When | Action |
| --- | --- |
| Scheduled leave starts in 14 calendar days or more | The designated approver agrees to the plan. This keeps the balance intact. The employee can confirm the dates at any time to send the same application for final approval. |
| Fewer than 14 days remain | Employees can request final approval directly. If a plan is already awaiting the approver, the next reconciliation offers **Approve and Submit Leave**. An already agreed plan still needs employee confirmation. |
| Unplanned or other absence | The approver makes a final decision in one step. |
| Dates need to change | The approver can **Return Leave for Revision** with a mandatory comment. The employee can also choose **Revise Leave Dates**. Save the new dates and request final approval directly or resubmit the plan if time permits. |

Employees can withdraw unposted requests to release the dates and keep the history. Only the approver's final decision submits the application, updates attendance and creates the HRMS ledger entry. The manager's queue shows current assignments.

**Remaining Leave** and **Team Leave** each have independent settings for multiple absence types, workflow statuses and a saved calendar. Defaults include agreed plans, plans awaiting final approval, submitted unplanned absences and posted leave. Status filters affect the next absence, timeline and calendar. HRMS calculates balances by type as of today, December 31 for past years or January 1 for future years.

- **Planned Leave Calendar** opens the native calendar for your own applications or your permitted team. An empty, deleted, inaccessible or incompatible saved calendar opens `default`. Switch the timeline between a year and four weeks. Select a period to open the application.
- **Leave Balances** opens the standard `Employee Leave Balance Summary` report for the company. Personal navigation also sets the employee and balance date. Report and row permissions still apply.

In **Team Leave**, each visible state has its own legend label. Set **Style** on the **Workflow State** record and refresh the widget. Intervals and legend swatches use the background of the corresponding Desk status indicator. In light mode, each interval has a thin outline in the text colour of that indicator. The outline disappears when you switch to dark mode. Periods without a style use a neutral colour.

**Administrator setup**

Check HRMS, Dinext Workflow, the scheduler, employee and approver roles, and each employee's Leave Approver. Review existing workflow priorities, server scripts and draft notifications. Back up any overlapping rules and resolve conflicts before enabling the workflow. Substitute your site's own names in these examples.

To cover all current and future companies, run once

```sh
bench --site localhost execute dinext_common.portal.leave_setup.configure_site --kwargs '{"planned_types":["Annual Leave"],"notice_days":14}'
```

To configure a single company, use

```sh
bench --site localhost execute dinext_common.portal.leave_setup.configure --kwargs '{"company":"Example","planned_types":["Annual Leave"],"notice_days":14}'
```

An explicit company profile takes precedence. The site workflow and reminder are named `Leave Planning` and `Confirm Leave`. Company-specific names have a company suffix. Before adding an exception, complete open requests under the site workflow for that company and choose an available order ahead of the site workflow. Setup excludes the company from the site reminder. Changing the employee’s Leave Approver refreshes outstanding manager assignments.

Open the generated record in **Workflow**. Edit conditions on the draft and revision transitions to select planned types. Optional setup arguments include `state_field`, `employee_role`, `approver_role` and an available `order`. Edit the generated transitions and state rows in Desk. Keep state row identities because the portal references them. When renaming the agreed state, update the reminder condition and saved filters.

New workflows mark **Leave Revision Requested** and **Leave Withdrawn** as optional. To apply these defaults to an existing workflow, select **Is Optional State** on both rows. When employees can only revise or withdraw a request, the required approvals list shows the assigned approver. Employees keep both actions.

Set **Days in Advance** in the generated system notification. This controls the route threshold and the reminder sent to the author of an agreed plan. Saving a changed interval also refreshes affected open drafts, revisions and pending plans. The title and message use the applicant’s language when the notification is sent. The hourly `dinext_common.portal.leave.reconcile_pending` job refreshes eligible actions without submitting anything. Run `bench --site localhost migrate` to register scheduled jobs and `bench build --app dinext_common` to build the assets.

Setup and migration include all open applications in scope regardless of creation date. Existing HRMS requests sent to an approver, direct requests and confirmed plans share **Leave Pending Approval**. Unsent requests start as drafts. Check employee and approver assignments if a request has no eligible reviewer. Migration preserves closed applications and decision history. It combines equivalent final steps and updates saved widget filters. Review the two steps manually if you gave them different approval rules.

Repeated setup preserves customer settings. Earlier Event plans remain archived without conversion or new mirrors. Other companies can retain their legacy plan source.

### My Company

Open **My Company** in the Desk sidebar for company news, the organization chart and employee events. **Company News** uses **Bento Grid** with size **S** and shows available covers, subtitles and ratings. Pinned articles appear first. **Fit Height to Content** lets the feed grow as you scroll. On a wide screen, the organization chart sits above employee occasions to the right of the feed. Enable **All News** in the widget settings to offer a link to Corporate News.

1. A Workspace Manager can edit the shared dashboard. Add **Navigation Card** widgets for your document library, calendar and support channels. Select or enter a destination that readers can access. In the news widget, leave **Number of Records** blank to load more articles as you scroll. Set a limit to show a fixed number. Select one or more values in **News Categories** and **Publication Kinds** to filter the feed. You can also change the layout.
2. Add **Birthdays**, **Work Anniversaries** or **New Colleagues** from the widget catalog. A System Manager with shared layout edit access can open each widget's settings to enable it, select audience roles and set **Days to Show** from 1 to 366. New instances start disabled with a 30-day period. For birthdays, select a published **Birthday Consent Policy**. A birthday appears when the employee has accepted that policy.
3. Add **Upcoming Company Events** from the My Company catalog and select an Event category. The widget starts with up to six public occurrences within 30 days. Viewers need read access to `Event`. Links appear when they can open `Event` in Desk. Use the same category for a separate calendar shortcut.
4. A System Manager with shared layout edit access can add **New Appointments** from the catalog when HRMS sources are available. Choose **Appointment Sources**, **Appointment Changes**, the period and the record limit. The widget shows effective promotions and transfers that the viewer can read in HRMS.

### Portal data sources

| Workspace | Standard personnel records | Other sources |
| --- | --- | --- |
| My Company | ERPNext `Employee` supplies the reporting hierarchy and dates for birthdays, work anniversaries and new colleagues. `Company`, `Branch`, `Department` and `Designation` supply organization labels. HRMS `Employee Promotion` and `Employee Transfer` supply appointments. | Dinext `Corporate News` and `Corporate News Category` supply publications. Frappe `Event` supplies calendar events. Dinext consent records govern birthday publication. An optional staff directory linked to `Employee` supplies display fields and directory access. |
| My Team | ERPNext `Employee` supplies the team hierarchy. HRMS uses `Leave Application` for approved leave and the decision queue, `Goal` and `Appraisal` for performance, and `Employee Performance Feedback` for the feedback queue. | A configured leave plan can supply planned absences. Frappe `Calendar View` supplies the selected saved calendar. **My Approvals** opens Dinext Workflow approvals. |
| My Cabinet | ERPNext `Employee` supplies the profile. HRMS uses `Salary Slip`, `Leave Application`, `Leave Type`, `Leave Allocation` and `Leave Ledger Entry` for payroll and leave, and `Training Event` and `Training Event Employee` for training. | Frappe Helpdesk `HD Ticket` supplies requests when Helpdesk is installed. Optional service links point to the Workspace chosen in the widget. |

On sites with the optional Staff Records integration enabled, planned absences and training certificates can also use `Event` and `Document` records linked to the standard employee.

### Desk attendance

1. As a System Manager, open **Desk Attendance Settings** from **Corporate Portal → Analytics**. **Tracked Workspaces** starts with the available public **My Company**, **My Team** and **My Cabinet** pages. Select any public Workspace you want to track.
2. Set **Statistics Time Zone** before the first visit and turn on **Collect Workspace Visits**. Collection starts disabled.
3. The **Desk Attendance** and **Workspace Popularity** reports open with a seven-day period and offer standard date filters. Their chart widgets include links to the reports. Set the chart's **Report** field to a permitted saved attendance report to use its saved filters. Use the standard **Dashboard Chart** widget for other chart sources.

### Workspace sidebar hover-expand

The feature is **enabled** by default. Disable it through the site's `site_config.json`:

```json
{
  "dinext_workspace_sidebar_hover_expand": 0
}
```

An absent key or a value of `1` / `true` keeps the behavior enabled.
After changing the configuration, run `bench --site your-site.local clear-cache`
and refresh Desk (or sign in again) to load updated bootinfo.

Temporary opening on hover uses a fixed overlay over the work area; the main
screen width does not change. Full expansion through the toggle button (on Workspaces
only) still occupies a layout column.

On Workspaces, when the sidebar is collapsed, a small left padding is added to the main
column (`--dinext-ws-rail-pad-left`) so content does not touch the
icon rail. On List/Form/Report and other Desk screens, the collapsed workspace rail
mounts in the current page's `.layout-side-section` (creating the column if
necessary). The list/form sidebar remains alongside it and does not become an
icon rail; the page toggle button controls those sidebars, rather than the workspace menu. On the Form
of a saved document, the native form sidebar is open by default; for a new,
unsaved document, Frappe continues to hide it until Save.

The standard Frappe overlay remains at mobile widths.

### Dinext Dashboard

Click the Dashboard icon on Dinext, Settings or Information Security and choose **Customize for Me**.
On other Workspaces the owner of a private page or a Workspace Manager for a public page can
choose **Enable Dashboard** to copy the blocks and their settings once. Desk retains the original
Workspace and controls access. Data and permissions stay current. Use **Edit Shared Dashboard**
for defaults and **New Dashboard** to create a personal page or copy the current one.

Use **Preview** in the Widget Catalog to see a widget before adding it. The dashboard, editor
and preview follow the active Desk theme without a reload. A Number Card uses its selected
dashboard background or adapts the background of its source card to the active theme.

The widget title and icon share one line and stay visible when you scroll within a
fixed-height widget. Hover over a shortened title to read it in full. The chart menu remains
accessible in a compact tile. To clear an appearance setting, choose its blank option in
**Appearance** and save the widget.

Turn on **Fit Height to Content** in the layout settings to grow and shrink a widget as
its content changes. New sections fit their contents by default. A fixed-height section
scrolls when a child exceeds the space available. Positioned widgets use the same grid
in the editor and in view mode at the same window width.

Workspace Managers and System Managers with write access to an active shared Workspace
can independently restrict layout changes, widget additions, and widget removal in
**Dashboard Restrictions**.

System Managers can use **Export Dashboard** and **Import Dashboard** to transfer saved layouts
and selected dependencies in JSON. Preview checks access and lists missing or differing dependencies.
Existing records retain their local settings. Workspace management permissions still apply.
[See the provider example and user guide](docs/dashboard.md).

Workspace controls page access. In **Edit Shared Dashboard**, open a widget to limit
its visibility by role or disable it. Disabled widgets remain available in the shared
editor. For a combined list, select one or more DocTypes and use the Frappe filter
controls for each source.

Applications can supply cards and lists through `sources` in `dinext_dashboard_providers`.
This leaves each application's own Workspace opt-in. Update all providers and back up the
site before migrating. See the [dashboard guide](docs/dashboard.md) for upgrade details.

### Information Security

Open **Information Security** at `/app/information-security`. The workspace
provides these tools.

- **Application Audit Journal** records sign-in attempts, access to protected
  documents, and file and report delivery for events covered by the audit policy.
  Use session and request IDs to find related events.
- **Administrative Audit Journal** records changes to accounts, roles, access
  rules and security settings. It shows who performed the operation and the
  recorded field changes.
- **Deletion Snapshots** opens preserved documents and their version history
  for document types selected in the site policy.
- **Audit Export** downloads filtered events as JSON. **Audit Rotation** shows
  the state of journal generations and requests archival through a configured adapter.
- **Information Security Metrics** summarizes sign-ins and personal data
  disclosures. An auditor with export access can download Excel or use the
  authenticated aggregate API.

Choose **Open Context** in either journal to see the identities, request
provenance, outcome code and export metadata recorded for an event. Filter by
subject, target, trace or gateway request ID to find related events. The
same filters and recorded context are available in authorized JSON exports.

Assign one or more of the four standard roles directly or through Frappe Role
Profiles. Each role opens the workspace.

| Role | Access |
| --- | --- |
| `Information Security Auditor` | Read both audit journals and view deletion snapshots. |
| `Information Security Policy Manager` | Manage audit, consent, personal data sources and incompatible role pairs. View integrity status. |
| `Information Security Archive Operator` | View journal generation status and request archival. |
| `Information Security Audit Exporter` | Export events from a journal the user currently has permission to read. |

Standard Frappe permissions apply to the linked account, role and permissions
tools. Layout editing uses the native `System Manager` and `Workspace Manager`
roles.

Enable auditing in **Information Security Settings** and choose the audit
scope, external event sources, retention, archiving and integrity checks for
the site. Set snapshot retention separately. The settings and their table rows
include English and Russian instructions with examples. For instance, add a
`Task` read rule or select `first_name` in a personal data source. Use
**Workspace Layout** to reorder or hide cards and add site-specific links
through Desk.

Configure **Personal Data Sources** to select documents, subject links and
individual fields included in a personal JSON download. In Desk, open
**My Personal Data** from the user menu to give or withdraw consent, review
the history and terms of your decisions, and request or download your JSON.
Website Users manage consents and downloads from the account sidebar.
Enable privacy controls and managed downloads independently in
**Information Security Settings**. The standard Frappe form at
`/request-data` uses email delivery while managed downloads are disabled.
When managed downloads are enabled, the form tells users where to request
their private JSON.

Create a **Privacy Consent Policy** with a key such as `portal-profile`. In a
**Privacy Consent Version**, select the policy, enter the purpose and terms,
and select the audience roles and **Privacy Resources**. Save the draft and
submit it to publish. To change the terms, publish a new version under the
same policy key. The policy shows the current version and its revision number.
The next protected request uses the current decision. Add
**Incompatible Roles** to prevent the same user from receiving both roles
in a pair.

Once configured, the HTTPS collector receives the complete audit event.
Its identifier, schema version and investigation context are also available in
the audit journal export and archive.

[Information Security setup and integration guide](docs/information-security.md)

### News and Articles

Open **News and Articles** in Desk to manage your own publications as an author,
review your categories as a category owner or see all material as Administrator.
Readers use the **Published Articles** widget on any dashboard. Choose values
in **News Categories** and **Publication Kinds**. Set **Number of Records** to
limit the feed, or leave it blank to load available
publications as the reader scrolls. Pinned items come first, followed by the
most recent available publications. Changing this widget preserves the sidebar.

In the widget settings, turn **Show Cover Image**, **Show Subtitle** and
**Show Ratings** on independently. The rating summary shows the number of
ratings the current user can see and the average on a five-point scale.
Choose **List**, **Equal Cards**, **Masonry**, **Bento Grid** or
**Editorial Grid**. Card sizes **S**, **M** and **L** adjust how many cards fit
across the widget. Bento repeats groups of large and small cards. Editorial
highlights the first publication. Existing widgets start in List with the
optional display fields off. The dashboard loads assets for the layouts it uses.
Click anywhere on the row or card to open the article. Pins and urgency use
icons. The article's optional **Background Color** applies to its row or card.

A System Manager maintains **Publication Kind** and **Corporate News Category**.
A fresh installation with empty catalogs adds these entries once.

| Catalog | Starting entries |
| --- | --- |
| News categories | Company and Strategy, People and Culture, Policies and Processes, Benefits and Support, Learning and Development, Workplace and Services, Company Events |
| Publication kinds | News, Article, Announcement, Instruction |

Starter categories are disabled. Select a user in **Category Owner** and enable
the category when it is ready. The default workflow assigns reviews to that
user. Edit the displayed name to rename an entry while retaining its links.
Desk displays the starter labels in the viewer's language. Add local names and
translations with the standard catalog and **Translation** records. Disabling
an entry removes it from new selections and preserves saved publication links.
Upgrades preserve both catalogs. The publication kind is optional.
In **Publication Settings**, select the active workflow's draft, revision and
review states and the expiry warning interval (seven days by default).
Dashboard layout changes survive upgrades.

**Editorial Plan** shows deadlines, scheduled, current and withdrawn items.
Select a period and group releases by day, week, month, category or kind.
**Publication Analytics** counts eligible comments, ratings and confirmed
Desk openings for the selected period. **Popular Articles** ranks by openings
when collection is enabled and by visible comments otherwise.
**Categories Without Publications** checks overlap with actual publication
intervals. Only category owners and Administrator can check coverage.
Incomplete history is flagged. Approval history, duration, deadline and
delivery links follow their own permissions.

**Record article openings** is off by default. Review data collection and
retention before enabling it. A visible article visit records the signed-in
user and article in View Log. Cached returns count again. Background loads
and comment refreshes do not. View Log retention limits the history available.
Missing collection data does not mean zero readers.

### Corporate News in Desk

The **Dinext Portal** module includes Corporate News, categories, publication
ratings, urgent announcement settings and the delayed delivery queue. To manage
search languages and providers, open **Global Search Settings → Fuzzy Search
Settings**.

Open **Corporate News** in Desk. Submitted articles open in reading mode for every
user who can access them. The title, formatted text and publication date appear
above the comments and rating actions on the original Desk route. The native menu
and workflow actions follow the user's permissions on the article. Sites with
Frappe Comment Xt also show threaded replies, mentions and comment visibility.

The first installation publishes **Getting started with Dinext** in its own
**Getting Started with Dinext** category. Readers with standard news access can
open the article from the news list or a published-articles widget. The article
uses Russian on Russian-language sites and English on other sites. It includes
two packaged images and links to the Dinext guides on `docs.dinext.ru`.
The first setup wizard applies the selected language and time zone to the stock
article. Administrator is the initial category owner. Upgrades retain the
article and category settings.

While editing a draft, add an optional **Subtitle** and attach a **Cover Image**.
The reading view places them above the article body. The private attachment is
available to users who can read the article.

1. Assign **Corporate News Author** and **Corporate News Reader** to the people
   who need them. Set reader access for your audience roles in Role Permission
   Manager. The automatic **Desk User** grant supports scoped editorial access.
2. In **Corporate News Category**, assign the owner in **Category Owner**.
   The stock workflow routes approvals to the assigned Desk user. Administrator
   can send their own drafts through the same workflow. The owner can return
   an article with a reason, approve and submit it, or cancel a submitted
   article to withdraw it. If the owner changes during review, the workflow
   opens a task for the new approver and records the previous task as cancelled.
3. Leave **Company** blank for an article available to eligible readers across
   companies. Choose a company to limit it to readers with permission for that
   company. Set **Publish From**, an optional **Publish Until**, and **Rating
   Visibility** in the draft. A submitted article becomes available when its
   period starts. The end time is exclusive. Leave it empty for a permanent
   article. Updates preserve custom workflows and search settings.
4. For urgent news, select the Corporate News fields and an optional Custom
   System Notification in **Desk Announcement Settings**. Match priority
   against the stored value `Urgent`. If needed, map the urgent audience and
   end date separately from ordinary article access.

**Ratings and reviews** below the article shows the average and recent reviews
the current reader can see. Use **Rate publication** or **Edit review** to save
a rating and optional feedback in a Desk dialog. A public rating is visible to
readers of the article. A private rating is visible to the evaluator, the
article author, the current category owner and Administrator. Comment visibility
is configured per comment.

### Dinext News Feed / What's New

This subsystem replaces Frappe's standard weekly changelog aggregation
with Dinext's own feed.

**Publisher** (normally the documentation site where content is maintained):

- DocType `Dinext News Feed`: `title`, `app_name`, `link`,
  `posting_timestamp`, `is_published`;
- the guest API `dinext_common.changelog_feed.get_published_feed` returns up to 20
  published records newer than `since`.

**Consumer** (ERP/Desk sites):

- hook `get_changelog_feed = dinext_common.changelog_feed.get_feed`;
- daily scheduler `dinext_common.changelog_feed.sync_dinext_news_feed`;
- the same setup runs from `after_install` and `after_migrate`;
- on success, the local `Changelog Feed` is completely replaced with publisher data;
- on network/HTTP errors, the local feed is **not** cleared; the error is written to Error Log.

The publisher URL is set in `site_config.json` (default:
`https://docs.dinext.ru`):

```json
{
  "dinext_news_feed_url": "https://docs.dinext.ru"
}
```

Daily synchronization requires the scheduler, workers and network access
from the consumer site to the publisher URL.

### Fixture Analysis

The **Fixture Analysis** page helps check fixture differences before
importing metadata into the site. It is read-only: the database and fixture files
are not modified.

**Access:** the `System Manager` role (Desk route `/app/fixture-analysis`). After
installing or updating the application, run
`bench --site your-site.local migrate` to create the standard Page
document, then `bench build --app dinext_common`.

**What is compared:**

- JSON fixtures in each installed application (`hooks.fixtures` and
  `fixtures/*.json`);
- current records in the site database, respecting fixture filters if declared in
  `hooks.py`.

**Interface:**

1. **Applications and DocTypes** — summary counts by application and DocType
   (`file_only`, `db_only`, `changed`, `equal`).
2. **Records** — status filter and search by record name or changed field
   paths.
3. **Details** — field-level diff; for long text (for example, `script` in
   `Client Script` / `Server Script`), a line-by-line diff with line numbers and
   context.

**Record statuses:**

| Status | Meaning |
| --- | --- |
| `file_only` | Present in the fixture file, absent from the database (will be added on import). |
| `db_only` | Present in the database, absent from the fixture file. |
| `changed` | The record exists on both sides, but field values differ. |
| `equal` | No significant differences after ignoring internal metadata fields. |

For records that exist in the database, use **Open in System** to open
the corresponding Frappe form (including Single DocTypes).

**Whitelisted API** (used by the page; the same `System Manager` role):

- `dinext_common.fixture_analysis_api.get_fixture_analysis_overview`
- `dinext_common.fixture_analysis_api.get_fixture_analysis_records`
- `dinext_common.fixture_analysis_api.get_fixture_analysis_record_detail`

Implementation: `dinext_common/fixture_analysis_api.py` and
`dinext_common/dinext_common/fixture_analysis/` (`discovery.py`,
`diff_engine.py`, `service.py`, `formatters.py`).

### Data cleanup

The cleanup subsystem is configured through the single
`Data Cleanup Rules` document. Each child table defines whether cleanup is enabled,
how many days of history to retain, and filters specific to the rule type.

Rule types:

- `Version Cleanup Rule`: by age and optionally by reference DocType;
- `Comment Cleanup Rule`: by age, comment type and optionally by
  reference DocType;
- `File Cleanup Rule`: by age, file type, visibility, folder, size,
  linked DocType and field;
- `Communication Cleanup Rule`: by age, communication type, channel and
  optionally by reference DocType;
- `Event Cleanup Rule`: by age, category, type and event status;
- `Workflow Cleanup Rule`: by age, optionally by reference DocType and
  workflow status.

The workflow cleanup job removes eligible terminal approval rounds, then old `Workflow Process` records and obsolete `Workflow Document Context` records. The last process and the context of a live document are kept so the workflow engine can resume automatic transitions.

The application also installs enabled Server Scripts from fixtures:

- `Data Cleanup Daily` — daily `Scheduler Event`;
- `Data Cleanup Version` — the `dinext_common_data_cleanup_version` API method;
- `Data Cleanup Comment` — the `dinext_common_data_cleanup_comment` API method;
- `Data Cleanup File` — the `dinext_common_data_cleanup_file` API method;
- `Data Cleanup Communication` — the `dinext_common_data_cleanup_communication` API method;
- `Data Cleanup Event` — the `dinext_common_data_cleanup_event` API method;
- `Data Cleanup Workflow` — the `dinext_common_data_cleanup_workflow` API method.

`Data Cleanup Daily` reads the current `Data Cleanup Rules` document and queues
one long-running cleanup job in `long` for each enabled
category. Cleanup scripts delete matching records in batches with periodic
commit.

### Parallel Workflow approval

The shared engine lives in `dinext_common.workflow_approval` and is enabled by default. Set `enable_parallel_workflow_approval` to `0` in the site's `site_config.json` to use standard Frappe Workflow. Desk uses the effective server setting.

Workflow Transition can select candidates from the allowed role, a User link, a User Group, a child table or an installed application source. The role, condition and source access still apply. To choose a group, the workflow editor needs Frappe read access to User Group. A new Minimum transition uses a strict quorum. Existing transitions keep their effective quorum until edited. Use **Recheck Eligibility Before Voting** in Workflow to apply current eligibility before each new vote.

Several Workflows may be active for one document type. A positive unique `custom_selection_order` and `custom_activation_condition` select the first matching definition. The first accepted action pins the process to that definition. A terminal state completes the process. Scenario routing can prepare a new instance when the same definition still matches. Use a condition that checks the document state to end the scenario after approval. In native mode, a Workflow with an empty activation condition keeps the stored state on later saves. Each document keeps its own process history.

When the flag is enabled:

- Outgoing Workflow transitions with `Any` / `All` / `Minimum` policies create a `Workflow Task` round with a snapshot of eligible approvers.
- Votes, bulk actions and finalization use overrides for `frappe.model.workflow.apply_workflow`, `bulk_workflow_approval`, `get_transitions` and `get_common_transition_actions`.
- Signed-link confirmation uses `dinext_common.workflow_approval.signed_links`.

The **My Approvals** workspace (`/app/my-approvals`) contains `My open approvals`, `Новые сегодня` (New today), `My completed approvals` and `Автоматически выполнено за 30 дней` (Automatically completed in 30 days), the `Pending approvals by document type` chart based on `My Approvals`, and links to `My Approvals`, `My Approval History` and `Approval Monitoring`. Its monitoring section includes open rounds, errors, longest waits and manual decisions in the last 30 days; charts include `Open tasks by approver`, `Open task age by approver`, `Open rounds by document type` and `Approval duration by document type`, with links to `Approval Load` and `Approval Duration`. Monitoring figures include only observable Workflows and readable source documents. `ensure_workflow_approval_desk_records` creates cards, charts, the workspace and Email Templates on migration. The `dinext_dashboard.registry.standard_pages` provider contributes the card.

Reports in the Dinext Common module:

- `My Approvals` — personal queue;
- `My Approval History` — decision history;
- `Approval Monitoring` — round monitoring for authorized roles;
- `Approval Load` — open assignments by approver;
- `Approval Duration` — manual approval duration and open rounds by group.

Key whitelisted methods in `dinext_common.workflow_approval.api`:

- `apply_workflow`, `vote`, `bulk_vote`, `bulk_task_vote`,
  `bulk_workflow_approval`;
- `get_my_queue`, `get_my_history`, `get_source_approval_history`,
  `get_pending_approvers`, `get_transitions`, `get_common_transition_actions`;
- `open_approval_count`, `new_approval_count`, `completed_approval_count`,
  `automatic_approval_count`, `attention_approval_count`,
  `get_approval_dashboard`, `get_legacy_number_card_result`,
  `open_control_round_count`, `attention_control_round_count`,
  `longest_control_wait`, `control_decision_count`,
  `get_monitored_tasks`;
- `reset_round`, `retry_finalization` (System Manager).

Default Email Templates, used when no applicable custom template is configured:

- `Dinext Workflow Action`
- `Dinext Workflow Correction`
- `Dinext Workflow Digest`
- `Dinext Timesheet Workflow Digest` (provided by `dinext_timesheets`)
- `Dinext Timesheet Workflow Correction` (provided by `dinext_timesheets`)
- `Dinext Workflow Deadline Digest`
- `Dinext Timesheet Workflow Deadline Digest` (provided by `dinext_timesheets`)

Domain applications integrate through `workflow_approval_lock_dependencies`, `workflow_approval_pending_approvers`, `workflow_approval_vote_completed` and `workflow_approval_digest_item`. AFL form behavior belongs to `dinext_projects`; User Timesheet position actions are orchestrated by `dinext_timesheets.workflow_approval`.

The `cutover_parallel_workflow_approvals` patch runs when `site_config` contains `run_parallel_workflow_cutover`. It records completion and preserves the site's workflow mode.

### Workflow email profiles, deadlines and discipline

`Send Email Alert` is the Workflow-wide master switch. Each state's `Send Email On State` independently permits delivery. An untouched state inherits the complete Workflow email profile. Changing mode, schedule, template or PDF creates a state override from the current inherited profile; **Use Workflow settings** restores inheritance without changing that state's permission flag. The form identifies inherited and state-owned settings. State overrides, including explicitly disabled grouping, take priority over Workflow defaults.

With `Group Workflow Action Emails`, configure a positive Hours/Days interval and a digest template. Days accepts multiple normalized local times, such as `08:00, 17:00`; Hours hides times. Without grouping, `Next Action Email Template` and optional PDF are available in **Workflow Approval Email**. Individual mail contains one personalized task with its permitted next actions; digests are separated by Workflow, state and recipient. Dispatch rechecks user activation, source/parent read access, Workflow subscription and current transition `Send Email To Creator` flags by UUID. Creator filtering never changes voting rights. Schedule changes re-anchor future delivery; retries and existing Email Queue entries protect against duplicate formation.

The seven standard templates are `Dinext Workflow Digest`, `Dinext Workflow Action`, `Dinext Workflow Correction`, `Dinext Timesheet Workflow Digest`, `Dinext Timesheet Workflow Correction`, `Dinext Workflow Deadline Digest` and `Dinext Timesheet Workflow Deadline Digest`. Known stock versions are upgraded while customer edits are preserved. Subjects/body use the recipient's language with system fallback, business document titles and human names. A compact header, spaced content/actions and a full-width footer provide the Dinext logo, website and notification-settings links while retaining account signatures. Equivalent Any/threshold-one choices offered through multiple roles become one email button; distinct conditions, destinations and voting semantics stay separate.

Correction mail shows the entry transition's author/comment and document link, with no transition buttons. Ordinary Timesheet digests retain authors, parent timesheets, canonical position numbers, **project — task — role**, and pending hours. Each position's total is followed by its nonzero dated hours/comments, for example `Hours: 8 (2 h — testing, 3.5 h — development, 2.5 h — documentation)`. Links lead to the parent timesheet. Manager overdue digests show only parent timesheets, responsible approvers and overdue information, with no positions, author sections or action buttons. Signed links open a preview; POST confirmation enforces live required-comment rules and single-use commands.

Mandatory-target transitions may configure a positive deadline in Hours/Days, a user/role recipient, template and immediate or scheduled escalation. `workflow_deadline_extensions` adds DocType-specific interval, sending-cadence and recipient providers. `dinext_projects` supplies **Working Days** from the approver's Worker holiday calendar and the current **Worker Group Manager**. A short working date counts as one working day; this is a date-based policy. The approved UTP default is **3 Working Days**, with manager digests at `08:00, 17:00`. It is distinct from 24 working hours.

`Approval Deadline Discipline` reports due-date cohorts; errors/unknown history do not improve percentages, and no observations produce a translated empty result. My Approvals includes deadline cards and a standard chart. `dinext_timesheets` owns submission/approval discipline and My Timesheets deadline controls. All rows and figures enforce source/task access. Standard diagnostic text is translated when displayed, preserving stored history.

Task delivery snapshots retain the Action's delivery identity/state for projection recovery. Reconciliation repairs missing open ToDo/Action records without resetting an existing delivery decision. Migration copies legacy Action state; if both a legacy Action and its delivery evidence are already missing, historical immediate delivery remains explicitly unknown and is not invented. Future digest slots can include the restored current task. Retention is available only to System Manager, requires POST remotely, and preserves active work and reused history. A rejected removed-action vote does not commit the caller's unrelated transaction.

### Workflow checks and acceptance scope

Run server regressions on a dedicated local test site, for example:

```bash
bench --site your-test-site.local run-tests --module dinext_common.tests.test_workflow_standards
bench --site your-test-site.local run-tests --module dinext_common.tests.test_workflow_approval_desk
bench --site your-test-site.local run-tests --module dinext_common.tests.test_workflow_deadline_integration
bench --site your-test-site.local run-ui-tests dinext_common --headless
```

UI acceptance covers Russian/English/system language, light/dark themes and mobile widths. The 11 November email acceptance confirmed 345 server tests, 6 Cypress scenarios and 14 selected SMTP messages by exact IMAP Message-ID; those figures belong to that recorded code revision, not every later commit. This audit records its own regression results separately in central `dinext-docs` under `process/development-management/acceptance/`. Actual installed Windows Outlook rendering remains unverified because the supported Windows bridge is unavailable; native MIME and browser checks cover the shared table row and footer width.

### On-demand libraries

Only libraries needed by Dinext Common itself are loaded automatically. For
other libraries, lazy loading through `frappe.require()` from the
consuming application is preferred.

**DinextTable** — an editable table built on AG Grid 35 Community. Core documentation:
[`dinext_common/public/js/table/README.md`](dinext_common/public/js/table/README.md).

```javascript
frappe.require(["dinext-table.bundle.js"], () => {
	DinextTable.create({ container, data, columns, edit: true });
});
```

**Form Conflict Merge** is included through the
`form-conflict-merge.bundle.js` bundle; sources are in
`dinext_common/public/js/form_conflict_merge/`. The consuming application
calls `dinext_common.formConflictMerge.install(...)`.

**DinextCharts** (`dinext_common/public/js/charts/dinext-charts-core.js`) lazily
loads ECharts and provides panel helpers consistent with the Desk theme.

Other assets:

```javascript
frappe.require(
	[
		"/assets/dinext_common/js/frappe-gantt.umd.js",
		"/assets/dinext_common/css/frappe-gantt.css",
	],
	function () {
		// Use window.Gantt here.
	}
);
```

```javascript
frappe.require(["/assets/dinext_common/js/echarts.min.js"], function () {
	// Use window.echarts here.
});
```

### Dinext chart of accounts

`override_doctype_class` for `Company` and `override_whitelisted_methods` for
CoA selection substitute the **Dinext** template from
`dinext_common/setup/data/coa_importer_template.xlsx` if the company is not
copying the chart of accounts from an existing company.

### Search in Desk

Open **Global Search Settings → Fuzzy Search Settings** as a System Manager.
Keep the searchable document types in Global Search Settings. Set **In Global
Search** on the fields to include and use **Title Field** for the form title.
Desk checks the current record, child rows and readable fields before displaying
a hit. It uses Frappe's full-text index. There is no separate source list.

1. Enable fuzzy search and select active languages from **Language**. Russian
   uses the pymorphy3 dictionary. Other languages use available Whoosh stemmers
   or standard search. For multiple languages Desk selects compatible profiles
   locally by script and Lingua. Quoted phrases and identifiers stay literal.
2. Use **Related Terms** for alternative text queries. Enable installed
   **Search Providers** individually. New providers start disabled. Review
   their descriptions before enabling an external model. Only a submitted
   query goes to confirmed providers, once per search. Typing and paging stay
   local. Results marked **By meaning** supplement the ordinary results.
3. Save, then use **Refresh Status** to see the provider state. **Rebuild Index**
   queues text indexing. Keep the long queue worker running.

Apps register Python methods with `portal_search_providers`. Each entry in
`portal_search_provider_info` identifies a method, label, application, mode,
description, optional health method and optional `confirmed` flag. Providers
enforce their own record and field permissions. Use `portal_search_rebuilders`
for asynchronous index updates when the active language set changes.

### Timed Desk announcements

Set the publication window in the source DocType's permissions for both lists
and individual records. Include the start and exclude the end. A blank end
keeps an item published. Limit editorial exceptions to the intended owners.
Check existing shares before enabling timed publications.

In **Desk Announcement Settings**, map the source, headline, urgency, optional
state, publication dates, urgency end, role and company. The banner disappears
at the earlier end. Desk updates open tabs via Realtime and polls every 30 seconds.
To deliver bell alerts, select an enabled **Notification** with event **Custom**,
channel **System Notification** and type **Alert**. Configure its recipients.
The short worker handles immediate delivery after commit. The scheduler checks
**Desk Announcement Delivery** every minute for due and failed items. Delivery
checks access again and stores a receipt per recipient to prevent duplicate alerts.

## 📦 Technologies

- **Backend:** Python 3.10+, Frappe Framework, ERPNext.
- **Frontend:** JavaScript for Desk customizations; CSS/SCSS for shared styles and
  the website theme.
- **Tables:** AG Grid Community 35 (DinextTable).
- **Data:** MariaDB or PostgreSQL through the Frappe ORM.
- **Package build:** `flit_core` in `pyproject.toml`.
- **Code quality:** pre-commit (`ruff`, `eslint`, `prettier`,
  `pre-commit-hooks`).

## 🔧 Configuration

The main configuration is in `dinext_common/hooks.py`.

Key hooks and settings:

- `app_logo_url = "/assets/dinext_common/images/DI_SQ_NBG.png"`
- `app_icon = "/assets/dinext_common/images/DINEXT_FAVICON.ico"`
- `website_context` provides the public website favicon and splash image.
- `app_include_css` loads `common.css`, `workspace_sidebar_hover.css` and `workflow_approval.css`.
- `app_include_js` loads shared Desk scripts globally, including `workspace_slug_redirects.js`, `workspace_sidebar_hover.js` and `workflow_approval.js`.
- `extend_bootinfo = ["dinext_common.boot.extend_bootinfo"]` passes `dinext_workspace_sidebar_hover_expand` and `enable_parallel_workflow_approval` to Desk and removes `Home` from `allowed_workspaces`.
- `after_install = "dinext_common.install.after_install"`
- `after_migrate` configures the news feed and workspace menu and ensures approval metadata and Desk records.
- `doc_events.User.after_insert` calls `dinext_common.setup.workspace.set_default_workspace_for_new_user`.
- The daily scheduler calls `dinext_common.changelog_feed.sync_dinext_news_feed`.
- The `* * * * *` cron dispatches ordinary and deadline notifications and repairs pending finalizations.
- `get_changelog_feed = "dinext_common.changelog_feed.get_feed"`
- `doctype_js` scopes Project, Workflow, Workflow Action and Notification Settings scripts to their forms.
- `has_permission` / `permission_query_conditions` protect `Workflow Task` and `Workflow Action`.
- Workflow validation invokes `workflow_approval.metadata.validate_workflow_doc`; source document lifecycle hooks reconcile approval rounds.
- Overrides cover the Dinext chart of accounts, the workspace sidebar and Workflow RPCs, including signed `apply_action` / `confirm_action`.
- Migration patches are registered in `dinext_common/patches.txt`, including initial approval setup, assignee migration and guarded cutover.

`site_config.json` options:

```json
{
  "dinext_workspace_sidebar_hover_expand": 1,
  "dinext_news_feed_url": "https://docs.dinext.ru",
  "dinext_hidden_apps": ["erpnext", "hrms"],
  "enable_parallel_workflow_approval": 1
}
```

- `dinext_workspace_sidebar_hover_expand` enables sidebar hover expansion; it defaults to enabled.
- `dinext_news_feed_url` is the News Feed publisher base URL. The trailing slash is removed; an empty value means `https://docs.dinext.ru`.
- `dinext_hidden_apps` is the complete list of application names hidden from `/apps` and its API. With no key, `erpnext` and `hrms` are hidden; `[]` hides none. Use `app_name`, such as `crm`, rather than a tile's visible title.
- `enable_parallel_workflow_approval` is enabled by default. Set it to `0` with `bench --site your-site.local set-config enable_parallel_workflow_approval 0 --parse` to select standard Frappe Workflow on that site. Clear the site cache and refresh Desk after changing it.

After changing `dinext_hidden_apps`, run
`bench --site your-site.local migrate` — this assigns `dinext_common`
as the system and user default app if the previous default is empty or has become
hidden. Then run `bench --site your-site.local clear-cache` and
reload Desk. An explicit default pointing to a visible application is not overwritten.
With Gunicorn `--preload`, restart the web worker.

This repository declares no environment variables of its own: site parameters
use the standard Bench/Frappe mechanism.

Fixtures exported by the application:

- `Website Settings`
- `Navbar Settings`
- `Data Cleanup Rules`
- `Web Page` records filtered by the `Dinext Common` module
- `Client Script` records filtered by the `Dinext Common` module
- `Server Script` records filtered by the `Dinext Common` module and `disabled = 0`
- `Custom Field` records filtered by the `Dinext Common` module
- `Holiday List` named `Праздники и выходные РФ`

Fixture behavior:

- `Website Settings` sets the public application name to `Dinext`,
  `home_page` = `homepage`, and disables registration, the banner and the link to
  `Dinext Theme`;
- `Navbar Settings` sets the logo and menu items: `Documentation`, `About`,
  `Мои замещения` (My Delegations);
- `Web Page` publishes the dynamic homepage at the `homepage` route;
- `Data Cleanup Rules` is supplied with default retention rules: 90 days
  for version, communication, event, file and workflow, and 45 days for
  specialized comment rules.

Compatibility notes:

- the application changes global site objects (`Navbar Settings`,
  `Website Settings`);
- includes JS in every Desk session;
- curates the public workspace menu and may hide workspaces from third-party modules;
- if another application manages the same Single DocTypes or overrides
  the same Desk behavior, coordinate fixture ownership and asset loading order.

After changing workspace/feed logic, run
`bench --site your-site.local migrate`. After frontend asset changes, run
`bench build --app dinext_common` and
`bench --site your-site.local clear-cache`. After metadata changes,
export fixtures:

```bash
bench --site your-site.local export-fixtures
```

### Workflow integration references

The Workflow integration is registered through `scheduler_events.daily`, `scheduler_events.cron`, `doc_events.Workflow.validate` and `doc_events["*"]`. Cron calls `workflow_approval.notifications.dispatch_due_notifications`, `workflow_approval.deadlines.delivery.dispatch_due_deadlines` and `workflow_approval.finalization.repair_pending_finalizations`. Project's existing scoped asset is `doctype_js = {"Project": "public/js/sticky-datatable.js"}`; other form-specific hooks are listed in `hooks.py`. Workspace sidebar overrides include `get_workspace_sidebar_items`. Initial migrations include `patches/v1_0/generalize_parallel_workflow_approvals.py`, `migrate_workflow_approval_assignees_v2.py` and `cutover_parallel_workflow_approvals.py`; the full list is `dinext_common/patches.txt`. Run `clear-cache` after updates. Workspace/report definitions live in `dinext_common/dinext_common/workspace/my_approvals/` and `dinext_common/dinext_common/report/my_approvals/`, with `my_approval_history/` and `approval_monitoring/`.

## ✅ Requirements

- [Bench](https://github.com/frappe/bench) with Frappe installed.
- The `required_apps = ["erpnext"]` dependency.
- Python `>=3.10` (declared in `pyproject.toml`).
- Frappe/ERPNext versions compatible with your Dinext distribution.
- Node.js for `bench build`.
- A site where `dinext_common` can be installed.
- Enabled scheduler and workers if automatic daily cleanup
  and News Feed synchronization are needed.
- Network access from the consumer site to the publisher URL (`dinext_news_feed_url`) for
  What's New.
- For local checks: pre-commit; for table JS tests: Node.js.

For the cleanup subsystem, make sure a worker serves the `long` queue:
`Data Cleanup Daily` places all cleanup jobs in `queue="long"`.

## 🤝 Development and maintenance

Before any change, follow the mandatory OpenSpec lifecycle in
[AGENTS.md](AGENTS.md).
Local `openspec/specs` and `openspec/changes` directories are not
created in this repository.

Before committing, install and enable pre-commit:

```bash
cd apps/dinext_common
pre-commit install
```

The repository is configured with these checks:

- JSON, TOML and YAML validity;
- Python import ordering and formatting through `ruff`;
- JavaScript formatting through `prettier`;
- JavaScript linting through `eslint`;
- basic hygiene: merge conflicts, debug statements, etc.

Additional JS tests from the application root:

```bash
npm run test:dinext-table
npm run test:form-conflict-merge
```

Python tests for workspaces, the news feed, boot, chart of accounts, Fixture Analysis and `workflow_approval` live in `dinext_common/tests/`.

## 📄 Documentation

- Product and platform documentation: [docs.dinext.ru](https://docs.dinext.ru)
- Agent navigation stub: [AGENTS.md](AGENTS.md)
- Application configuration entry point: `dinext_common/hooks.py`
- Installation and post-install: `dinext_common/install.py`
- Bootinfo Desk: `dinext_common/boot.py`
- Workspace curation: `dinext_common/setup/workspace.py`
- `dinext_common/dinext_dashboard/registry.py` — `dinext_dashboard_providers`
- News Feed publisher/consumer: `dinext_common/changelog_feed.py`
- News DocType: `dinext_common/dinext_common/doctype/dinext_news_feed/`
- [Dinext Dashboard](docs/dashboard.md)
- Fixture Analysis Desk page:
  `dinext_common/dinext_common/page/fixture_analysis/`
- Backend Fixture Analysis: `dinext_common/dinext_common/fixture_analysis/`
- Cleanup DocType schema:
  `dinext_common/dinext_common/doctype/data_cleanup_rules/`
- Website theme definition:
  `dinext_common/dinext_common/website_theme/dinext_theme/`
- DinextTable: `dinext_common/public/js/table/README.md`
- Translations: `dinext_common/translations/ru.csv`
- Tests: `dinext_common/tests/`
- Parallel approval: `dinext_common/workflow_approval/`.
- Approval Desk script: `dinext_common/public/js/workflow_approval.js`.
- Approval workspace and reports: `dinext_common/dinext_common/workspace/` and `dinext_common/dinext_common/report/`.

## 📝 Changelog

A brief summary of the current repository state and recent commits. The full
log is in the specific branch's Git history.

### 2026-09-10

- The Settings Workspaces section defaults to `list_limit` 3 and `card_columns` 3; Configuration retains `card_columns` 5. Existing rows are preserved.
- The shared `dinext_common.workflow_approval` engine adds Workflow Task rounds, Workflow RPC overrides, signed email, cron notifications and finalization repair.
- My Approvals includes queue/history cards and `My Approvals`, `My Approval History`, `Approval Monitoring` reports.
- `enable_parallel_workflow_approval` is exposed through site configuration and boot; `cleanup_workflow_approval_rounds` retains terminal audit rounds according to explicit rules.
- AFL domain UX belongs to `dinext_projects`; UT orchestration belongs to `dinext_timesheets`.

### 2026-08-14

- Desk landing: ERPNext `Home` is hidden and excluded from the menu (including Workspace
  Manager); `/app/home` and `/app/workspaces/home` open `Dinext`.
- Frequent / Recent Pages use two rows of pills, with Recent at the top; Workspace
  icons come from boot, Workspace labels show only the name, and Form labels use
  `title_field` or `name`. On the `Settings` record, both checkboxes are disabled; on
  `Dinext`, they remain enabled.
- Hub Report cards link to `/app/query-report/{report name}`.
- Catalog: Project Management has no Task/Issue lists from Gantt; Scope &
  Governance is no longer registered.
- Removed the Recently Opened DocType column, the `show_recently_opened` field and
  whitelist `get_document_titles`.
- Quick Create remains buttons; section list records are compact
  rows.

### 2026-08-13

- Hub sections: `card_columns` is the maximum number of card grid columns (default
  4, or 5 for `Settings`); fewer cards produce a full-width row.
- `Dinext Workspace Settings` uses named `Dinext` and `Settings` records
  instead of a Single; shared `get_workspace_hub` and renderer in
  `public/js/workspace_hub.js`.
- Settings Hub reads the `Settings` record; domain apps can extend
  standard records without a new block.
- `configure_workspace_menu` also runs on `after_migrate`.

### 2026-08-11 — 2026-08-12

- Workspace menu: `Dinext` / `Settings` roots, hiding non-Dinext public
  workspaces, nesting Settings children, `default_workspace` for new
  users.
- Dinext Hub and Settings Hub: bilingual Custom HTML Blocks and configurable
  cards through `Dinext Workspace Settings`.
- Sidebar UI: left padding for the main Workspaces column when the rail is collapsed.
- Dinext News Feed: publisher DocType + guest API, consumer sync What's New,
  disabling the built-in Frappe changelog fetch.
- Domain apps: idempotent card registration through `register_hub_items` /
  `register_hub_sections` / `register_hub_doctype_items`.
- Settings Hub: `Website` under Settings and a Configuration section.
- Compact Hub lists: personal quick-create / assigned / liked / attention
  lists by section, with a limit.

## 🗂️ Repository structure

```text
dinext_common/
├── AGENTS.md                         # Navigation stub → central dinext-docs
├── README.md                         # English documentation; full Russian version in README.ru.md
├── license.txt                       # GPL-3 license
├── pyproject.toml                    # Package metadata, Python and Ruff
├── package.json                      # JavaScript test scripts
├── .pre-commit-config.yaml           # Local checks
├── openspec/config.yaml              # Pointer to the dinext-docs Store
├── scripts/                          # Form Conflict Merge scenarios
└── dinext_common/
    ├── hooks.py                      # App configuration, fixtures, Desk hooks
    ├── install.py                    # after_install
    ├── boot.py                       # Desk bootinfo
    ├── changelog_feed.py             # News Feed publisher/consumer
    ├── workflow_approval/            # Engine, API, notifications, retention
    ├── dinext_dashboard/             # Layouts, catalog, providers and migrations
    ├── fixture_analysis_api.py       # Whitelisted API Fixture Analysis
    ├── modules.txt                   # Desk module names
    ├── dinext_portal/                # Organization chart Page and settings
    ├── portal/                       # Shared portal APIs and organization chart logic
    ├── patches.txt                   # Migration patch list
    ├── patches/                      # Workspace settings and Workflow approval
    ├── fixtures/                     # Exported Frappe metadata
    ├── translations/ru.csv           # Russian translations
    ├── public/css/                   # Shared styles, sidebar and AG Grid
    ├── public/js/                    # Desk JS, dashboards, tables, FCM and charts
    ├── public/scss/                  # Dashboard styles
    ├── public/images/                # Dinext branding
    ├── setup/                        # Workspace menu, CoA
    ├── tests/                        # Python tests
    └── dinext_common/
        ├── doctype/                  # Settings, News Feed, cleanup, Workflow Task
        ├── fixture_analysis/         # Fixture discovery and diff
        ├── page/fixture_analysis/    # Desk Page
        ├── report/                   # My Approvals, history, monitoring
        ├── workspace/                # Dinext, Settings and My Approvals
        └── website_theme/            # Dinext Theme
```

Main components:

- `dinext_common/hooks.py` — application metadata, fixture exports, Desk
  hooks, install/migrate, news feed, Project JS, branding paths.
- `dinext_common/install.py` — post-install: news feed + configure workspace
  menu.
- `dinext_common/setup/workspace.py` — Workspace menu, dashboard flags and navigation defaults.
- `dinext_common/setup/company.py` and `chart_of_accounts.py` — Dinext CoA template.
- `dinext_common/dinext_dashboard/` — API, Workspace, catalog.
- `dinext_common/public/js/dashboard/` — GridStack, Desk.
- `dinext_common/public/js/table/` — DinextTable core.
- `dinext_common/public/js/form_conflict_merge/` — form conflict merging.
- `openspec/config.yaml` — Store pointer; does not duplicate specs/changes.
- `dinext_common/workflow_approval/` owns the engine, API, permissions, notifications, signed links, retention and migration.
- `dinext_common/public/js/workflow_approval.js` provides the shared approval Desk gate.
- `openspec/config.yaml` points to the central Store; specs/changes are not duplicated here.

Generated `public/dist/` assets are not included in the current structure description.

## 🔗 Interaction diagram

Bench loads `hooks.py`. Fixtures form site metadata; `after_install` and `after_migrate` configure the workspace menu and News Feed. Domain applications register cards in named settings records. The hub renderer adds page lists from boot and session route history. When `enable_parallel_workflow_approval` is enabled, Desk and Workflow RPCs use `dinext_common.workflow_approval`.

### Installation and migration

```mermaid
flowchart LR
  getApp["bench get-app"] --> installApp["bench install-app dinext_common"]
  installApp --> migrate["bench migrate"]
  migrate --> fixtures["Loading fixtures"]
  fixtures --> website["Website Settings"]
  fixtures --> navbar["Navbar Settings"]
  fixtures --> homepage["Web Page"]
  migrate --> dashboard["Dinext Dashboard"]
  fixtures --> cleanupRules["Data Cleanup Rules"]
  fixtures --> serverScripts["Server Scripts"]
  installApp --> afterInstall["after_install"]
  afterInstall --> workspaceMenu["configure_workspace_menu"]
  afterInstall --> newsSetup["setup_dinext_news_feed"]
  migrate --> afterMigrate["after_migrate"]
  afterMigrate --> newsSetup
  afterMigrate --> workspaceMenu
  migrate --> build["bench build"]
  build --> assets["Desk and website assets ready"]
```

### Dinext Dashboard

```mermaid
flowchart LR
  install["after_install / after_migrate"] --> configure["configure_workspace_menu"]
  configure --> workspace["Workspace"]
  domainApps["dinext_dashboard_providers"] --> api["dinext_dashboard.api.get_dashboard"]
  workspace --> api
  presets["Layouts and presets"] --> api
  api --> cards["Permission-filtered cards and lists"]
  cards --> desk["Dinext Dashboard"]
  history["Desk history"] --> api
```

### Dinext News Feed

```mermaid
flowchart LR
  publisher["Dinext News Feed DocType"] --> guestApi["get_published_feed"]
  guestApi --> fetch["consumer get_feed / sync"]
  fetch --> changelog["local Changelog Feed"]
  changelog --> desk["Desk Whats New"]
  installMigrate["install / migrate / daily"] --> sync["sync_dinext_news_feed"]
  sync --> fetch
```

### Fixture Analysis

```mermaid
flowchart LR
  user["Open /app/fixture-analysis"] --> overview["get_fixture_analysis_overview"]
  overview --> discover["Discover applications and fixture records"]
  discover --> compare["Compare fixture JSON and database"]
  compare --> summary["App / DocType / record counts"]
  user --> records["Select DocType and filters"]
  records --> detail["get_fixture_analysis_record_detail"]
  detail --> fieldDiff["Field and text diff"]
  detail --> openForm["Open in System if record is in database"]
```

### Parallel approval

```mermaid
flowchart LR
  sourceDoc[Source document] --> lifecycle[lifecycle hooks]
  lifecycle --> engine[workflow_approval.engine]
  deskJs[workflow_approval.js] --> applyRpc[apply_workflow / vote]
  applyRpc --> engine
  engine --> tasks[Workflow Task rounds]
  tasks --> desk[Workspace My Approvals]
  engine --> mail[Workflow Action email]
  domainHooks[workflow_approval_* hooks] --> engine
  dailyCleanup[Data Cleanup Daily] --> workflowWorker[Data Cleanup Workflow]
  workflowWorker --> retention[cleanup_workflow_approval_rounds]
  retention --> tasks
```

Source documents and Desk actions create or close `Workflow Task` rounds. The workspace and reports read the queue through the API. Domain applications add locking, pending-approver and digest adapters through hooks. Retention removes only terminal rounds permitted by `Workflow Cleanup Rule`.

### Daily cleanup

```mermaid
flowchart LR
  scheduler["Daily scheduler"] --> dailyScript["Data Cleanup Daily"]
  dailyScript --> rulesDoc["Read Data Cleanup Rules"]
  rulesDoc --> versionJob["Queue: version cleanup"]
  rulesDoc --> commentJob["Queue: comment cleanup"]
  rulesDoc --> fileJob["Queue: file cleanup"]
  rulesDoc --> communicationJob["Queue: communication cleanup"]
  rulesDoc --> eventJob["Queue: event cleanup"]
  rulesDoc --> workflowJob["Queue: workflow cleanup"]
  versionJob --> longQueue["Long queue worker"]
  commentJob --> longQueue
  fileJob --> longQueue
  communicationJob --> longQueue
  eventJob --> longQueue
  workflowJob --> longQueue
  longQueue --> dataStore["Batch deletion of old records"]
```

## 📜 License

GNU GPL v3. See [license.txt](license.txt) for the license text.

## Document checklists

A fresh installation enables **Task** in **Checklist Settings**. A System Manager can enable other document types. Upgrades preserve the existing selection. Disabling a type prevents new checklists while retaining existing lists and their history, subject to document permissions.

On a saved document, open the form menu and choose **Add Checklist**. Name the list and enter its items or copy them from an active **Checklist Template**. A document can have several lists with distinct names. The **Checklists** tab appears on records with lists and shows one overall status and progress bar, with items grouped by list.

Edit items and mark them complete in the table, then save the document. Completed items are struck through. **Checklist History** in the form menu shows who checked or unchecked an item and when. Deleting a list keeps its recorded completion events.

Viewing requires **Read** permission on the document. Submitted documents require **Write** and **Submit** permissions, and edits are limited to fields that allow updates after submission. Cancelled documents are read-only. In read-only mode, the checkboxes are disabled and edit actions are hidden. Progress counts items across all lists.

A template with no applicable document types can be used on any enabled type. System Managers and users with **Checklist Template Manager** maintain templates. Applying a template copies its items, so later template edits affect future lists. Use **Customize Form** on **Document Checklist Item** to define additional fields and their visibility, permissions and behavior after submission.

[Dinext Kanban](https://github.com/Dinext-pro/dinext_kanban) and [Dinext DMS](https://github.com/Dinext-pro/dinext-dms) use the same checklist data and permission checks in their cards.
