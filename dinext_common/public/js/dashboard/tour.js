// Form Tour owns the steps, controls and saved progress. Bind only the active Desk dashboard.
let active;

function position(step) {
	const pop = step.popover?.node;
	if (!pop?.isConnected || !pop.getClientRects().length) return;
	const box = pop.getBoundingClientRect();
	const target = step.node.getBoundingClientRect();
	const margin = 12;
	const clamp = (value, max) => Math.max(margin, Math.min(value, max - margin));
	const x = clamp(box.left, innerWidth - box.width);
	let y = clamp(box.top, innerHeight - box.height);
	if (
		x < target.right &&
		x + box.width > target.left &&
		y < target.bottom + margin &&
		y + box.height > target.top - margin
	) {
		const above = target.top - box.height - 2 * margin;
		const below = target.bottom + 2 * margin;
		y = clamp(above >= margin ? above : below, innerHeight - box.height);
	}
	if (Math.abs(x - box.left) >= 1) pop.style.left = pop.offsetLeft + x - box.left + "px";
	if (Math.abs(y - box.top) >= 1) pop.style.top = pop.offsetTop + y - box.top + "px";
}

function connect() {
	const kit = dinext_common.ui_tour;
	kit?.patch();
	const proto = frappe.ui.OnboardingTour?.prototype;
	if (!kit || !proto || proto.dxDashboardSteps) return;
	const init = proto.init;
	const getStep = proto.get_step;
	const start = proto.start;
	// A manually launched tour can arrive before the last widget is ready.
	// Desk drops missing steps permanently when it builds the driver list.
	proto.init = async function (...args) {
		const state = active;
		if (state) {
			await state.ready;
			if (active !== state || !state.root.isConnected) return;
		}
		return init.apply(this, args);
	};
	proto.get_step = function (info, ...args) {
		const step = getStep.call(this, info, ...args);
		if (!active?.root.isConnected || !active.root.getClientRects().length) return step;
		// The source and kit mirror may both match the same metadata selector.
		if (info.element_selector?.includes("data-dinext-tour")) {
			const mirror = document
				.querySelector(".dinext-ui-tour-anchors")
				?.querySelector(info.element_selector);
			if (mirror && active.root.contains(kit.get_tour_source(mirror))) step.element = mirror;
		}
		if (step.element && !step.element.getClientRects().length) step.element = null;
		return step;
	};
	proto.start = function (index = 0) {
		if (!active?.root.isConnected || !active.root.getClientRects().length)
			return start.call(this, index);
		const state = active;
		state.driver = this.driver;
		const previous = this.driver.options.onHighlighted;
		const reset = this.driver.options.onReset;
		this.driver.options.onReset = (step) => {
			state.observer?.disconnect();
			reset?.(step);
		};
		this.driver.options.onHighlighted = (step) => {
			previous?.(step);
			state.observer?.disconnect();
			requestAnimationFrame(() => {
				if (active !== state || this.driver.getHighlightedElement() !== step) return;
				position(step);
				// Desk applies offsets after Driver mounts the popover.
				if (!step.popover?.node) return;
				state.observer = new MutationObserver(() => position(step));
				state.observer.observe(step.popover.node, { attributes: true, attributeFilter: ["style"] });
			});
		};
		return start.call(this, Math.max(0, Math.min(index, this.driver_steps.length - 1)));
	};
	proto.dxDashboardSteps = true;
	frappe.router.on("change", () => active?.stop());
}

export function bindTour(root, ready) {
	const kit = dinext_common.ui_tour;
	const sync = () => {
		kit?.sync_anchors(root);
		const step = state.driver?.getHighlightedElement();
		if (step) {
			state.driver.overlay.refresh();
			position(step);
		}
	};
	const resize = new ResizeObserver(sync);
	const state = {
		root,
		ready,
		stop() {
			if (active !== state) return;
			active = null;
			resize.disconnect();
			document.removeEventListener("scroll", sync, true);
			state.observer?.disconnect();
			if (state.driver?.getHighlightedElement()) state.driver.reset(true);
			kit?.clear_raised();
			kit?.clear_anchors(root);
		},
	};
	active?.stop();
	active = state;
	resize.observe(root);
	// Desk can add or dismiss a notice without changing the dashboard's own height.
	const header = document.querySelector(".sticky-top");
	if (header) resize.observe(header, { box: "border-box" });
	document.addEventListener("scroll", sync, true);
	if (frappe.ui.OnboardingTour) connect();
	else frappe.require("onboarding_tours.bundle.js", connect);
	return state.stop;
}
