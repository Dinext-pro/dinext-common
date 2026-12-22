"""Isolated Corporate News fixtures for the Desk acceptance scenarios."""

import json
import os
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from secrets import token_urlsafe
from tempfile import NamedTemporaryFile

import frappe
from frappe.contacts.doctype.contact.contact import get_contact_name
from frappe.desk.doctype.form_tour.form_tour import get_onboarding_ui_tours
from frappe.sessions import clear_sessions
from frappe.utils import add_to_date, global_search, now_datetime
from PIL import Image

from dinext_common.portal import announcements, delivery
from dinext_common.portal.news import ARTICLE, AUTHOR, CATEGORY, RATING, READER
from dinext_common.portal.news_setup import REQUEST
from dinext_common.tests.approval_audit_ui import _grant_fixture_read
from dinext_common.tests.ui_test_helpers import _delete_tasks_for
from dinext_common.workflow_approval.api import apply_workflow

FIXTURE_KEY = "dinext:corporate-news-ui"
ARTICLE_CONTENT = (
	"<p>После 15 числа переговорные доступны для бронирования через <a href='/app'>Desk</a>.</p>"
)
SETTING_FIELDS = (
	"enabled",
	"document_type",
	"headline_field",
	"urgency_field",
	"urgency_value",
	"state_field",
	"state_value",
	"starts_field",
	"ends_field",
	"required_role",
	"audience_field",
	"company_field",
	"publication_end_field",
	"notification",
)


def _guard():
	if (
		os.environ.get("DEV_SERVER") != "1"
		or frappe.local.site not in {"localhost", "ci.test"}
		or not (frappe.conf.developer_mode or frappe.conf.allow_tests)
		or frappe.session.user != "Administrator"
	):
		raise frappe.PermissionError


def _remember(fixture):
	path = _fixture_path()
	with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
		json.dump(fixture, stream, ensure_ascii=False)
	os.replace(stream.name, path)


def _fixture_path():
	return Path(frappe.get_site_path("private", "dinext-corporate-news-cypress.json"))


def _read_fixture():
	path = _fixture_path()
	if path.is_file():
		return json.loads(path.read_text(encoding="utf-8"))
	return frappe.cache.get_value(FIXTURE_KEY, expires=True)


@contextmanager
def _user_session(user):
	previous = frappe.session.user
	frappe.set_user(user)
	try:
		yield
	finally:
		frappe.set_user(previous)


def _new(doctype, **fields):
	return frappe.get_doc({"doctype": doctype, **fields}).insert()


def _create_user(email, password, first_name, roles, company, language="en"):
	previous = frappe.flags.in_test
	try:
		# Create the linked Contact synchronously so cleanup can remove it.
		frappe.flags.in_test = True
		_new(
			"User",
			email=email,
			new_password=password,
			first_name=first_name,
			language=language,
			user_type="System User",
			# The workspace tour otherwise takes focus from the Desk search suggestions.
			onboarding_status=frappe.as_json(
				{name: {"is_complete": True} for name, _ in get_onboarding_ui_tours()}
			),
			send_welcome_email=0,
			roles=[{"role": role} for role in roles],
		)
	finally:
		frappe.flags.in_test = previous
	_new("User Permission", user=email, allow="Company", for_value=company, apply_to_all_doctypes=1)
	if frappe.db.exists("Notification Settings", email):
		frappe.db.set_value("Notification Settings", email, "enable_email_notifications", 0)


def _transitions():
	name = frappe.db.get_value("Workflow", {"document_type": ARTICLE, "is_active": 1})
	workflow = frappe.get_cached_doc("Workflow", name)
	status = {row.state: int(row.doc_status) for row in workflow.states}
	draft = workflow.states[0].state
	request = next(row for row in workflow.transitions if row.state == draft and row.action == REQUEST)
	approve = next(
		row for row in workflow.transitions if row.state == request.next_state and status[row.next_state] == 1
	)
	correction = next(
		row for row in workflow.transitions if row.state == request.next_state and status[row.next_state] == 0
	)
	return {
		key: {"action": step.action, "state": step.next_state}
		for key, step in (("request", request), ("approve", approve), ("return", correction))
	}


