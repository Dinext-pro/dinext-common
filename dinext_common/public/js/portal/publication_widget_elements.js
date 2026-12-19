export function node(parent, tag, text, classes = "") {
	const child = document.createElement(tag);
	child.className = classes;
	child.textContent = text ?? "";
	parent.append(child);
	return child;
}

export function action(parent, title, route, filters = {}, classes = "btn btn-link btn-xs text-left text-wrap") {
	const button = node(parent, "button", title, classes);
	button.type = "button";
	button.addEventListener("click", () => {
		frappe.route_options = { ...filters };
		frappe.set_route(route);
	});
	return button;
}
