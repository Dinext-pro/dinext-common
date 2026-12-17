frappe.views.calendar["Corporate News"] = {
	field_map: { id: "name", start: "published_on", end: "publish_until", title: "headline" },
	get_events_method: "dinext_common.portal.news_reports.calendar_events",
	options: { selectable: false, editable: false },
};