def _apply(user, name, action):
	with _user_session(user):
		apply_workflow(frappe.get_doc(ARTICLE, name).as_dict(), action)


def _approve(fixture, name):
	t = fixture["transitions"]
	_apply(fixture["users"]["author"], name, t["request"]["action"])
	_apply(fixture["users"]["owner"], name, t["approve"]["action"])
	frappe.db.commit()
	if frappe.db.get_value(ARTICLE, name, "docstatus") != 1:
		raise AssertionError("The news approval fixture did not submit the article")


def _withdraw(fixture, name):
	with _user_session(fixture["users"]["owner"]):
		frappe.get_doc(ARTICLE, name).cancel()
	if frappe.db.get_value(ARTICLE, name, "docstatus") != 2:
		raise AssertionError("The category owner did not cancel the article")


def _allow_articles_in_search():
	config = frappe.get_single("Global Search Settings")
	if not any(row.document_type == ARTICLE for row in config.allowed_in_global_search):
		row = config.append("allowed_in_global_search", {"document_type": ARTICLE})
		config.save()
		return row.name


def _select_for_search(fixture):
	if row := _allow_articles_in_search():
		fixture["search_row"] = row
		_remember(fixture)


def _sync_search(name):
	doc = frappe.get_doc(ARTICLE, name)
	content = " ||| ".join(
		global_search.get_formatted_value(doc.get(df.fieldname), df)
		for df in doc.meta.get_global_search_fields()
		if doc.get(df.fieldname)
	)
	global_search.sync_value(
		{
			"doctype": ARTICLE,
			"name": name,
			"content": content,
			"title": doc.headline,
			"published": 0,
			"route": "",
		}
	)


def _configure_alert(fixture):
	title = fixture["articles"]["urgent"]["headline"]
	notice = _new(
		"Notification",
		name=fixture["notification"],
		subject=title,
		enabled=1,
		channel="System Notification",
		event="Custom",
		notification_type="Alert",
		document_type=ARTICLE,
		notification_title="{{ doc.headline }}",
		message="Изменения в графике обслуживания описаны в корпоративных новостях.",
		recipients=[{"receiver_by_role": fixture["audience_role"]}],
	)
	config = frappe.get_single(announcements.SETTINGS)
	config.update(
		{
			"enabled": 1,
			"document_type": ARTICLE,
			"headline_field": "headline",
			"urgency_field": "priority",
			"urgency_value": "Urgent",
			"state_field": "headline",
			"state_value": title,
			"starts_field": "published_on",
			"ends_field": "urgent_until",
			"company_field": "company",
			"required_role": fixture["audience_role"],
			"audience_field": "urgent_audience",
			"publication_end_field": "publish_until",
			"notification": notice.name,
		}
	)
	config.save()


def seed():
	_guard()
	cleanup()
	tag = frappe.generate_hash(length=10)
	password = "Aa8!" + token_urlsafe(24)
	company = frappe.defaults.get_global_default("company") or frappe.db.get_value("Company", {}, "name")
	if not company:
		raise AssertionError("The acceptance bench requires an existing Company")
	fixture = {
		"tag": tag,
		"users": {
			role: f"news-{tag}-{role}@example.invalid"
			for role in ("author", "owner", "reader", "other", "ru", "catalog-en", "catalog-ru")
		},
		"audience_role": f"Закрытая рассылка {tag}",
		"kanban_role": f"Corporate News fixture board reader {tag}",
		"report_role": f"Corporate News fixture approvals reader {tag}",
		"category": None,
		"notification": f"Изменение графика обслуживания {tag}",
		"articles": {},
		"transitions": _transitions(),
		"before_alert": {
			key: frappe.db.get_single_value(announcements.SETTINGS, key) for key in SETTING_FIELDS
		},
	}
	_remember(fixture)
	try:
		_seed(fixture, company, password)
	except Exception:
		frappe.db.rollback()
		cleanup()
		raise
	return {
		"users": fixture["users"],
		"articles": fixture["articles"],
		"category": fixture["category"],
		"disabled_category": fixture["disabled_category"],
		"kind": fixture["kind"],
		"labels": fixture["labels"],
		"transitions": fixture["transitions"],
		"password": password,
	}


