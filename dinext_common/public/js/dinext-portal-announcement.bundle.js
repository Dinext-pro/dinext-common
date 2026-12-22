import { tintForeground } from "./portal/publication_tint";

(() => {
	let started = false;

	function start() {
		if (started || !frappe.boot?.dinext_live_announcements) return;
		const navbar = document.querySelector(".sticky-top > header.navbar");
		const desk = document.getElementById("body");
		if (!navbar || !desk) return;
		started = true;

		const banner = document.createElement("div");
		banner.className = "announcement-widget form-message p-2 m-0 bg-warning-light hidden";
		banner.dataset.dinextLiveAnnouncement = "";
		banner.setAttribute("role", "status");

		const body = document.createElement("div");
		body.className = "container d-flex justify-content-between align-items-center";
		const link = document.createElement("a");
		link.className = "text-break";
		const close = document.createElement("button");
		close.type = "button";
		close.className = "btn btn-xs btn-default ml-2";
		close.setAttribute("aria-label", __("Dismiss announcement"));
		close.innerHTML = frappe.utils.icon("close", "sm");
		body.append(link, close);
		banner.append(body);
		navbar.after(banner);

		// Desk sizes its workspace and sticky headings using this variable.
		const header = navbar.parentElement;
		new ResizeObserver(() => {
			if (banner.offsetHeight) {
				desk.style.setProperty("--navbar-height", `${header.getBoundingClientRect().height}px`);
			} else {
				desk.style.removeProperty("--navbar-height");
			}
		}).observe(header);

		const dismissalKey = "dinext-desk-announcement:" + frappe.session.user;
		let dismissed = localStorage.getItem(dismissalKey);
		let revision;
		let sequence = 0;
		let expiryTimer;

		function setTint(color) {
			const foreground = tintForeground(color);
			banner.style.setProperty("--dx-announcement-bg", foreground ? color : "");
			banner.style.setProperty("--dx-announcement-fg", foreground || "");
			banner.toggleAttribute("data-announcement-tinted", Boolean(foreground));
		}

		function hide() {
			banner.classList.add("hidden");
			link.removeAttribute("href");
			link.textContent = "";
			setTint();
		}

		function render(item) {
			clearTimeout(expiryTimer);
			revision = item?.version;
			const expiresIn = Number.isFinite(item?.expires_in) ? item.expires_in : null;
			if (!item || (expiresIn !== null && expiresIn <= 0) || !item.route?.startsWith("/app/")) {
				hide();
				return;
			}
			if (expiresIn !== null) {
				expiryTimer = setTimeout(() => {
					hide();
					refresh();
				}, Math.min(2147483647, expiresIn * 1000));
			}
			if (dismissed === revision) {
				hide();
				return;
			}
			link.textContent = item.headline;
			link.href = item.route;
			setTint(item.background_color);
			banner.classList.remove("hidden");
		}

		async function refresh() {
			if (document.hidden) return;
			const request = ++sequence;
			try {
				const response = await frappe.call({
					method: "dinext_common.portal.announcements.current",
					type: "GET",
					quiet: true,
				});
				if (request === sequence) render(response.message);
			} catch {
				if (request === sequence) hide();
			}
		}

		close.addEventListener("click", () => {
			dismissed = revision;
			localStorage.setItem(dismissalKey, dismissed);
			hide();
		});
		window.addEventListener("storage", (event) => {
			if (event.key === dismissalKey) {
				dismissed = event.newValue;
				if (dismissed === revision) hide();
			}
		});
		const refreshSoon = frappe.utils.debounce(refresh, 100);
		frappe.realtime.on("dinext_desk_announcement_changed", refreshSoon);
		frappe.realtime.on("connect", refreshSoon);
		document.addEventListener("visibilitychange", refreshSoon);
		window.addEventListener("online", refreshSoon);
		window.setInterval(refreshSoon, 30000);
		refresh();
	}

	$(document).one("app_ready", start);
	$(start);
})();
