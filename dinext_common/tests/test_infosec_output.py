# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe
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
		self.assertEqual(
			output_target("/api/method/frappe.utils.print_format.report_to_pdf", {"report_name": "Unverified Report"}),
			("HTML Render", None, "download", "PDF"),
		)

	def test_report_pdf_requires_native_report_permission_before_rendering(self):
		from dinext_common.infosec import output_events, report_access

		legacy = ("HTML Render", None, "download", "PDF")
		local = SimpleNamespace(infosec_output_target=legacy, flags=SimpleNamespace(in_test=False))
		with (
			patch.object(frappe, "local", local),
			patch.object(report_access, "_protected_report", return_value=None),
			patch("frappe.desk.query_report.get_report_doc", return_value=frappe._dict(name="Allowed Report")) as permission,
			patch("frappe.utils.print_format.report_to_pdf") as native,
		):
			permission.side_effect = frappe.PermissionError
			with self.assertRaises(frappe.PermissionError):
				output_events.report_to_pdf("synthetic HTML", report_name="Denied Report")
			self.assertEqual(local.infosec_output_target, legacy)
			native.assert_not_called()

			permission.side_effect = None
			output_events.report_to_pdf("synthetic HTML", orientation="Portrait", report_name="Allowed Report")
			self.assertEqual(local.infosec_output_target, ("Report", "Allowed Report", "download", "PDF"))
			permission.assert_called_with("Allowed Report")
			native.assert_called_once_with("synthetic HTML", "Portrait")

	def test_audit_error_suppresses_successful_pdf_and_forces_already_scoped_recording(self):
		from dinext_common.infosec import output_events

		response = Response("synthetic PDF", status=200, content_type="application/pdf")
		response.headers["Content-Disposition"] = 'attachment; filename="synthetic.pdf"'
		with (
			patch.object(output_events, "make_event", return_value=Mock(event_id="ref-001")),
			patch.object(output_events, "record_observation", side_effect=ConnectionError) as record,
		):
			output_events.record_output(("Report", "Allowed Report", "download", "PDF"), response)
		self.assertEqual(response.status_code, 503)
		self.assertNotIn("Content-Disposition", response.headers)
		self.assertNotIn(b"synthetic PDF", response.data)
		self.assertTrue(record.call_args.kwargs["force"])

	def test_native_multi_pdf_records_the_actual_per_item_outcomes(self):
		from dinext_common.infosec import output_events

		local = SimpleNamespace(
			response=frappe._dict(), session=SimpleNamespace(sid="synthetic-session"),
			flags=SimpleNamespace(in_test=False),
			infosec_output_target=("Issue", None, "download", "PDF"),
		)

		def print_document(doctype, name, *args, output, **kwargs):
			if name == "DENIED":
				raise frappe.PermissionError
			output.add_blank_page(width=10, height=10)
			if name == "FAILED":
				raise ValueError
			return output

		with (
			patch.object(frappe, "local", local),
			patch.object(frappe, "get_print", side_effect=print_document),
			patch.object(output_events, "_audit_enabled", return_value=True),
			patch.object(output_events, "session_reference", return_value="safe-session"),
			patch.object(output_events, "make_event", side_effect=lambda *args, **kwargs: Mock(event_id="ref-001")) as event,
			patch.object(output_events, "record_observation") as record,
		):
			output_events.download_multi_pdf("Issue", '["OK", "DENIED", "FAILED"]')
			response = Response(local.response.filecontent, status=200, content_type="application/pdf")
			output_events.after_request(None, response)
		items = [call for call in event.call_args_list if call.kwargs["target_type"] == "Issue"]
		self.assertEqual([(call.kwargs["target_name"], call.args[1]) for call in items], [
			("OK", "success"), ("DENIED", "denied"), ("FAILED", "failure"),
		])
		batch_id = items[0].kwargs["details"]["operation_id"]
		self.assertEqual({call.kwargs["details"]["operation_id"] for call in event.call_args_list}, {batch_id})
		self.assertEqual({call.kwargs["session_id"] for call in items}, {"safe-session"})
		self.assertEqual([call.kwargs["details"]["count"] for call in items], [1, 0, 1])
		self.assertTrue(all(call.kwargs["force"] for call in record.call_args_list))
		self.assertEqual(response.headers["X-Dinext-Audit-Operation"], "ref-001")

	def test_native_queued_pdf_preserves_task_and_hashed_session(self):
		from dinext_common.infosec import output_events

		local = SimpleNamespace(
			response=frappe._dict(), session=SimpleNamespace(sid="synthetic-session"), flags=SimpleNamespace(in_test=False),
		)
		with (
			patch.object(frappe, "local", local),
			patch.object(frappe, "enqueue") as enqueue,
			patch.object(output_events, "_audit_enabled", return_value=True),
			patch.object(output_events, "session_reference", return_value="safe-session") as reference,
		):
			result = output_events.download_multi_pdf_async({"Issue": [str(index) for index in range(21)]}, "Synthetic")
		reference.assert_called_once_with("synthetic-session")
		self.assertEqual(local.response.http_status_code, 201)
		self.assertEqual(enqueue.call_args.kwargs["queue"], "long")
		self.assertEqual(enqueue.call_args.kwargs["task_id"], result["task_id"])
		self.assertEqual(enqueue.call_args.kwargs["audit_session"], "safe-session")
		self.assertNotIn("synthetic-session", str(enqueue.call_args))

	def test_native_queued_pdf_commits_items_with_its_private_file(self):
		from dinext_common.infosec import output_events

		task_id = "a123bcde-0123-4567-89ab-0123456789ab"
		file = SimpleNamespace(
			name="synthetic-file", is_private=True, file_name=f"Issue_{task_id}.pdf", unique_url="synthetic-url",
		)
		file.save = lambda: output_events.capture_generated_file(file)
		local = SimpleNamespace(session=SimpleNamespace(user="viewer"))

		def print_document(doctype, name, *args, output, **kwargs):
			if name == "DENIED":
				raise frappe.PermissionError
			output.add_blank_page(width=10, height=10)
			return output

		with (
			patch.object(frappe, "local", local),
			patch.object(frappe, "session", local.session),
			patch.object(frappe, "get_print", side_effect=print_document),
			patch.object(frappe, "publish_progress"),
			patch.object(frappe, "publish_realtime") as notify,
			patch.object(frappe, "get_doc", return_value=file),
			patch.object(output_events.print_format, "_", side_effect=lambda text: text),
			patch.object(output_events, "make_event") as event,
			patch.object(output_events, "record_change") as record,
		):
			output_events.run_queued_pdf_batch(
				doctype="Issue", name='["OK", "DENIED"]', task_id=task_id, audit_session="safe-session",
			)
		self.assertIsNone(local.infosec_pdf_render)
		self.assertEqual([(call.kwargs["target_name"], call.args[1]) for call in event.call_args_list], [
			("OK", "success"), ("DENIED", "denied"), (task_id, "success"),
		])
		self.assertEqual({call.kwargs["session_id"] for call in event.call_args_list}, {"safe-session"})
		self.assertEqual({call.kwargs["details"]["operation_id"] for call in event.call_args_list}, {task_id})
		self.assertTrue(all(call.kwargs["force"] for call in record.call_args_list))
		notify.assert_called_with(f"task_complete:{task_id}", message={"file_url": file.unique_url}, user="viewer")

	def test_native_queued_download_finds_audited_file_even_when_frappe_reuses_blob(self):
		from dinext_common.infosec import output_events

		path = "/private/files/existing-blob.pdf"
		local = SimpleNamespace(request=SimpleNamespace(method="GET", path=path))
		file_name = "Issue_a123bcde-0123-4567-89ab-0123456789ab.pdf"
		file_lookup = Mock(return_value=file_name)
		with (
			patch.object(frappe, "local", local),
			patch.object(frappe, "form_dict", {"fid": "queued-file"}),
			patch.object(frappe, "db", SimpleNamespace(get_value=file_lookup)),
			patch.object(output_events, "is_enabled", return_value=True),
			patch.object(output_events, "get_event") as lookup,
		):
			output_events.capture_request()
		file_lookup.assert_called_once_with("File", {"name": "queued-file", "file_url": path}, "file_name")
		lookup.assert_called_once_with(output_events.digest(["system", output_events._pdf_file_key("queued-file")]))
		self.assertEqual(local.infosec_pdf_file, lookup.return_value)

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
		record.assert_called_once_with(event.return_value, force=True)
