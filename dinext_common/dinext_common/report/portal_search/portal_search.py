import frappe
from frappe import _

from dinext_common.portal import search


def execute(filters=None):
	filters = frappe._dict(filters or {})
	columns = [
		{"label": _("Title"), "fieldname": "title", "fieldtype": "Data", "width": 300},
		{"label": _("Source"), "fieldname": "source", "fieldtype": "Data", "width": 155},
		{"label": _("Excerpt"), "fieldname": "summary", "fieldtype": "Data", "width": 380},
		{"label": _("Date"), "fieldname": "date", "fieldtype": "Date", "width": 105},
	]
	return columns, search.search(filters.query, filters.source, filters.from_date, filters.to_date)