def _seed(fixture, company, password):
	tag = fixture["tag"]
	_new("Role", role_name=fixture["audience_role"], desk_access=1)
	# The native list queries Kanban Board while opening the sidebar.
	kanban_role = fixture["kanban_role"]
	_new("Role", role_name=kanban_role, desk_access=1)
	_grant_fixture_read("Kanban Board", role=kanban_role)
	report_role = fixture["report_role"]
	_new("Role", role_name=report_role, desk_access=1)
	_grant_fixture_read("Report", role=report_role, reports=("My Approvals",))
	for key, label, roles in (
		("author", "Ксения Воронцова", [AUTHOR, READER]),
		("owner", "Мария Филатова", [READER, report_role]),
		("reader", "Анна Савина", [READER, fixture["audience_role"]]),
		("other", "Михаил Серов", [READER]),
		("ru", "Павел Поляков", [READER]),
		("catalog-en", "Elena Sidorova", ["System Manager"]),
		("catalog-ru", "Валерия Орлова", ["System Manager"]),
	):
		language = "ru" if key in {"ru", "catalog-ru"} else "en"
		_create_user(fixture["users"][key], password, label, [*roles, kanban_role], company, language)
	fixture["labels"] = {
		"category_en": f"Office services {tag}",
		"category_ru": f"Офисные сервисы {tag}",
		"kind_en": f"Office instruction {tag}",
		"kind_ru": f"Рабочая инструкция {tag}",
	}
	fixture["category"] = _new(
		CATEGORY,
		category_title=fixture["labels"]["category_en"],
		category_owner=fixture["users"]["owner"],
	).name
	fixture["disabled_category"] = _new(
		CATEGORY,
		category_title=f"Работа филиалов {tag}",
		disabled=1,
	).name
	fixture["kind"] = _new("Publication Kind", kind_name=fixture["labels"]["kind_en"]).name
	fixture["catalog_translations"] = []
	_remember(fixture)
	for source, translated, context in (
		(fixture["labels"]["category_en"], fixture["labels"]["category_ru"], ""),
		(fixture["labels"]["kind_en"], fixture["labels"]["kind_ru"], "Publication Kind"),
	):
		translation = _new(
			"Translation", language="ru", source_text=source, translated_text=translated, context=context
		)
		fixture["catalog_translations"].append(translation.name)
		_remember(fixture)
	with _user_session(fixture["users"]["author"]):
		for key, headline in (
			("approval", "Новый порядок оформления пропусков"),
			("revision", "Обновлены заявки на обслуживание оборудования"),
			("public", "Бронирование переговорных комнат"),
			(
				"private",
				"Порядок подачи заявок на ремонт и техническое обслуживание переговорных комнат и прилагаемого оборудования в рабочие дни",
			),
			("urgent", "Изменение графика обслуживания"),
		):
			doc = _new(
				ARTICLE,
				company=company,
				topic=fixture["category"],
				publication_kind=fixture["kind"] if key in {"public", "private"} else None,
				headline=f"{headline} {tag}",
				article=ARTICLE_CONTENT,
				published_on=add_to_date(now_datetime(), minutes=-2),
				priority="Urgent" if key == "urgent" else "Normal",
				urgent_audience=fixture["audience_role"] if key == "urgent" else None,
				background_color="#293B53" if key == "urgent" else None,
				rating_visibility="Private" if key == "private" else "Public",
			)
			fixture["articles"][key] = {"name": doc.name, "headline": doc.headline}
			_remember(fixture)
			if key == "private":
				from frappe.utils.file_manager import save_file

				file = save_file(
					f"schedule-{tag}.txt",
					f"График обслуживания {tag}".encode(),
					ARTICLE,
					doc.name,
					is_private=1,
				)
				doc.article += (
					f'<p><a href="{file.file_url}">'
					"График_регламентного_обслуживания_оборудования_переговорных_комнат_центрального_офиса.txt</a></p>"
				)
				doc.save()
	_select_for_search(fixture)
	_configure_alert(fixture)
	frappe.db.commit()
	for key in ("public", "private"):
		name = fixture["articles"][key]["name"]
		_approve(fixture, name)
		_sync_search(name)
	frappe.db.commit()


