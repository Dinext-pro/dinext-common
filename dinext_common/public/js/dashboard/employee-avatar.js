export function employeeAvatar(name, photo) {
	const avatar = document.createElement("span");
	avatar.className = "avatar avatar-small portal-employee-avatar";
	avatar.setAttribute("aria-hidden", "true");
	const initials = document.createElement("span");
	initials.className = "avatar-frame standard-image";
	initials.textContent = frappe.get_abbr(name);
	avatar.append(initials);

	if (photo) {
		const image = document.createElement("img");
		image.className = "avatar-frame";
		image.alt = "";
		image.decoding = "async";
		image.addEventListener("load", () => initials.replaceWith(image), { once: true });
		image.src = photo;
	}
	return avatar;
}

export function employeeLabel(name, photo, content = document.createTextNode(name || "")) {
	const label = document.createElement("span");
	label.className = "portal-employee-label";
	label.append(employeeAvatar(name, photo));
	if (content) label.append(content);
	return label;
}
