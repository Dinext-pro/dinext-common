from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from dinext_common.workflow_approval import engine
from dinext_common.workflow_approval.scenarios import service


class TestWorkflowCascadeStateEntries(TestCase):
	def test_nested_failure_excludes_its_state_from_the_current_cascade(self):
		source = frappe._dict(doctype="Example", name="synthetic", creation="2026-12-10 00:00:00",
			state="Checking")
		process = frappe._dict(name="synthetic-process", source_key=service.source_key(source), workflow="example")
		workflow = frappe._dict(workflow_state_field="state",
			transitions=[{"state": state} for state in ("Checking", "Reviewed")])
		db = Mock()
		for attr in ("before_commit", "after_commit", "before_rollback", "after_rollback"):
			getattr(db, attr)._functions = []

		local = SimpleNamespace(site="cascade-test", message_log=[], _realtime_log=[])
		with (
			patch.object(frappe, "local", local),
			patch.object(frappe, "flags", frappe._dict()),
			patch.object(frappe, "db", db),
			patch.object(frappe, "get_doc", return_value=workflow),
			patch.object(service, "is_ready", return_value=True),
			patch.object(service, "active_process", return_value=process),
		):
			service.start_cascade(source, manual=True)
			service.finish_transition(source)
			self.assertEqual(service.cascade_entered_states(source.doctype, source.name), {"Checking"})
			service.start_cascade(source)
			with self.assertRaises(RuntimeError), engine._atomic_workflow_attempt(rollback_on=(RuntimeError,)):
				source.state = "Reviewed"
				service.finish_transition(source)
				self.assertEqual(service.cascade_entered_states(source.doctype, source.name), {"Checking", "Reviewed"})
				raise RuntimeError("Later validation rejected the transition")

			self.assertEqual(service.cascade_entered_states(source.doctype, source.name), {"Checking"})
			self.assertEqual(service.cascade_entered_states(source.doctype, "another-source"), set())
			service.start_cascade(source, manual=True)
			self.assertEqual(service.cascade_entered_states(source.doctype, source.name), set())
