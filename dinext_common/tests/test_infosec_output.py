# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt

from contextlib import ExitStack
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe
from werkzeug.wrappers import Response


class TestAuditOutput(TestCase):
	def _capture_export(self, command, params):
		from dinext_common.infosec import output_events

		request = SimpleNamespace(method="POST", path=f"/api/method/{command}")
		request_state = dict(
			request=request, form_dict=frappe._dict(params), response=frappe._dict(),
			session=frappe._dict(user="synthetic-auditor@example.invalid", sid="Guest"),
			conf=frappe._dict(encryption_key="synthetic-site-key"), site="synthetic.localhost",
			flags=frappe._dict(), lang="en", infosec_output_target=None, infosec_export=None,
		)
		stack = ExitStack()
		self.addCleanup(stack.close)
		for attribute, value in request_state.items():
			stack.enter_context(patch.object(
				frappe.local, attribute, value, create=not hasattr(frappe.local, attribute),
			))
		stack.enter_context(patch.object(output_events, "is_enabled", return_value=True))
		stack.enter_context(patch("frappe.translate.get_all_translations", return_value={}))
		events = []
		stack.enter_context(patch.object(
			output_events, "make_event", side_effect=lambda *args, **kwargs: SimpleNamespace(
				event_id="synthetic-export-id", outcome=args[1], **kwargs,
			),
		))
		stack.enter_context(patch.object(
			output_events, "record_observation", side_effect=lambda event, **_: events.append(event),
		))
		output_events.capture_request()
		return frappe.local, events

	def _export_query_report(self, visible_idx, *, file_format="CSV", include_filters=0):
		from frappe.desk import query_report
		from frappe.utils.response import build_response

		from dinext_common.infosec import output_events

		command = "frappe.desk.query_report.export_query"
		local, events = self._capture_export(command, {
			"report_name": "Synthetic Report", "file_format_type": file_format,
			"filters": '{"name":"synthetic-private-filter"}',
			"applied_filters": '{"Name":"synthetic-private-filter"}',
			"include_filters": include_filters, "visible_idx": visible_idx,
		})
		report = frappe._dict(
			report_type="Script Report", name="Synthetic Report", ref_doctype="Issue",
			is_permitted=lambda: True, filters=[],
		)
		rows = [{"name": "excluded"}, {"name": "included"}, {"name": "excluded too"}]
		with (
			patch.object(frappe, "get_cached_value", return_value="Issue"),
			patch.object(frappe, "get_doc", return_value=report),
			patch.object(frappe, "has_permission", return_value=True),
			patch.object(frappe, "get_system_settings", side_effect={"date_format": "yyyy-mm-dd", "time_format": "HH:mm:ss"}.get),
			patch.object(frappe.permissions, "can_export", return_value=True),
			patch.object(query_report, "add_data_to_monitor"),
			patch.object(query_report, "generate_report_result", return_value={
				"columns": [{"fieldname": "name", "label": "Name"}], "result": rows,
			}) as generate,
		):
			query_report.export_query()
			response = build_response("json")
			output_events.after_request(local.request, response)
		generate.assert_called_once()
		self.assertEqual(response.status_code, 200)
		self.assertEqual(len(events), 2)
		return events

	def test_native_query_export_counts_visible_rows_and_keeps_selection_opaque(self):
		events = self._export_query_report("[1]", file_format="Excel", include_filters=1)
		export = getattr(events[0], "context", {}).get("export", {})
		self.assertEqual(set(export), {"report_type", "format", "row_count", "selection_id"})
		self.assertEqual((export["report_type"], export["format"], export["row_count"]), (
			"script_report", "XLSX", 1,
		))
		self.assertRegex(export["selection_id"], r"^[0-9a-f]{64}$")
		self.assertEqual(events[1].context["export"], export)
		self.assertNotIn("synthetic-private-filter", repr(events))

	def test_native_query_export_selection_follows_the_effective_row_mask(self):
		exports = {
			mask: self._export_query_report(mask)[0].context["export"]
			for mask in ("[1]", "[1,1,1]", "[]", "[0,2]", "[2,0,99,99]")
		}
		self.assertEqual([item["row_count"] for item in exports.values()], [1, 3, 3, 2, 2])
		self.assertNotEqual(exports["[1]"]["selection_id"], exports["[1,1,1]"]["selection_id"])
		self.assertEqual(exports["[1,1,1]"]["selection_id"], exports["[]"]["selection_id"])
		self.assertEqual(exports["[0,2]"]["selection_id"], exports["[2,0,99,99]"]["selection_id"])

	def test_denied_native_builder_export_only_records_known_metadata(self):
		from frappe.desk import reportview

		from dinext_common.infosec import output_events

		local, events = self._capture_export("frappe.desk.reportview.export_query", {
			"doctype": "Issue", "file_format_type": "CSV",
			"filters": {"name": "synthetic-private-filter"},
		})
		with (
			patch.object(reportview, "get_form_params", side_effect=frappe.PermissionError),
			self.assertRaises(frappe.PermissionError),
		):
			reportview.export_query()
		output_events.after_request(local.request, Response(status=403))
		self.assertEqual(len(events), 1)
		self.assertEqual(events[0].outcome, "denied")
		self.assertEqual(getattr(events[0], "context", {}).get("export"), {
			"report_type": "report_builder", "format": "CSV",
		})

	def test_native_builder_export_counts_an_empty_table_without_its_header(self):
		from frappe.desk import reportview
		from frappe.utils.response import build_response

		from dinext_common.infosec import output_events

		local, events = self._capture_export("frappe.desk.reportview.export_query", {
			"doctype": "Issue", "file_format_type": "CSV", "fields": ["name"], "add_totals_row": "1",
		})
		query = SimpleNamespace(fields=["name", "owner"], execute=Mock(return_value=[]))
		with (
			patch.object(reportview, "get_form_params", side_effect=lambda: frappe.form_dict.copy()),
			patch.object(reportview, "make_access_log"),
			patch.object(reportview, "DatabaseQuery", return_value=query),
			patch.object(frappe.permissions, "can_export", return_value=True),
			patch.object(frappe, "get_meta", return_value=frappe._dict(get_field=lambda _: None)),
		):
			reportview.export_query()
			output_events.after_request(local.request, build_response("json"))
		query.execute.assert_called_once()
		self.assertEqual(len(events), 2)
		export = getattr(events[0], "context", {}).get("export", {})
		self.assertEqual((export.get("report_type"), export.get("format"), export.get("row_count")), (
			"report_builder", "CSV", 0,
		))
		self.assertRegex(export["selection_id"], r"^[0-9a-f]{64}$")

	def test_native_data_export_counts_rows_after_record_selection(self):
		from frappe.core.doctype.data_export import exporter
		from frappe.utils.response import build_response

		from dinext_common.infosec import output_events

		with patch.object(frappe, "get_list", return_value=[
			frappe._dict(name="selected"), frappe._dict(name="filtered-out"),
		]) as get_list:
			local, events = self._capture_export("frappe.core.doctype.data_export.exporter.export_data", {
				"doctype": ["Issue", {"op": "=", "name": ["selected"]}], "file_type": "CSV",
				"export_without_column_meta": True, "with_data": True, "all_doctypes": False,
			})
			with (
				patch.object(exporter, "make_access_log"),
				patch.object(frappe.permissions, "can_export", return_value=True),
				patch.object(frappe, "get_meta", return_value=frappe._dict(get_field=lambda _: None)),
				patch.object(frappe.local, "db", SimpleNamespace(
					get_table_columns_description=lambda _: [], get_table_columns=lambda _: ["name"],
				), create=not hasattr(frappe.local, "db")),
			):
				exporter.export_data(**local.form_dict)
				output_events.after_request(local.request, build_response("json"))
		get_list.assert_called_once()
		self.assertEqual(len(events), 2)
		export = getattr(events[0], "context", {}).get("export", {})
		self.assertEqual((export.get("report_type"), export.get("format"), export.get("row_count")), (
			"data_export", "CSV", 1,
		))
		self.assertRegex(export["selection_id"], r"^[0-9a-f]{64}$")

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

	def test_private_pdf_inherits_only_the_stored_target(self):
		from dinext_common.infosec import identity, output_events

		historical_id = "11111111-1111-4111-8111-111111111111"
		context = {"target_kind": "document", "target_id": historical_id, "result_code": "success"}
		for version, stored, expected in ((2, context, 200), (1, None, 503), (2, None, 503)):
			with self.subTest(version=version, context=stored):
				generated = SimpleNamespace(
					target_type="Issue", target_name="ISSUE-1", schema_version=version, context=stored,
					details={"operation": "download", "format": "PDF", "operation_id": "print-batch"},
				)
				local = SimpleNamespace(infosec_pdf_file=generated)
				response = Response("synthetic PDF", content_type="application/pdf")
				with (
					patch.object(frappe, "local", local),
					patch.object(identity, "_use_registry", side_effect=AssertionError("Target lookup for stored PDF")),
					patch.object(output_events, "record_observation") as record,
				):
					output_events.after_request(None, response)
				self.assertEqual(response.status_code, expected)
				if expected == 200:
					event = record.call_args.args[0]
					self.assertEqual(event.context["target_kind"], "document")
					self.assertEqual(event.context["target_id"], historical_id)
				else:
					record.assert_not_called()

	def test_native_print_uses_the_document_incarnation_at_render_start(self):
		from dinext_common.infosec import identity, output_events

		original_creation = "2026-01-01 10:01:02.123456"
		replacement_creation = "2026-01-01 10:01:03.123456"
		target_id = "11111111-1111-4111-8111-111111111111"
		paths = {
			"/printview": "text/html",
			"/api/method/frappe.utils.print_format.download_pdf": "application/pdf",
		}
		for path, mimetype in paths.items():
			for final_creation in (original_creation, replacement_creation):
				with self.subTest(path=path, final_creation=final_creation):
					request = SimpleNamespace(method="GET", path=path, environ={}, headers={})
					db = SimpleNamespace(
						get_value=lambda *_args, **_kwargs: original_creation,
						savepoint=lambda _: None, release_savepoint=lambda _: None, rollback=lambda **_: None,
					)
					local = SimpleNamespace(request=request, db=db, session=frappe._dict(user="Guest", sid="Guest"))
					response = Response("synthetic output", content_type=mimetype)
					with (
						patch.object(frappe, "local", local),
						patch.object(frappe, "db", db),
						patch.object(frappe, "form_dict", frappe._dict(doctype="Issue", name="ISSUE-1")),
						patch.object(output_events, "is_enabled", return_value=True),
						patch.object(output_events, "record_observation") as record,
						patch.object(identity, "_use_registry", side_effect=lambda resolve, **_: resolve()),
						patch.object(identity, "_namespace", return_value="synthetic-issue"),
						patch.object(identity, "_resolve", return_value=target_id),
						patch.object(identity, "_row", side_effect=[
							frappe._dict(name="Issue", issingle=0, is_virtual=0),
							frappe._dict(name="ISSUE-1", creation=final_creation),
						] * 2),
					):
						output_events.capture_request()
						output_events.after_request(request, response)
					self.assertEqual(response.status_code, 200)
					self.assertEqual(len(record.call_args_list), 2)
					for call in record.call_args_list:
						context = call.args[0].context
						self.assertEqual(context["target_kind"], "document")
						self.assertEqual(context.get("target_id"), target_id if final_creation == original_creation else None)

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
			"details": {"operation": "download", "format": "PDF"},
			"schema_version": 2, "context": {"result_code": "success"}}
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
