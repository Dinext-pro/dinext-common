from contextlib import nullcontext
from unittest import TestCase
from unittest.mock import Mock, call, patch

import frappe

from dinext_common.portal import staff_records as staff
from dinext_common.portal import staff_migration
from dinext_common.portal.staff_migration import _retarget_dashboard


class TestStandardStaffRecords(TestCase):
	def setUp(self):
		self.config = {
			"roles": {
				"leave": [
					{"role": "Fixture HR", "read": 1, "write": 1, "submit": 1},
					{"role": "Fixture Lead", "read": 1, "write": 1, "create": 1, "if_owner": 1},
				],
				"directory": [{"role": "Fixture Staff", "read": 1, "print": 1}],
				"certificate": [{"role": "Fixture Staff", "read": 1, "if_owner": 1}],
			},
			"enabled": True,
		}

	def row(self, *, owner="fixture-owner", **values):
		return frappe._dict(name="staff-fixture", owner=owner, **{staff.DATA: frappe.as_json(values)})

	@patch.object(staff, "get_user_permissions", return_value={})
	@patch.object(frappe, "get_system_settings", return_value=False)
	@patch.object(frappe.share, "get_shared", return_value=[])
	@patch.object(frappe, "get_roles", return_value=["Fixture Lead"])
	def test_leave_owner_scope_and_confirmed_period(self, *_):
		planned = self.row(employee="SYNTHETIC-EMPLOYEE")
		self.assertTrue(staff.allowed("leave", "write", doc=planned,
									  user="fixture-owner", config=self.config))
		self.assertFalse(staff.allowed("leave", "read", doc=planned,
									   user="fixture-other", config=self.config))
		approved = self.row(employee="SYNTHETIC-EMPLOYEE", docstatus=1)
		self.assertFalse(staff.allowed("leave", "write", doc=approved,
									   user="fixture-owner", config=self.config))

	@patch.object(frappe.share, "get_shared", return_value=["staff-fixture"])
	@patch.object(frappe, "get_roles", return_value=["Fixture Staff"])
	def test_certificate_sharing_resolves_at_the_certificate(self, _roles, shares):
		doc = self.row(employee="SYNTHETIC-EMPLOYEE")
		self.assertTrue(staff.allowed("certificate", "read", doc=doc,
									  user="fixture-recipient", config=self.config))
		self.assertEqual(shares.call_args.args[:2], ("Document", "fixture-recipient"))
		self.assertEqual(shares.call_args.kwargs["rights"], ["read"])
		self.assertFalse(staff.allowed("certificate", "export", doc=doc,
									   user="fixture-recipient", config=self.config))

	def test_native_certificate_file_access_keeps_file_owners_and_explicit_file_shares(self):
		file = frappe._dict(name="fixture-pdf", owner="fixture-owner")
		certificate = self.row()
		with (patch.object(staff, "enabled", return_value=True),
			  patch.object(staff, "_certificate_for_file", return_value=certificate),
			  patch.object(staff, "allowed", return_value=False),
			  patch.object(frappe.share, "get_shared", return_value=[]) as shares):
			self.assertIsNone(staff.certificate_file_permission(file, "read", "fixture-owner"))
			self.assertFalse(staff.certificate_file_permission(file, "read", "fixture-other"))
			self.assertFalse(staff.certificate_file_permission(file, "read", "Guest"))
			shares.return_value = [file.name]
			self.assertIsNone(staff.certificate_file_permission(file, "read", "fixture-recipient"))

	def test_legacy_private_file_route_keeps_the_requested_file_id(self):
		file = frappe._dict(name="fixture-pdf", file_url="/private/files/fixture.pdf")
		certificate = self.row(certificate_file=file.file_url)
		fake = Mock(
			request=frappe._dict(method="GET", path=file.file_url), session=frappe._dict(user="fixture-reader"),
			form_dict=frappe._dict(fid=file.name), _dict=frappe._dict, parse_json=frappe.parse_json,
			get_all=Mock(return_value=[file.name]), get_doc=Mock(return_value=file),
		)
		with (patch.object(staff, "frappe", fake), patch.object(staff, "enabled", return_value=True),
			  patch.object(staff, "_certificate_for_file", return_value=None) as attached):
			staff.route_certificate_file()
			self.assertEqual(fake.form_dict, {"fid": file.name})
			attached.return_value = certificate
			staff.route_certificate_file()
		self.assertEqual(fake.local.form_dict, {"cmd": staff.API + "download_certificate_link", "fid": file.name})
		self.assertEqual(fake.get_all.call_args.kwargs["filters"]["name"], file.name)

	def test_direct_certificate_download_cannot_fall_back_to_broader_document_permissions(self):
		file = frappe._dict(name="fixture-pdf")
		certificate = self.row()
		download = getattr(staff.download_certificate_link, "__wrapped__", staff.download_certificate_link)
		with (patch.object(staff, "frappe", Mock(session=frappe._dict(user="fixture-reader"),
												 PermissionError=frappe.PermissionError)),
			  patch.object(staff, "_requested_certificate_files", return_value=[(file, certificate)]),
			  patch.object(staff, "_can_read_certificate_file", return_value=False) as can_read,
			  patch.object(staff, "_allows_file_read", return_value=True),
			  patch.object(staff, "_send_certificate_file") as send):
			with self.assertRaises(frappe.PermissionError):
				download(file.name)
			send.assert_not_called()
			can_read.return_value = True
			download(file.name)
			send.assert_called_once_with(file, inline=True)

	@patch.object(frappe, "get_system_settings", return_value=False)
	@patch.object(frappe.share, "get_shared", return_value=[])
	@patch.object(frappe, "get_roles", return_value=["Fixture HR"])
	@patch.object(staff, "get_user_permissions", return_value={
		"Employee": [{"doc": "SYNTHETIC-EMPLOYEE", "applicable_for": "Event"}],
	})
	def test_employee_restrictions_on_calendar_entries(self, *_):
		visible = self.row(employee="SYNTHETIC-EMPLOYEE")
		hidden = self.row(employee="SOMEONE-ELSE")
		self.assertTrue(staff.allowed("leave", "read", doc=visible,
									  user="fixture-reader", config=self.config))
		self.assertFalse(staff.allowed("leave", "read", doc=hidden,
									   user="fixture-reader", config=self.config))

	def test_private_inclusive_calendar_period(self):
		values = staff.native_values("leave", {
			"plan_title": "Synthetic leave",
			"from_date": "2027-02-15",
			"to_date": "2027-02-15",
			"source_leave": "SYNTHETIC-APPLICATION",
		})
		self.assertEqual(values["starts_on"], "2027-02-15 00:00:00")
		self.assertEqual(values["ends_on"], "2027-02-15 23:59:59")
		self.assertEqual(values["event_type"], "Private")
		self.assertEqual(values["reference_docname"], "SYNTHETIC-APPLICATION")
		self.assertFalse(values["send_reminder"])

	def test_cancelled_period_releases_its_live_application_link(self):
		values = staff.native_values("leave", {
			"plan_title": "Synthetic cancelled leave",
			"from_date": "2027-02-15",
			"to_date": "2027-02-15",
			"source_leave": "SYNTHETIC-APPLICATION",
			"docstatus": 2,
		})
		self.assertEqual(values["status"], "Cancelled")
		self.assertIsNone(values["reference_docname"])

	def test_ordinary_documents_are_outside_the_portal_policy(self):
		doc = frappe._dict(doctype="Event", name="ordinary-example")
		self.assertIsNone(staff.document_permission(doc, "write", "fixture-owner"))

	@patch.object(staff, "_installed", return_value=True)
	def test_document_listing_excludes_certificates_and_keeps_portal_resources(self, _installed):
		self.assertIn("!= 'certificate'", staff.document_query_condition())

	@patch.object(frappe, "get_roles", return_value=["Fixture Staff"])
	def test_resource_ownership_is_independent_of_the_dms_document_owner(self, _roles):
		self.config["roles"]["resource"] = [{"role": "Fixture Staff", "read": 1, "if_owner": 1}]
		document = self.row(owner="dms-owner", legacy_audit={"owner": "legacy-resource-owner"})
		self.assertTrue(staff.allowed("resource", "read", doc=document,
									  user="legacy-resource-owner", config=self.config))
		self.assertFalse(staff.allowed("resource", "read", doc=document,
									   user="dms-owner", config=self.config))

	def test_dashboard_saved_routes_and_sources_are_retargeted(self):
		definition = {"widgets": [
			{"id": "team-plan", "target_type": "DocType", "target": "Staff Leave Plan", "view": "New"},
			{"id": "schedule", "options": '{"plan_source":"Staff Leave Plan","year":2027}'},
		]}
		_retarget_dashboard(definition)
		row, schedule = definition["widgets"]
		self.assertEqual(row["target"], "/app/staff-records/leave/new")
		self.assertEqual(row["target_type"], "URL")
		self.assertEqual(frappe.parse_json(schedule["options"]), {"plan_source": "Event", "year": 2027})

	def test_retirement_commits_metadata_before_dropping_exact_source_tables(self):
		sources = [source for source, _, _ in staff.SOURCES.values()]
		database = Mock(exists=Mock(return_value=False), table_exists=Mock(return_value=True))
		fake = Mock(session=Mock(user="Administrator"), db=database, get_all=Mock(return_value=[]))
		fake.cache.lock.return_value = nullcontext()
		config = {"enabled": True, "logs_verified": True, "snapshot": "verified", "counts": dict.fromkeys(sources, 1)}
		with patch.object(staff_migration, "frappe", fake), patch.object(staff, "settings", return_value=config):
			self.assertEqual(staff_migration.retire("verified"), {"retired": sources})
		drops = [call.sql(f"DROP TABLE `tab{source}`") for source in sources]
		self.assertEqual(database.sql.call_count, len(sources))
		self.assertEqual(
			[operation for operation in database.method_calls if operation[0] in {"commit", "sql"}],
			[call.commit(), *drops],
		)

	def leave_policy(self):
		return {
			"company": "Synthetic Company", "leave_type": "Synthetic Annual Leave",
			"user_suffix": "@fixture.invalid", "reader_role": "Fixture Lead",
			"levels": 12, "title_suffix": "Approved", "color": "#123456",
		}

	def test_reviewed_leave_policy_requires_live_role_and_scope_records(self):
		policy = self.leave_policy()
		exists = Mock(return_value=True)
		with patch.object(staff_migration, "frappe", Mock(db=Mock(exists=exists))):
			self.assertEqual(staff_migration._reviewed_leave_policy(policy), policy)
		self.assertEqual(exists.call_count, 3)

	def test_only_configured_employee_accounts_feed_the_calendar(self):
		policy = self.leave_policy()
		app = frappe._dict(company=policy["company"], leave_type=policy["leave_type"], employee="E1")
		person = frappe._dict(company=policy["company"], user_id="employee@fixture.invalid")
		fake = Mock(db=Mock(get_value=Mock(return_value=person)))
		with patch.object(staff, "frappe", fake):
			self.assertEqual(staff._leave_employee(app, policy), person)
			with patch.dict(person, user_id="employee@different.invalid"):
				self.assertIsNone(staff._leave_employee(app, policy))
			with patch.dict(app, leave_type="Different type"):
				self.assertIsNone(staff._leave_employee(app, policy))

	def test_new_period_keeps_the_owner_and_shares_only_with_eligible_chain(self):
		policy = self.leave_policy()
		app = frappe._dict(
			name="L1", company=policy["company"], leave_type=policy["leave_type"], employee="E1",
			docstatus=1, status="Approved", from_date="2027-02-15", to_date="2027-02-16",
			leave_approver="different-approver",
		)
		employee = frappe._dict(company=policy["company"], employee_name="Synthetic", department="Dept",
								user_id="employee@fixture.invalid", reports_to="E2")
		chain = {
			"E1": employee,
			"E2": frappe._dict(company=app.company, user_id="manager", reports_to="E3", status="Active"),
			"E3": frappe._dict(company=app.company, user_id="no-role", reports_to="E4", status="Active"),
			"E4": frappe._dict(company=app.company, user_id="upper-manager", reports_to="E5", status="Active"),
			"E5": frappe._dict(company="Other Company", user_id="outside", reports_to=None, status="Active"),
		}
		database = Mock()
		database.get_value.side_effect = lambda doctype, key, fields, **kwargs: (
			chain[key] if kwargs.get("as_dict") else chain[key].get(fields)
		)
		database.exists.side_effect = lambda doctype, filters: filters["parent"] in {"manager", "upper-manager", "outside"}
		fake = Mock(db=database)
		with (patch.object(staff, "frappe", fake),
			  patch.object(staff, "settings", return_value={"enabled": True, "leave_sync": True, "leave_policy": policy}),
			  patch.object(staff, "records", return_value=[]),
			  patch.object(staff, "persist", return_value=frappe._dict(name="EV1", owner="manager")) as persist):
			staff.sync_leave_application(app, "on_submit")
		self.assertEqual(persist.call_args.kwargs["owner"], "manager")
		self.assertEqual(persist.call_args.args[1]["department"], "Dept")
		self.assertEqual(persist.call_args.args[1]["plan_title"], "Synthetic · 15.02.2027 · Approved")
		self.assertEqual(
			{call.args[0]["user"] for call in fake.get_doc.call_args_list},
			{"employee@fixture.invalid", "upper-manager"},
		)
