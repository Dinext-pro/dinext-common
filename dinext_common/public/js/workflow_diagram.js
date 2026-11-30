(() => {
	const methods = "dinext_common.workflow_approval.diagram";
	const taskOutcomes = [
		["on_time", "Completed on time"],
		["late", "Completed after deadline"],
		["completed", "Completed without deadline assessment"],
		["overdue", "Waiting past deadline"],
		["waiting", "Waiting"],
	];
	const segments = [
		["completed", "Completed"],
		["late", "Completed after deadline"],
		["overdue", "Waiting past deadline"],
		["waiting", "Waiting"],
	];
	const svgNamespace = "http://www.w3.org/2000/svg";
	const desktopArrows = window.matchMedia("(min-width: 576px) and (hover: hover) and (pointer: fine)");
	let activeDialog;
	let nextDiagram = 0;
	let nextIconFilter = 0;

	function element(tag, className, text) {
		const node = document.createElement(tag);
		if (className) node.className = className;
		if (text != null) node.textContent = text;
		return node;
	}

	function svg(tag, attributes) {
		const node = document.createElementNS(svgNamespace, tag);
		for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
		return node;
	}

	function button(text, className, handler) {
		const node = element("button", className, text);
		node.type = "button";
		node.addEventListener("click", handler);
		return node;
	}

	function notice(text, action) {
		const node = element("div", "dinext-diagram-notice", text);
		node.setAttribute("role", "status");
		if (action) node.append(button(__("Retry"), "btn btn-default btn-sm", action));
		return node;
	}

	function date(value) {
		return value ? frappe.datetime.str_to_user(value) : "—";
	}

	function ringStyle(values) {
		const total = segments.reduce((sum, [key]) => sum + values[key], 0);
		if (!total) return "";
		let offset = 0;
		return `conic-gradient(${segments.filter(([key]) => values[key]).map(([key]) => {
			const start = offset * 100 / total;
			offset += values[key];
			return `var(--diagram-${key}) ${start}% ${offset * 100 / total}%`;
		}).join(", ")})`;
	}

	function tintIcon(icon) {
		// Recolor the rendered shape, including sprite icons with fixed fills.
		const id = `dinext-diagram-icon-${++nextIconFilter}`;
		const filter = svg("filter", { id, "color-interpolation-filters": "sRGB" });
		filter.append(
			svg("feFlood", { "flood-color": "currentColor" }),
			svg("feComposite", { in2: "SourceGraphic", operator: "in" }),
		);
		icon.prepend(filter);
		icon.style.filter = `url(#${id})`;
	}

	function stageNode(stage, select) {
		const counts = stage.segments;
		const completed = counts.on_time + counts.completed;
		const done = completed + counts.late;
		const total = done + counts.waiting + counts.overdue;
		const label = __(stage.state);
		const totals = total ? __("{0} of {1} tasks completed", [done, total]) : __("No tasks in this status");
		const caption = [
			label,
			stage.current ? __("Current status") : "",
			totals,
			...taskOutcomes.filter(([key]) => counts[key]).map(([key, text]) => `${__(text)} (${counts[key]})`),
		].filter(Boolean).join(" · ");

		const node = select
			? button(null, "dinext-diagram-node", () => select(stage.state))
			: element("div", "dinext-diagram-node");
		node.dataset.state = stage.state;
		node.dataset.current = String(Boolean(stage.current));
		node.dataset.visited = String(Boolean(stage.visited));
		if (select) node.setAttribute("aria-pressed", "false");
		else node.setAttribute("role", "img");
		node.setAttribute("aria-label", caption);
		node.title = caption;

		const ring = element("span", "dinext-diagram-ring");
		const background = ringStyle({ ...counts, completed });
		if (background) ring.style.backgroundImage = background;
		const center = element("span", "dinext-diagram-center");
		center.dataset.workflowStyle = String(stage.style || "").trim().toLowerCase();
		const icon = stage.icon && /^[a-z0-9_-]+$/i.test(stage.icon) && document.getElementById(`icon-${stage.icon}`)
			? stage.icon : "file";
		center.innerHTML = frappe.utils.icon(icon, "md");
		tintIcon(center.firstElementChild);
		center.setAttribute("aria-hidden", "true");
		ring.append(center);
		node.append(ring, element("span", "dinext-diagram-node-label", label));
		return node;
	}

	function ruleText(rule) {
		const policy = rule.policy === "Minimum" ? __("Minimum {0}", [rule.minimum], "Workflow approval policy")
			: rule.policy === "All" ? __("All", null, "Workflow approval policy")
				: __("Any", null, "Workflow approval policy");
		return `${policy} · ${__(rule.role)}`;
	}

	function transitionTooltip(host) {
		const tooltip = element("ul", "dinext-diagram-edge-tooltip");
		tooltip.setAttribute("role", "tooltip");
		tooltip.hidden = true;
		host.append(tooltip);
		let closeTimer;
		const stopTimer = () => clearTimeout(closeTimer);
		const hide = () => {
			stopTimer();
			tooltip.hidden = true;
		};
		const leave = () => {
			stopTimer();
			closeTimer = setTimeout(hide, 160);
		};
		function show(lines, x, y) {
			if (!desktopArrows.matches) return;
			stopTimer();
			tooltip.replaceChildren(...lines.map(text => element("li", "dinext-diagram-edge-rule", text)));
			tooltip.hidden = false;
			const margin = 8;
			const left = Math.max(margin, Math.min(x + 12, window.innerWidth - tooltip.offsetWidth - margin));
			const below = y + 12;
			const top = below + tooltip.offsetHeight <= window.innerHeight - margin
				? below : Math.max(margin, y - tooltip.offsetHeight - margin);
			tooltip.style.left = `${left}px`;
			tooltip.style.top = `${top}px`;
		}
		tooltip.addEventListener("pointerenter", stopTimer);
		tooltip.addEventListener("pointerleave", hide);
		host.addEventListener("scroll", event => {
			if (event.target !== tooltip) hide();
		}, true);
		return { show, hide, leave };
	}

	function arrowTarget(edge, path, tooltip, label, descriptionId) {
		const lines = edge.rules.map(ruleText);
		const description = svg("desc", { id: descriptionId });
		description.textContent = lines.join(". ");
		const target = svg("path", {
			d: path, tabindex: 0, role: "img", "aria-label": label, "aria-describedby": descriptionId,
			"data-from": edge.from, "data-to": edge.to,
		});
		target.classList.add("dinext-diagram-edge-target");
		target.append(description);
		target.addEventListener("pointerenter", event => {
			if (event.pointerType === "mouse") tooltip.show(lines, event.clientX, event.clientY);
		});
		target.addEventListener("pointerleave", () => {
			if (document.activeElement !== target) tooltip.leave();
		});
		target.addEventListener("focus", () => {
			const point = target.getPointAtLength(target.getTotalLength() / 2).matrixTransform(target.getScreenCTM());
			tooltip.show(lines, point.x, point.y);
		});
		target.addEventListener("blur", tooltip.hide);
		return target;
	}

	function connectors(routes, positions, { width, height, bottom, radius, columnWidth, compact }, diagramId, tooltip) {
		const drawing = svg("svg", { width, height, viewBox: `0 0 ${width} ${height}` });
		drawing.classList.add("dinext-diagram-edges");
		const arrowId = `dinext-diagram-arrow-${diagramId}`;
		const markerSize = compact ? 5 : 7;
		const arrow = svg("marker", {
			id: arrowId, viewBox: "0 0 8 8", refX: 7, refY: 4,
			markerWidth: markerSize, markerHeight: markerSize, orient: "auto",
		});
		arrow.append(svg("path", { d: "M 1 1 L 7 4 L 1 7" }));
		const defs = svg("defs", {});
		defs.append(arrow);
		drawing.append(defs);

		let returnLane = 0;
		const gap = radius + (compact ? 12 : 16);
		const returnGutter = compact ? columnWidth / 2 : 84;
		const cornerRadius = compact ? Math.min(8, returnGutter - gap) : 12;
		for (const [index, edge] of routes.entries()) {
			const from = positions.get(edge.from);
			const to = positions.get(edge.to);
			let path;
			if (to.x - from.x > columnWidth) {
				const start = from.x + gap;
				const end = to.x - gap;
				const bend = compact ? 12 : 20;
				const departure = start + bend;
				const approach = end - bend;
				const rail = 10;
				path = `M ${start} ${from.y} C ${departure} ${from.y}, ${start} ${rail}, ${departure} ${rail}`
					+ ` H ${approach} C ${end} ${rail}, ${approach} ${to.y}, ${end} ${to.y}`;
			} else if (from.x < to.x) {
				const middle = (from.x + to.x) / 2;
				path = `M ${from.x + gap} ${from.y} C ${middle} ${from.y}, ${middle} ${to.y}, ${to.x - gap} ${to.y}`;
			} else if (edge.from === edge.to) {
				const startX = from.x + (compact ? 18 : 24);
				const startY = from.y - (compact ? 31 : 42);
				const upperX = from.x + (compact ? 42 : 70);
				const upperY = from.y - (compact ? 48 : 64);
				const sideX = from.x + (compact ? 50 : 100);
				path = `M ${startX} ${startY} C ${upperX} ${upperY}, ${sideX} ${from.y - 1}, ${from.x + gap} ${from.y - 1}`;
			} else if (from.x === to.x) {
				const side = from.x + (compact ? returnGutter + 3 : (from.y < to.y ? 112 : 91));
				path = `M ${from.x + gap} ${from.y} C ${side} ${from.y}, ${side} ${to.y}, ${to.x + gap} ${to.y}`;
			} else {
				const rail = bottom + 13 * returnLane++;
				const departure = from.x + returnGutter;
				const approach = to.x - returnGutter;
				path = [
					`M ${from.x + gap} ${from.y} H ${departure - cornerRadius}`,
					`Q ${departure} ${from.y} ${departure} ${from.y + cornerRadius}`,
					`V ${rail - cornerRadius} Q ${departure} ${rail} ${departure - cornerRadius} ${rail}`,
					`H ${approach + cornerRadius} Q ${approach} ${rail} ${approach} ${rail - cornerRadius}`,
					`V ${to.y + cornerRadius} Q ${approach} ${to.y} ${approach + cornerRadius} ${to.y}`,
					`H ${to.x - gap}`,
				].join(" ");
			}
			const line = svg("path", { d: path, "marker-end": `url(#${arrowId})`, "aria-hidden": "true" });
			line.classList.add("dinext-diagram-edge");
			if (edge.indirect) line.classList.add("dinext-diagram-edge-indirect");
			if (from.x >= to.x) line.classList.add("dinext-diagram-edge-return");
			const title = svg("title", {});
			title.textContent = edge.indirect ? __("Via a hidden status") : `${__(edge.from)} → ${__(edge.to)}`;
			line.append(title);
			drawing.append(line);
			if (edge.rules?.length) drawing.append(arrowTarget(
				edge, path, tooltip, `${__(edge.from)} → ${__(edge.to)}`, `dinext-diagram-edge-rules-${diagramId}-${index}`,
			));
		}
		return drawing;
	}

	function graph(route, select, tooltip) {
		const scroll = element("div", "dinext-diagram-scroll");
		scroll.setAttribute("aria-label", __("Workflow diagram"));
		const diagram = element("div", "dinext-diagram-canvas");
		scroll.append(diagram);
		const columns = new Map();
		for (const stage of route.nodes) {
			if (!columns.has(stage.column)) columns.set(stage.column, []);
			columns.get(stage.column).push(stageNode(stage, select));
		}
		for (const nodes of columns.values()) diagram.append(...nodes);
		const rows = Math.max(...Array.from(columns.values(), column => column.length));
		const columnByState = new Map(route.nodes.map(stage => [stage.state, stage.column]));
		const returns = route.edges.filter(edge => columnByState.get(edge.from) > columnByState.get(edge.to)).length;
		const diagramId = ++nextDiagram;
		let lastWidth;
		let edges;

		function layout() {
			const availableWidth = scroll.clientWidth;
			if (!availableWidth || availableWidth === lastWidth) return;
			lastWidth = availableWidth;

			const wideInset = 103;
			const wideColumnWidth = 176;
			const compact = availableWidth < 2 * (wideInset + wideColumnWidth);
			// Leave three pixels on each side of the outer return paths.
			const sidePadding = 3;
			const columnWidth = compact
				? Math.min(108, Math.max(82, Math.floor((availableWidth - 2 * sidePadding) / 3)))
				: wideColumnWidth;
			const inset = compact ? columnWidth / 2 + sidePadding : wideInset;
			const radius = compact ? 24 : 32;
			const top = compact ? 45 : 56;
			const width = 2 * inset + (columns.size - 1) * columnWidth;

			diagram.classList.toggle("dinext-diagram-canvas-compact", compact);
			diagram.style.setProperty("--diagram-ring-size", `${radius * 2}px`);
			diagram.style.setProperty("--diagram-node-width", `${compact ? columnWidth - 3 : 154}px`);
			diagram.style.width = `${width}px`;
			const tallestNode = Math.max(...Array.from(diagram.querySelectorAll(".dinext-diagram-node"), node => node.offsetHeight));
			const rowHeight = Math.max(compact ? 104 : 130, tallestNode + 16);
			const bottom = Math.max(compact ? 116 : 150, top - radius + tallestNode + 12) + (rows - 1) * rowHeight;
			const height = bottom + (compact ? 16 : 24) + Math.max(0, returns - 1) * 13;
			diagram.style.height = `${height}px`;
			const positions = new Map();
			for (const [column, nodes] of columns) {
				for (const [index, node] of nodes.entries()) {
					const x = inset + column * columnWidth;
					const y = top + (index + (rows - nodes.length) / 2) * rowHeight;
					positions.set(node.dataset.state, { x, y });
					node.style.left = `${x}px`;
					node.style.top = `${y - radius}px`;
				}
			}
			const drawing = connectors(
				route.edges, positions, { width, height, bottom, radius, columnWidth, compact }, diagramId, tooltip,
			);
			tooltip.hide();
			if (edges) edges.replaceWith(drawing);
			else diagram.prepend(drawing);
			edges = drawing;
		}

		return { scroll, layout };
	}

	function legend(route) {
		const node = element("ul", "dinext-diagram-legend");
		for (const [key, text] of segments) {
			const item = element("li", null, __(text));
			item.dataset.segment = key;
			node.append(item);
		}
		if (route.edges.some(edge => edge.indirect)) {
			node.append(element("li", "dinext-diagram-indirect-legend", __("Via a hidden status")));
		}
		return node;
	}

	function deadline(row) {
		if (row.deadline_status === "Not Applicable") return "—";
		if (row.deadline_status === "Error") return __("Deadline could not be calculated");
		if (!row.deadline) return "—";
		const suffix = {
			"On Time": __("Completed on time"),
			"Completed Late": __("Completed after deadline"),
			"Overdue": __("Waiting past deadline"),
		}[row.deadline_status];
		return [date(row.deadline), suffix].filter(Boolean).join(" · ");
	}

	function renderTaskStatus(cell, row, compact) {
		cell.className = "dinext-diagram-task-status";
		if (row.status === "Completed" && row.decision) {
			cell.innerHTML = frappe.dinext.workflowTransitionLabel(
				{ action: row.decision, next_state: row.next_state }, __(row.decision, null, "Workflow"),
			);
		} else {
			const status = row.status === "Working" ? "Waiting" : row.status;
			cell.textContent = status ? __(status) : "—";
		}
		const onBehalfOf = row.performed_by && row.performed_as ? __("On behalf of {0}", [row.performed_as]) : "";
		const automatic = ["Automatic Unchanged", "Carried"].includes(row.completion_source)
			? __(row.completion_source) : "";
		const actor = [row.performed_by, onBehalfOf, automatic].filter(Boolean).join(" · ");
		if (actor) cell.append(element("div", null, actor));
		if (row.comment) cell.append(element("div", "dinext-diagram-task-comment", row.comment));
		if (compact && row.at) cell.append(element("div", "dinext-diagram-task-date", date(row.at)));
	}

	function approvalHistory(compact) {
		const columns = ["Responsible", "Status"];
		if (!compact) columns.push("Decision date");
		columns.push("Deadline");
		const table = element("table", "table table-bordered dinext-diagram-table");
		table.classList.toggle("dinext-diagram-table-compact", compact);
		table.setAttribute("aria-label", __("Approval rounds"));
		const header = table.createTHead().insertRow();
		const groups = new Map();
		const pastRoundsByPosition = new Map();
		const rendered = new Set();
		for (const label of columns) {
			const cell = element("th", null, __(label));
			cell.scope = "col";
			header.append(cell);
		}

		function appendHeading(body, label, className) {
			const line = body.insertRow();
			const cell = element("th", className, label);
			cell.colSpan = columns.length;
			line.append(cell);
			return line;
		}

		function appendRoundHeading(body, title, current) {
			const heading = appendHeading(body, title, "dinext-diagram-round-title");
			heading.className = "dinext-diagram-round";
			heading.dataset.current = String(current);
			heading.classList.toggle("dinext-diagram-past-round", !current);
			heading.cells[0].scope = "rowgroup";
		}

		function bodyFor(round) {
			const details = [date(round.opened_at), round.status ? __(round.status) : ""].filter(Boolean).join(" · ");
			if (!compact) {
				const body = table.createTBody();
				const title = round.current ? `${__("Current round")} · ${details}` : details;
				appendRoundHeading(body, title, round.current);
				return body;
			}
			const position = round.reference_key;
			const number = round.current ? 0 : (pastRoundsByPosition.get(position) ?? 0) + 1;
			if (!round.current) pastRoundsByPosition.set(position, number);
			if (!groups.has(number)) {
				const body = table.createTBody();
				body.className = "dinext-diagram-round-group";
				body.dataset.round = number;
				const title = round.current ? __("Current round")
					: number === 1 ? __("Previous round") : __("Earlier round {0}", [number]);
				appendRoundHeading(body, title, round.current);
				groups.set(number, body);
			}
			const body = groups.get(number);
			const heading = appendHeading(body, round.reference, "dinext-diagram-position-title");
			heading.className = "dinext-diagram-position";
			heading.dataset.reference = position;
			heading.classList.toggle("dinext-diagram-past-round", !round.current);
			heading.cells[0].append(element("small", "dinext-diagram-position-round", details));
			return body;
		}

		function appendRounds(rounds) {
			for (const round of rounds) {
				const key = JSON.stringify([round.reference_key, round.id]);
				if (rendered.has(key)) continue;
				rendered.add(key);
				const body = bodyFor(round);
				const past = !round.current;
				const tasks = round.tasks ?? round.votes;
				if (!tasks.length) {
					const line = body.insertRow();
					line.classList.toggle("dinext-diagram-past-round", past);
					const cell = line.insertCell();
					cell.colSpan = columns.length;
					cell.textContent = __("No decisions in this round");
				}
				for (const row of tasks) {
					const line = body.insertRow();
					line.className = "dinext-diagram-task";
					line.dataset.status = row.status || "";
					line.classList.toggle("dinext-diagram-past-round", past);
					line.insertCell().textContent = row.assignee || "—";
					renderTaskStatus(line.insertCell(), row, compact);
					if (!compact) line.insertCell().textContent = date(row.at);
					line.insertCell().textContent = deadline(row);
				}
			}
		}

		return { table, appendRounds };
	}

	function showWorkflowDiagram(frm, target) {
		if (activeDialog?.target.isCurrent()) return;
		activeDialog?.dialog.hide();
		const trigger = document.activeElement;
		const dialog = new frappe.ui.Dialog({
			title: __("Workflow diagram"),
			size: "extra-large",
			fields: [{ fieldtype: "HTML", fieldname: "diagram" }],
		});
		const instance = { dialog, target };
		activeDialog = instance;
		let layoutObserver;
		dialog.$wrapper.addClass("dinext-workflow-diagram-dialog");
		const tooltip = transitionTooltip(dialog.$wrapper[0]);
		dialog.$wrapper.one("hidden.bs.modal", () => {
			layoutObserver?.disconnect();
			tooltip.hide();
			dialog.$wrapper.remove();
			if (activeDialog === instance) activeDialog = null;
			if (!activeDialog && target.isCurrent() && trigger?.isConnected) trigger.focus();
		});
		const root = dialog.fields_dict.diagram.$wrapper[0];
		const identity = { doctype: frm.doc.doctype, name: target.name };
		const alive = () => activeDialog === instance && target.isCurrent();
		let selection = 0;
		let routes = [];

		async function request(method, args) {
			const response = await frappe.call({
				method: `${methods}.${method}`, args: { ...identity, ...args }, type: "GET", silent: true,
			});
			return response.message;
		}

		async function load(refreshed = false) {
			selection += 1;
			const generation = selection;
			layoutObserver?.disconnect();
			tooltip.hide();
			root.replaceChildren(notice(__("Loading workflow diagram…")));
			try {
				const data = await request("get_workflow_diagram");
				if (!alive() || generation !== selection) return;
				routes = data.routes;
				if (!routes.length) {
					root.replaceChildren(notice(__("No active workflow process")));
					return;
				}
				render(0, refreshed);
			} catch {
				if (alive() && generation === selection) {
					root.replaceChildren(notice(__("Could not load the workflow diagram"), () => load(refreshed)));
				}
			}
		}

		function render(index, refreshed = false) {
			selection += 1;
			const route = routes[index];
			const details = route.can_monitor ? element("section", "dinext-diagram-details") : null;
			layoutObserver?.disconnect();
			tooltip.hide();
			root.replaceChildren();
			const header = element("div", "dinext-diagram-header");
			if (routes.length > 1) {
				const select = element("select", "form-control input-sm dinext-diagram-route");
				select.setAttribute("aria-label", __("Workflow route"));
				routes.forEach((item, number) => {
					const option = element("option", null, item.settings?.name || __("Route {0}", [number + 1]));
					option.value = number;
					option.selected = number === index;
					select.append(option);
				});
				select.addEventListener("change", () => render(Number(select.value)));
				header.append(select);
			}
			if (route.settings) {
				const name = route.settings.name;
				const link = element("a", "dinext-diagram-settings", name);
				link.href = frappe.utils.get_form_link("Workflow", name);
				link.title = __("Open workflow settings");
				link.target = "_blank";
				link.rel = "noopener";
				header.append(link);
			}
			if (header.childElementCount) root.append(header);
			if (refreshed && route.can_monitor) root.append(notice(__("The workflow process changed. Select a status again.")));
			if (route.hidden_current.length) {
				root.append(notice(__("Current status: {0}", [route.hidden_current.map(state => __(state)).join(", ")])));
			}
			if (!route.nodes.length) {
				root.append(notice(__("No visible workflow statuses")));
				return;
			}
			const { scroll, layout } = graph(route, details ? selectStatus : null, tooltip);
			root.append(scroll, legend(route), details || notice(__(
				"You need permission to monitor this Workflow to select a status and view tasks and history."
			)));
			layout();
			layoutObserver = new ResizeObserver(() => requestAnimationFrame(() => {
				if (scroll.isConnected) layout();
			}));
			layoutObserver.observe(scroll);

			function selectStatus(state) {
				const generation = ++selection;
				for (const node of scroll.querySelectorAll(".dinext-diagram-node")) {
					node.setAttribute("aria-pressed", String(node.dataset.state === state));
				}
				const history = element("div", "dinext-diagram-history");
				let approvalTable;
				loadDetails(null);

				async function loadDetails(cursor, pageButton) {
					if (!cursor) details.replaceChildren(notice(__("Loading approval history…")));
					if (pageButton) pageButton.disabled = true;
					try {
						const data = await request("get_workflow_state_details", { route_key: route.key, state, cursor });
						if (!alive() || generation !== selection) return;
						if (data.stale) {
							await load(true);
							return;
						}
						const pastRounds = data.rounds.filter(round => !round.current);
						if (!cursor) {
							const compact = [...data.current_rounds, ...data.rounds].some(round => round.reference_key);
							approvalTable = approvalHistory(compact);
							approvalTable.appendRounds(data.current_rounds);
							history.replaceChildren(data.current_rounds.length || pastRounds.length || data.cursor
								? approvalTable.table : notice(__("No approval rounds")));
							details.replaceChildren(
								element("h4", "dinext-diagram-detail-title", __(state)),
								history,
							);
						}
						pageButton?.remove();
						approvalTable.appendRounds(pastRounds);
						if (data.cursor) {
							const older = button(__("Show older rounds"), "btn btn-default btn-sm",
								() => loadDetails(data.cursor, older));
							history.append(older);
						}
					} catch (error) {
						if (!alive() || generation !== selection) return;
						if (error?.status === 403) {
							await load();
							return;
						}
						if (pageButton) {
							pageButton.disabled = false;
							frappe.show_alert({ message: __("Could not load approval history"), indicator: "red" });
						} else {
							details.replaceChildren(notice(__("Could not load approval history"), () => loadDetails(null)));
						}
					}
				}
			}
		}

		dialog.show();
		load();
	}

	frappe.router.on("change", () => {
		if (activeDialog && !activeDialog.target.isCurrent()) activeDialog.dialog.hide();
	});
	frappe.dinext.showWorkflowDiagram = showWorkflowDiagram;
})();
