// Desk asks for a saved-view picker even when the user opened the built-in calendar.
// Leave the HRMS calendar and all other document types on their standard paths.
(() => {
	const selector = frappe.views.ListViewSelect?.prototype;
	if (!selector?.get_calendars || selector.get_calendars.dinextLeave || frappe.model.can_read("Calendar View")) return;
	const getCalendars = selector.get_calendars;
	selector.get_calendars = function (...args) {
		if (this.doctype === "Leave Application" && !frappe.model.can_read("Calendar View")) {
			return Promise.resolve();
		}
		return getCalendars.apply(this, args);
	};
	selector.get_calendars.dinextLeave = true;
})();
