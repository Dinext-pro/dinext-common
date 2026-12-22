"""Keep Workspace roles and custom content while switching the legacy stock layouts."""

import json

import frappe

from dinext_common.portal.cabinets.registry import CABINET, TEAM

LEGACY = {
	"Мой кабинет": (
		CABINET,
		"Личный обзор",
		[
			"Частые действия",
			"Взять отпуск",
			"Мои расчётные листки",
			"Мои обращения",
			"Доход за I квартал 2026",
			"Доход за II квартал 2026",
			"Доход за III квартал 2026",
			"Доход за IV квартал 2026",
			"Отпуск",
			"История отпусков",
			"График отпусков",
			"Проверить остаток в HRMS",
			"Обучение",
			"Завершённые курсы",
			"Расписание обучения",
			"Сертификаты",
			"Личные данные",
			"Согласия и выгрузки",
			"Мои уведомления",
			"Мои заявки на отпуск",
			"Мои обращения в службы",
		],
	),
	"Моя команда": (
		TEAM,
		"Обзор команды",
		[
			"Согласования",
			"Мои согласования",
			"Календарь утверждённых отпусков",
			"Заявки на отпуск",
			"Отпуска команды",
			"График планов",
			"Годовой график отпусков",
			"Добавить плановый период",
			"Цели и обратная связь",
			"Цели сотрудников",
			"Карточки оценки",
			"Мои отзывы 360°",
			"Ожидают решения",
			"Ожидают отзыва",
		],
	),
}


def stock(block, names, old_overview):
	kind = block.get("type")
	values = block.get("data") or {}
	if kind == "custom_block":
		return values.get("custom_block_name") == old_overview
	label = values.get("text") if kind == "header" else values.get(f"{kind}_name")
	for index, name in enumerate(names, 1):
		if block.get("id") == f"p-{index:02}" and label == name:
			return kind in ("header", "shortcut", "number_card", "quick_list")
	return False


def migrate_legacy_workspaces():
	for previous, (name, overview, names) in LEGACY.items():
		if not frappe.db.exists("Workspace", previous) or frappe.db.exists("Workspace", name):
			continue
		workspace = frappe.get_doc("Workspace", previous)
		content = json.loads(workspace.content or "[]")
		remaining = [block for block in content if not stock(block, names, overview)]
		frappe.rename_doc("Workspace", previous, name, force=True)
		frappe.db.set_value(
			"Workspace",
			name,
			{
				"label": name,
				"title": name,
				"module": "Dinext Portal",
				"is_hidden": 0,
				"content": json.dumps(remaining, ensure_ascii=False),
			},
		)
		frappe.clear_document_cache("Workspace", previous)
		frappe.clear_document_cache("Workspace", name)
		frappe.cache.delete_key("bootinfo")
