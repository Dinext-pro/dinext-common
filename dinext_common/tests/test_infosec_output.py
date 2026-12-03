# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from werkzeug.wrappers import Response


class TestAuditOutput(TestCase):
	def test_classifies_native_print_and_export(self):
		from dinext_common.infosec.output_events import output_target

		self.assertEqual(
			output_target("/printview", {"doctype": "Issue", "name": "CASE-1"}),
			("Issue", "CASE-1", "print", "HTML"),
		)
		self.assertEqual(
			output_target("/api/method/frappe.utils.print_format.download_pdf", {"doctype": "Issue", "name": "CASE-1"}),
			("Issue", "CASE-1", "download", "PDF"),
		)
		self.assertEqual(
			output_target("/api/method/frappe.desk.query_report.export_query", {"report_name": "A Report", "file_format_type": "CSV"}),
			("Report", "A Report", "export", "CSV"),
		)
		self.assertIsNone(output_target("/api/method/ping", {}))

	def test_generated_and_delivered_share_the_returned_operation_id(self):
		from dinext_common.infosec import output_events

		target = ("Issue", "CASE-1", "download", "PDF")
		response = Response("synthetic bytes", status=200, content_type="application/pdf")
		delivery = Mock(event_id="ref-001")
		with (
			patch.object(output_events, "make_event", side_effect=[delivery, Mock()]) as event,
			patch.object(output_events, "record_observation", return_value=delivery.event_id) as record,
		):
			output_events.record_output(target, response)
		self.assertEqual(response.headers["X-Dinext-Audit-Operation"], "ref-001")
		self.assertEqual(event.call_args_list[0].args[:2], ("output.delivered", "success"))
		self.assertEqual(event.call_args_list[1].kwargs["details"]["operation_id"], "ref-001")
		self.assertEqual(record.call_count, 2)

	def test_background_acceptance_is_not_output_delivery(self):
		from dinext_common.infosec import output_events

		response = Response('{"message":"enqueued"}', status=200, content_type="application/json")
		with patch.object(output_events, "record_observation") as record:
			output_events.record_output(("Report", "A Report", "export", "CSV"), response)
		self.assertNotIn("X-Dinext-Audit-Operation", response.headers)
		record.assert_not_called()

	def test_external_receipt_uses_committed_reference_and_inherits_origin(self):
		from dinext_common.infosec.external_events import confirmation_fields

		delivery = {"kind": "output.delivered", "outcome": "success", "actor": "viewer",
			"target_type": "Issue", "target_name": "CASE-1", "session_id": "safe-session",
			"details": {"operation": "download", "format": "PDF"}}
		correlation = confirmation_fields("output.written", delivery)
		self.assertEqual(
			correlation,
			{"actor": "viewer", "target_type": "Issue", "target_name": "CASE-1",
			 "session_id": "safe-session"},
		)
		for event in (None, {**delivery, "kind": "output.generated"}, {**delivery, "outcome": "failure"}):
			with self.subTest(event=event):
				self.assertIsNone(confirmation_fields("output.written", event))

	def test_native_pdf_job_registers_generated_file_in_the_job_transaction(self):
		from dinext_common.infosec import output_events

		task_id = "a123bcde-0123-4567-89ab-0123456789ab"
		file = SimpleNamespace(name="synthetic-file", file_name=task_id + ".pdf", is_private=True)
		job = SimpleNamespace(method="frappe.utils.print_format._download_multi_pdf",
			kwargs={"doctype": "Issue", "name": '["TEST-1"]', "task_id": task_id})
		with (
			patch.object(output_events.frappe, "local", SimpleNamespace(job=job)),
			patch.object(output_events, "is_enabled", return_value=True),
			patch.object(output_events, "make_event") as event,
			patch.object(output_events, "record_change") as record,
		):
			output_events.capture_generated_file(file)
		self.assertEqual(event.call_args.args[:2], ("output.generated", "success"))
		self.assertEqual(event.call_args.kwargs["target_name"], "TEST-1")
		self.assertEqual(event.call_args.kwargs["details"]["operation_id"], task_id)
		record.assert_called_once_with(event.return_value)
