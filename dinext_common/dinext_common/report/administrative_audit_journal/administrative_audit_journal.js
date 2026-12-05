{% include "dinext_common/public/js/infosec_audit_controls.js" %}

frappe.query_reports["Administrative Audit Journal"] = dinext_common.infosec_ui.journal("Administrative Audit Journal", "administrative");
