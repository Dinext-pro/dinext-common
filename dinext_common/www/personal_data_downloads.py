import frappe

from dinext_common.infosec.privacy_export import recent_requests

no_cache = 1
sitemap = 0


def get_context(context):
	context.no_cache = 1
	frappe.local.audit_private_response = True
	context.export_requests = recent_requests()