def publish_urgent():
	_guard()
	fixture = _read_fixture()
	if not fixture:
		raise frappe.PermissionError
	name = fixture["articles"]["urgent"]["name"]
	_approve(fixture, name)
	job = frappe.db.get_value(
		delivery.QUEUE,
		{
			"document_type": ARTICLE,
			"document_name": name,
			"notification": fixture["notification"],
			"recipient": ["is", "not set"],
		},
	)
	if not job:
		raise AssertionError("The urgent article was not scheduled")
	delivery.deliver(job)
	frappe.db.commit()
	return True


def seed_widget():
	_guard()
	fixture = _read_fixture()
	if not fixture:
		raise frappe.PermissionError
	tag = fixture["tag"]
	category = _new(
		CATEGORY,
		category_title=f"Office operations {tag}",
		category_owner=fixture["users"]["owner"],
	).name
	fixture["widget_category"] = category
	_remember(fixture)
	company = frappe.db.get_value(ARTICLE, fixture["articles"]["public"]["name"], "company")
	titles = (
		"Порядок допуска посетителей и регистрации документов на площадке центрального офиса",
		"Обновлена схема проезда к архиву",
		"Работа столовой в январе",
		"Служба эксплуатации открыла запись на плановое обслуживание",
		"Замена пропусков на подземную парковку",
		"Вечерняя выдача документов",
		"Встреча координаторов филиалов",
		"Новое оборудование в переговорных",
		"Порядок доступа к электронному архиву",
		"График приёма первичных документов",
		"Плановые работы во внутренней сети",
		"Открытие справочной линии для сотрудников",
	)
	names = []
	with _user_session(fixture["users"]["author"]):
		for idx, title in enumerate(titles):
			doc = _new(
				ARTICLE,
				topic=category,
				company=company,
				headline=f"{title} {tag}",
				subtitle="Порядок работы центрального офиса" if idx % 2 == 0 else None,
				article=ARTICLE_CONTENT,
				pinned=int(idx == 0),
				priority="Urgent" if idx == 0 else "Normal",
				urgent_until=add_to_date(now_datetime(), minutes=-10) if idx == 0 else None,
				published_on=add_to_date(now_datetime(), minutes=idx - 20),
				background_color="#293B53" if idx == 0 else None,
				rating_visibility="Public" if idx < 2 else "Private",
			)
			names.append(doc.name)
			fixture["articles"][f"widget-{idx}"] = {"name": doc.name, "headline": doc.headline}
			if idx == 0:
				image = BytesIO()
				Image.new("RGB", (256, 144), color=tuple(tag.encode()[:3])).save(image, format="PNG")
				cover = frappe.get_doc(
					{
						"doctype": "File",
						"file_name": f"operations-{tag}.png",
						"attached_to_doctype": ARTICLE,
						"attached_to_name": doc.name,
						"attached_to_field": "cover_image",
						"content": image.getvalue(),
						"is_private": 1,
					}
				).insert(ignore_permissions=True)
				doc.cover_image = cover.file_url
				doc.save()
		draft = _new(
			ARTICLE,
			topic=fixture["category"],
			company=company,
			headline=f"Изменение порядка выдачи пропусков {tag}",
			article=ARTICLE_CONTENT,
			published_on=add_to_date(now_datetime(), minutes=-30),
		)
		fixture["articles"]["widget-draft"] = {"name": draft.name, "headline": draft.headline}
	_remember(fixture)
	frappe.db.commit()
	for name in names:
		_approve(fixture, name)
	for user, score in (("reader", 1), ("ru", 0.6)):
		with _user_session(fixture["users"][user]):
			_new(RATING, publication=names[0], score=score)
	for user, feedback in (
		("author", "Парковку при входе видно сразу."),
		("owner", "По этой схеме водители находят архив быстрее."),
		("reader", "Маршрут проверила, указатели на месте."),
		("other", "Оставили место для разворота возле въезда."),
		("ru", "Схему можно распечатать для курьера."),
		("Administrator", "Добавили новый маршрут в инструкцию."),
	):
		with _user_session(fixture["users"].get(user, user)):
			_new(RATING, publication=names[1], score=0.8, feedback=feedback)
	frappe.db.commit()
	return {
		"category": category,
		"first": fixture["articles"]["widget-0"],
		"rated": fixture["articles"]["widget-1"],
		"draft": fixture["articles"]["widget-draft"],
		"total": len(names),
	}


