# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime


class PublicationSettings(Document):
	def validate(self):
		states = [state for state in (self.draft_state, self.review_state, self.revision_state) if state]
		if len(set(states)) != len(states):
			frappe.throw(_("Select different workflow states for the editorial queues."))
		previous = self.get_doc_before_save()
		self.recording_since = None
		if self.record_openings:
			self.recording_since = (
				previous.recording_since if previous and previous.record_openings else now_datetime()
			)
