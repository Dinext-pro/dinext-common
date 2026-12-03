{% include "dinext_common/public/js/infosec_audit_controls.js" %}

frappe.query_reports["Application Audit Journal"] = dinext_common.infosec_ui.journal("Application Audit Journal", "application");