def withdraw_urgent():
	_guard()
	fixture = _read_fixture()
	if not fixture:
		raise frappe.PermissionError
	_withdraw(fixture, fixture["articles"]["urgent"]["name"])
	frappe.db.commit()
	return True


def cleanup():
	_guard()
	fixture = _read_fixture()
	if not fixture:
		return True

	config = frappe.get_single(announcements.SETTINGS)
	if config.notification == fixture["notification"]:
		config.update(fixture["before_alert"])
		config.save()
	if fixture.get("search_row"):
		search = frappe.get_single("Global Search Settings")
		for row in search.allowed_in_global_search:
			if row.name == fixture["search_row"]:
				search.remove(row)
				search.save()
				break
	for article in fixture["articles"].values():
		name = article["name"]
		if frappe.db.get_value(ARTICLE, name, "docstatus") == 1:
			_withdraw(fixture, name)
		scope = {"reference_doctype": ARTICLE, "reference_name": name}
		previous = frappe.flags.in_workflow_task_retention
		try:
			_delete_tasks_for(ARTICLE, [name])
		finally:
			frappe.flags.in_workflow_task_retention = previous
		for comment in frappe.get_all("Comment", filters=scope, pluck="name"):
			frappe.delete_doc("Comment", comment, force=True, ignore_permissions=True)
		for doctype, fields in (
			(RATING, {"publication": name}),
			("Workflow Process", scope),
			("Workflow Document Context", scope),
			("Notification Log", {"document_type": ARTICLE, "document_name": name}),
			(delivery.QUEUE, {"document_type": ARTICLE, "document_name": name}),
		):
			frappe.db.delete(doctype, fields)
		frappe.delete_doc_if_exists(ARTICLE, name, force=True)
	frappe.db.delete("Workflow Request Receipt", {"initiator": ["in", list(fixture["users"].values())]})
	for doctype, name in (
		("Notification", fixture["notification"]),
		(CATEGORY, fixture["category"]),
		(CATEGORY, fixture.get("disabled_category")),
		(CATEGORY, fixture.get("widget_category")),
		("Publication Kind", fixture.get("kind")),
		*(("Translation", name) for name in fixture.get("catalog_translations", [])),
	):
		if name:
			frappe.delete_doc_if_exists(doctype, name, force=True)
	for email in fixture["users"].values():
		if not frappe.db.exists("User", email):
			continue
		frappe.db.delete("Dinext Dashboard Layout", {"workspace": "My Company", "scope_user": email})
		clear_sessions(email, force=True)
		contact = get_contact_name(email)
		if contact and frappe.db.get_value("Contact", contact, "user") == email:
			frappe.delete_doc("Contact", contact, ignore_permissions=True)
		frappe.delete_doc_if_exists("User", email, force=True)
	frappe.delete_doc_if_exists("Role", fixture["audience_role"], force=True)
	for key, doctype in (("kanban_role", "Kanban Board"), ("report_role", "Report")):
		if role := fixture.get(key):
			for table in ("DocPerm", "Custom DocPerm", "DocType Permission Condition"):
				frappe.db.delete(table, {"role": role})
			frappe.delete_doc_if_exists("Role", role, force=True)
			frappe.clear_cache(doctype=doctype)
			frappe.cache.delete_value("doctype_permission_map")
	frappe.db.commit()
	_fixture_path().unlink(missing_ok=True)
	frappe.cache.delete_value(FIXTURE_KEY)
	return True
