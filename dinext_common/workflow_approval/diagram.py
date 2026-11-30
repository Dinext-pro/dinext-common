"""Read-only Workflow diagrams for document forms and their readable references."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict, deque
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from graphlib import TopologicalSorter
from typing import Literal, TypedDict

import frappe
from frappe import _
from frappe.query_builder.functions import Cast, Min
from frappe.utils import cint, get_datetime, get_system_timezone, now_datetime

from dinext_common.workflow_approval import localization, permissions
from dinext_common.workflow_approval.api import _form_references
from dinext_common.workflow_approval.deadlines.discipline import task_deadline_status
from dinext_common.workflow_approval.engine import ACTIVE_ROUND_STATUSES
from dinext_common.workflow_approval.lifecycle import is_engine_enabled
from dinext_common.workflow_approval.policy import ParallelPolicy, normalize_policy
from dinext_common.workflow_approval.scenarios import service
from dinext_common.workflow_approval.scenarios.api import _readable_sources, _source

ROUND_PAGE_SIZE = 25
PROCESS_FIELDS = (
	"name", "workflow", "source_key", "reference_doctype", "reference_name", "source_created_at",
	"status", "initial_state", "current_state", "entered_states",
)
ROUND_TASK_FIELDS = (
	"name", "workflow_process", "reference_doctype", "reference_name", "approval_round_id",
	"creation", "status", "round_status", "completion_source",
	"completed_at", "deadline_due_at", "deadline_error",
)
TASK_FIELDS = (*ROUND_TASK_FIELDS, "workflow", "source_created_at", "workflow_state")
ASSIGNMENT_FIELDS = (
	*ROUND_TASK_FIELDS, "approver", "performed_by", "performed_as", "action", "next_state", "vote_comment", "cancelled_at",
)


class WorkflowDiagramFormInput(TypedDict):
	doctype: str
	name: str


class _WorkflowStateHistoryCursor(TypedDict, total=False):
	cursor: str | None


class WorkflowStateDetailsFormInput(WorkflowDiagramFormInput, _WorkflowStateHistoryCursor):
	route_key: str
	state: str


class WorkflowDiagramSegments(TypedDict):
	on_time: int
	late: int
	overdue: int
	waiting: int
	completed: int


class WorkflowDiagramNode(TypedDict):
	state: str
	column: int
	current: int
	visited: bool
	icon: str | None
	style: str | None
	segments: WorkflowDiagramSegments


class WorkflowDiagramEdgeRule(TypedDict):
	policy: ParallelPolicy
	minimum: int | None
	role: str


WorkflowDiagramEdge = TypedDict(
	"WorkflowDiagramEdge", {"from": str, "to": str, "indirect": bool, "rules": list[WorkflowDiagramEdgeRule]},
)
_OrderedRule = tuple[int, WorkflowDiagramEdgeRule]


class WorkflowDiagramGraph(TypedDict):
	nodes: list[WorkflowDiagramNode]
	edges: list[WorkflowDiagramEdge]
	hidden_current: list[str]


class WorkflowDiagramSettings(TypedDict):
	name: str


class _WorkflowDiagramRouteSettings(TypedDict, total=False):
	settings: WorkflowDiagramSettings


class WorkflowDiagramRoute(WorkflowDiagramGraph, _WorkflowDiagramRouteSettings):
	key: str
	can_monitor: bool


class WorkflowDiagramResponse(TypedDict):
	routes: list[WorkflowDiagramRoute]


class WorkflowStateTask(TypedDict):
	assignee: str | None
	reference: str | None
	status: str | None
	round_status: str | None
	deadline: datetime | None
	deadline_status: str
	decision: str | None
	next_state: str | None
	at: datetime | None
	performed_by: str | None
	performed_as: str | None
	completion_source: str | None
	comment: str | None


class WorkflowStateRoundMetadata(TypedDict):
	id: str
	opened_at: datetime
	status: str | None
	reference: str | None
	reference_key: str | None
	current: bool


class WorkflowStateRound(WorkflowStateRoundMetadata):
	votes: list[WorkflowStateTask]


class WorkflowStateCurrentRound(WorkflowStateRoundMetadata):
	tasks: list[WorkflowStateTask]


class WorkflowStateDetailsResponse(TypedDict):
	tasks: list[WorkflowStateTask]
	current_rounds: list[WorkflowStateCurrentRound]
	rounds: list[WorkflowStateRound]
	cursor: str | None


class WorkflowStateDetailsStaleResponse(TypedDict):
	stale: Literal[True]


@dataclass
class Round:
	process: frappe._dict
	state: str
	id: str
	rows: list[frappe._dict]
	opened_at: datetime
	status: str

	@property
	def order(self) -> tuple[str, str, str]:
		return (self.opened_at.isoformat(timespec="microseconds"), self.id, self.process.name)

	@property
	def active(self) -> bool:
		return self.status in ACTIVE_ROUND_STATUSES


def _enabled() -> bool:
	return is_engine_enabled() and service.is_ready()


def _source_scope(source) -> list:
	if source.doctype in service.SERVICE_DOCTYPES:
		return []
	with permissions._quiet_permission_checks():
		references = _form_references(source)
		if references is None:
			return [source]
		doctype, names = references
		if doctype in service.SERVICE_DOCTYPES or not names:
			return []
		return list(_readable_sources(doctype, list(dict.fromkeys(names))).values())


def _active_processes(sources: list) -> list[frappe._dict]:
	by_key = {service.source_key(doc): doc for doc in sources if doc.creation}
	if not by_key:
		return []
	contexts = {
		row.name: row.active_process
		for row in frappe.get_all(
			service.CONTEXT, filters={"name": ("in", list(by_key))}, fields=["name", "active_process"],
		)
		if row.active_process
	}
	if not contexts:
		return []
	return [
		row for row in frappe.get_all(
			service.PROCESS,
			filters={"name": ("in", list(contexts.values())), "status": ("in", service.ACTIVE)},
			fields=PROCESS_FIELDS,
			order_by="workflow asc, name asc",
		)
		if row.status in service.ACTIVE
		and contexts.get(row.source_key) == row.name
		and _same_source(row, by_key[row.source_key])
	]


def _same_source(row, source) -> bool:
	return (
		row.reference_doctype == source.doctype
		and row.reference_name == source.name
		and row.source_created_at
		and get_datetime(row.source_created_at) == get_datetime(source.creation)
	)


def aggregate_available(source) -> bool:
	"""Form availability for app-owned aggregate forms after the source read check."""
	return _enabled() and bool(_active_processes(_source_scope(source)))


def _group_routes(source, references: list) -> dict[str, list[frappe._dict]]:
	routes = defaultdict(list)
	for process in _active_processes(references):
		routes[process.workflow].append(process)
	source_key = service.source_key(source)
	return {
		hashlib.sha256(json.dumps([source_key, workflow, sorted(p.name for p in processes)]).encode()).hexdigest():
		processes
		for workflow, processes in routes.items()
	}


def _rounds(processes: list[frappe._dict]) -> list[Round]:
	by_id = {process.name: process for process in processes}
	groups = defaultdict(list)
	state_aliases = {}
	for row in frappe.get_all(
		"Workflow Task", filters={"workflow_process": ("in", list(by_id))}, fields=TASK_FIELDS,
		order_by="creation asc, name asc",
	):
		process = by_id.get(row.workflow_process)
		if (
			not process or row.workflow != process.workflow or not row.approval_round_id
			or not row.workflow_state or not row.source_created_at
			or row.reference_doctype != process.reference_doctype or row.reference_name != process.reference_name
			or get_datetime(row.source_created_at) != get_datetime(process.source_created_at)
		):
			continue
		alias = (row.workflow, row.workflow_state)
		if alias not in state_aliases:
			state_aliases[alias] = localization.state_name(*alias)
		groups[(process.name, state_aliases[alias], row.approval_round_id)].append(row)

	return sorted(
		(
			Round(by_id[process_id], state, round_id, rows, get_datetime(rows[0].creation), rows[0].round_status)
			for (process_id, state, round_id), rows in groups.items()
		),
		key=lambda item: item.order,
		reverse=True,
	)


def _entered_states(process) -> set[str]:
	states = [process.initial_state, process.current_state, *service.read_entered_states(process.entered_states)]
	return {localization.state_name(process.workflow, state) for state in states if state}


def _mandatory_states(workflow) -> set[str]:
	return {row.state for row in workflow.states if row.state and not cint(row.is_optional_state)}


def _forward_transitions(states: list[str], adjacency: dict[str, list[str]]) -> dict[str, list[str]]:
	"""Exclude self-edges and returns to ancestors from the layout dependencies."""
	forward = defaultdict(list)
	visited = set()
	for root in states:
		if root in visited:
			continue
		visited.add(root)
		ancestors = {root}
		stack = [(root, iter(adjacency.get(root, ())))]
		while stack:
			state, successors = stack[-1]
			target = next(successors, None)
			if target is None:
				stack.pop()
				ancestors.remove(state)
				continue
			if target in ancestors:
				continue
			forward[state].append(target)
			if target not in visited:
				visited.add(target)
				ancestors.add(target)
				stack.append((target, iter(adjacency.get(target, ()))))
	return forward


def _columns(states: list[str], adjacency: dict[str, list[str]]) -> dict[str, int]:
	"""Place each state after every forward prerequisite in its connected component."""
	forward = _forward_transitions(states, adjacency)
	predecessors = defaultdict(list)
	for state, targets in forward.items():
		for target in targets:
			predecessors[target].append(state)

	columns = {}
	first_column = 0
	for root in states:
		if root in columns:
			continue
		component = {root: predecessors[root]}
		pending = deque([root])
		while pending:
			state = pending.popleft()
			for neighbor in (*forward[state], *predecessors[state]):
				if neighbor not in component:
					component[neighbor] = predecessors[neighbor]
					pending.append(neighbor)
		for state in TopologicalSorter(component).static_order():
			columns[state] = max((columns[parent] + 1 for parent in predecessors[state]), default=first_column)
		first_column = max(columns[state] for state in component) + 1
	return columns


def _transition_rule(row) -> WorkflowDiagramEdgeRule | None:
	role = row.get("allowed")
	if not isinstance(role, str) or not role.strip():
		return None
	try:
		policy = normalize_policy(row.get("custom_parallel_approval_policy"))
		minimum = int(str(row.get("custom_minimum_approvals"))) if policy == "Minimum" else None
	except (ValueError, TypeError):
		return None
	if minimum is not None and minimum <= 0:
		return None
	return {"policy": policy, "minimum": minimum, "role": role}


def _reach_through_hidden(
	starts: Iterable[str], visible: set[str], adjacency: dict[str, list[str]],
) -> tuple[set[str], set[str]]:
	hidden, endpoints = set(), set()
	queue = deque(starts)
	while queue:
		state = queue.popleft()
		if state in visible:
			endpoints.add(state)
		elif state not in hidden:
			hidden.add(state)
			queue.extend(adjacency.get(state, []))
	return hidden, endpoints


def _edges(
	states: list[str],
	visible: set[str],
	adjacency: dict[str, list[str]],
	transition_rules: dict[tuple[str, str], list[_OrderedRule]],
) -> list[WorkflowDiagramEdge]:
	predecessors = defaultdict(list)
	for state, targets in adjacency.items():
		for target in targets:
			predecessors[target].append(state)
	hidden_predecessors = {}
	result: list[WorkflowDiagramEdge] = []
	for state in states:
		if state not in visible:
			continue
		neighbors = adjacency.get(state, [])
		direct = {target for target in neighbors if target in visible}
		reachable, endpoints = _reach_through_hidden(
			(target for target in neighbors if target not in visible), visible, adjacency,
		)
		endpoints.discard(state)
		for target in states:
			if target in direct:
				configured = transition_rules.get((state, target), [])
			elif target in endpoints:
				if target not in hidden_predecessors:
					hidden_predecessors[target], _ = _reach_through_hidden(
						predecessors.get(target, []), visible, predecessors,
					)
				# Each represented transition is reachable from the source and can still reach the target.
				can_reach_target = hidden_predecessors[target]
				configured = [
					indexed_rule
					for start in (state, *reachable)
					for end in adjacency.get(start, [])
					if end == target or end in can_reach_target
					for indexed_rule in transition_rules.get((start, end), [])
				]
			else:
				continue
			rules = {
				(rule["policy"], rule["minimum"], rule["role"]): rule
				for _, rule in sorted(configured, key=lambda entry: entry[0])
			}
			result.append({"from": state, "to": target, "indirect": target not in direct, "rules": list(rules.values())})
	return result


def _stage_counts(rows: list[frappe._dict], now: datetime, timezone: str) -> WorkflowDiagramSegments:
	counts: WorkflowDiagramSegments = dict(on_time=0, late=0, overdue=0, waiting=0, completed=0)
	for row in rows:
		if row.status not in {"Working", "Completed"}:
			continue
		deadline = task_deadline_status(row, now=now, site_timezone=timezone)
		if row.status == "Completed":
			segment = {"On Time": "on_time", "Completed Late": "late"}.get(deadline, "completed")
		else:
			segment = "overdue" if deadline == "Overdue" else "waiting"
		counts[segment] += 1
	return counts


def _workflow_graph(workflow, processes: list[frappe._dict], rounds: list[Round]) -> WorkflowDiagramGraph:
	document_states = list(dict.fromkeys(row.state for row in workflow.states if row.state))
	visible = _mandatory_states(workflow)

	current = defaultdict(int)
	entered = {item.state for item in rounds}
	for process in processes:
		state = localization.state_name(workflow.name, process.current_state)
		if state:
			current[state] += 1
		entered.update(_entered_states(process))
	visible.update(entered)

	known = set(document_states)
	adjacency = defaultdict(list)
	transition_rules: dict[tuple[str, str], list[_OrderedRule]] = defaultdict(list)
	for order, row in enumerate(workflow.transitions):
		if row.state not in known or row.next_state not in known:
			continue
		if row.next_state not in adjacency[row.state]:
			adjacency[row.state].append(row.next_state)
		if rule := _transition_rule(row):
			transition_rules[row.state, row.next_state].append((order, rule))
	states = [*document_states, *sorted(visible - known)]
	columns = _columns(states, adjacency)
	compressed = {rank: index for index, rank in enumerate(sorted({columns[state] for state in visible}))}

	chosen = {}
	for item in rounds:
		key = (item.process.name, item.state)
		is_current = item.state == localization.state_name(workflow.name, item.process.current_state)
		if key not in chosen or (is_current and item.active and not chosen[key].active):
			chosen[key] = item
	tasks_by_state = defaultdict(list)
	for item in chosen.values():
		tasks_by_state[item.state].extend(item.rows)

	state_presentation = {
		name: {"icon": icon, "style": style}
		for name, icon, style in frappe.get_all(
			"Workflow State", filters={"name": ("in", sorted(visible))}, fields=["name", "icon", "style"], as_list=True,
		)
	} if visible else {}
	now, timezone = now_datetime(), get_system_timezone()
	nodes: list[WorkflowDiagramNode] = [
		{
			"state": state,
			"column": compressed[columns[state]],
			"current": current.get(state, 0),
			"visited": state in entered,
			**state_presentation.get(state, {"icon": None, "style": None}),
			"segments": _stage_counts(tasks_by_state[state], now, timezone),
		}
		for state in columns if state in visible
	]
	return {
		"nodes": nodes,
		"edges": _edges(states, visible, adjacency, transition_rules),
		"hidden_current": sorted(set(current) - visible),
	}


@frappe.whitelist(methods=["GET"])
def get_workflow_diagram(doctype: str, name: str) -> WorkflowDiagramResponse:
	"""Return the overview of active Workflows for a readable source."""
	form_input: WorkflowDiagramFormInput = {"doctype": doctype, "name": name}
	source = _source(form_input["doctype"], form_input["name"])
	routes: list[WorkflowDiagramRoute] = []
	if _enabled():
		by_route = _group_routes(source, _source_scope(source))
		monitorable = set(permissions.get_monitorable_workflows()) if by_route else set()
		for key, processes in by_route.items():
			workflow = frappe.get_cached_doc("Workflow", processes[0].workflow)
			route: WorkflowDiagramRoute = {
				"key": key, "can_monitor": workflow.name in monitorable,
				**_workflow_graph(workflow, processes, _rounds(processes)),
			}
			if frappe.has_permission("Workflow", "read", doc=workflow):
				route["settings"] = {"name": workflow.name}
			routes.append(route)
	return {"routes": routes}


def _reference_labels(source, references: list) -> dict:
	if len(references) == 1 and references[0] is source:
		return {}
	labels = {(doc.doctype, doc.name): doc.name for doc in references}
	paths = frappe.get_hooks("workflow_approval_diagram_reference_labels", default={}).get(source.doctype)
	if paths:
		for doc in references:
			doc.apply_fieldlevel_read_permissions()
		with permissions._quiet_permission_checks():
			configured = frappe.get_attr(paths[-1])(source, references) or {}
		labels.update({key: configured[key[1]] for key in labels if configured.get(key[1])})
	return labels


def _history_cursor(cursor: str | None) -> tuple[datetime, str, str] | None:
	if not cursor:
		return None
	try:
		order = json.loads(cursor)
		if not isinstance(order, list) or len(order) != 3 or not all(isinstance(value, str) for value in order):
			raise ValueError
		opened_at = datetime.fromisoformat(order[0])
		if opened_at.tzinfo is not None or not order[1] or not order[2]:
			raise ValueError
		return opened_at, order[1], order[2]
	except (TypeError, ValueError):
		frappe.throw(_("Invalid workflow history page"))


def _state_task_query(processes: list[frappe._dict], state_names: list[str]):
	task = frappe.qb.DocType("Workflow Task")
	process = frappe.qb.DocType(service.PROCESS)
	# State labels use the same exact spelling as the graph and localization map.
	stored_state = Cast(task.workflow_state, "BINARY") if frappe.db.db_type == "mariadb" else task.workflow_state
	return task, (
		frappe.qb.from_(task)
		.join(process)
		.on(
			(task.workflow_process == process.name)
			& (task.workflow == process.workflow)
			& (task.reference_doctype == process.reference_doctype)
			& (task.reference_name == process.reference_name)
			& (task.source_created_at == process.source_created_at)
		)
		.where(task.workflow_process.isin([row.name for row in processes]))
		.where(task.workflow == processes[0].workflow)
		.where(stored_state.isin(state_names))
		.where(task.approval_round_id != "")
		.where(task.creation.isnotnull())
	)


def _round_task_rows(task, query) -> dict[tuple[str, str], list[frappe._dict]]:
	rows = (
		query.select(*(task[field] for field in ASSIGNMENT_FIELDS))
		.orderby(task.creation, task.name)
		.run(as_dict=True)
	)
	groups = defaultdict(list)
	for row in rows:
		groups[(row.approval_round_id, row.workflow_process)].append(row)
	return groups


def _history_page(task, query, cursor: tuple[datetime, str, str] | None) -> tuple[list[list[frappe._dict]], str | None]:
	opened_at = Min(task.creation)
	round_id, process_id = task.approval_round_id, task.workflow_process
	keys = (
		query.select(opened_at.as_("opened_at"), round_id, process_id)
		.groupby(round_id, process_id)
		.orderby(opened_at, round_id, process_id, order=frappe.qb.desc)
		.limit(ROUND_PAGE_SIZE + 1)
	)
	if cursor:
		before, before_round, before_process = cursor
		keys = keys.having(
			(opened_at < before)
			| (
				(opened_at == before)
				& ((round_id < before_round) | ((round_id == before_round) & (process_id < before_process)))
			)
		)
	result = keys.run(as_dict=True)
	if not result:
		return [], None
	page = result[:ROUND_PAGE_SIZE]
	last = page[-1]
	next_cursor = None
	if len(result) > ROUND_PAGE_SIZE:
		next_cursor = json.dumps([
			get_datetime(last.opened_at).isoformat(timespec="microseconds"), last.approval_round_id, last.workflow_process,
		])
	selected = [(key.approval_round_id, key.workflow_process) for key in page]
	rows = _round_task_rows(task, query.where(frappe.qb.terms.Tuple(round_id, process_id).isin(selected)))
	return [rows[key] for key in selected if key in rows], next_cursor


def _current_round_rows(task, query, current_processes: set[str]) -> list[list[frappe._dict]]:
	if not current_processes:
		return []
	scope = query.where(task.workflow_process.isin(sorted(current_processes)))
	round_id, process_id = task.approval_round_id, task.workflow_process
	active = (
		scope.select(round_id, process_id)
		.where(task.round_status.isin(ACTIVE_ROUND_STATUSES))
	)
	groups = _round_task_rows(task, scope.where(frappe.qb.terms.Tuple(round_id, process_id).isin(active)))
	return sorted(
		(rows for rows in groups.values() if rows[0].round_status in ACTIVE_ROUND_STATUSES),
		key=lambda rows: (get_datetime(rows[0].creation), rows[0].approval_round_id, rows[0].workflow_process),
		reverse=True,
	)


def _user_names(rows: list[frappe._dict]) -> dict[str, str]:
	users = {
		value for row in rows for field in ("approver", "performed_by", "performed_as")
		if (value := row.get(field))
	}
	return dict(frappe.get_all(
		"User", filters={"name": ("in", sorted(users))}, fields=["name", "full_name"], as_list=True,
	)) if users else {}


@frappe.whitelist(methods=["GET"])
def get_workflow_state_details(
	doctype: str, name: str, route_key: str, state: str, cursor: str | None = None,
) -> WorkflowStateDetailsResponse | WorkflowStateDetailsStaleResponse:
	"""Return complete current rounds and a page of history for an authorized Workflow state."""
	form_input: WorkflowStateDetailsFormInput = dict(doctype=doctype, name=name, route_key=route_key, state=state, cursor=cursor)
	source = _source(form_input["doctype"], form_input["name"])
	if not _enabled():
		return {"stale": True}
	references = _source_scope(source)
	processes = _group_routes(source, references).get(form_input["route_key"])
	if not processes:
		return {"stale": True}
	if processes[0].workflow not in permissions.get_monitorable_workflows():
		raise frappe.PermissionError

	state = form_input["state"]
	if not state:
		return {"stale": True}
	workflow = frappe.get_cached_doc("Workflow", processes[0].workflow)
	state_names = localization.stored_state_names(workflow.name, state)
	task, query = _state_task_query(processes, state_names)
	visible = state in _mandatory_states(workflow) or any(state in _entered_states(row) for row in processes)
	if not visible and (not state_names or not query.select(task.name).limit(1).run()):
		return {"stale": True}

	before = _history_cursor(form_input.get("cursor"))
	if not state_names:
		return {"tasks": [], "current_rounds": [], "rounds": [], "cursor": None}
	current_processes = {
		row.name for row in processes if localization.state_name(row.workflow, row.current_state) == state
	}
	page, next_cursor = _history_page(task, query, before)
	current = _current_round_rows(task, query, current_processes) if before is None else []
	names = _user_names([
		*(row for rows in current for row in rows),
		*(row for rows in page for row in rows if row.status != "Working"),
	])
	labels = _reference_labels(source, references)
	now, timezone = now_datetime(), get_system_timezone()

	def person(user):
		return (names.get(user) or user) if user else None

	def project_row(row, round_status: str | None) -> WorkflowStateTask:
		return {
			"assignee": person(row.approver),
			"reference": labels.get((row.reference_doctype, row.reference_name)),
			"status": row.status,
			"round_status": round_status,
			"deadline": row.deadline_due_at,
			"deadline_status": task_deadline_status(row, now=now, site_timezone=timezone),
			"decision": localization.action_name(workflow.name, row.action),
			"next_state": localization.state_name(workflow.name, row.next_state),
			"at": row.completed_at or row.cancelled_at,
			"performed_by": person(row.performed_by) if row.performed_by != row.approver else None,
			"performed_as": person(row.performed_as) if row.performed_as != row.performed_by else None,
			"completion_source": row.completion_source,
			"comment": row.vote_comment,
		}

	def round_metadata(first) -> WorkflowStateRoundMetadata:
		reference = (first.reference_doctype, first.reference_name)
		return {
			"id": first.approval_round_id,
			"opened_at": get_datetime(first.creation),
			"status": first.round_status,
			"reference": labels.get(reference),
			"reference_key": first.reference_name if reference in labels else None,
			"current": first.workflow_process in current_processes and first.round_status in ACTIVE_ROUND_STATUSES,
		}

	current_rounds: list[WorkflowStateCurrentRound] = [
		{
			**round_metadata(rows[0]),
			"tasks": [project_row(row, row.round_status) for row in rows],
		}
		for rows in current
	]
	rounds: list[WorkflowStateRound] = [
		{
			**round_metadata(rows[0]),
			"votes": [project_row(row, rows[0].round_status) for row in rows if row.status != "Working"],
		}
		for rows in page
	]
	return {
		"tasks": [
			row for item in current_rounds for row in item["tasks"]
			if row["status"] == "Working" and row["round_status"] in ACTIVE_ROUND_STATUSES
		],
		"current_rounds": current_rounds,
		"rounds": rounds,
		"cursor": next_cursor,
	}
