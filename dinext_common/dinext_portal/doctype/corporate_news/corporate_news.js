(() => {
	const RATING_DOCTYPE = "Publication Rating";
	const FEEDBACK_METHOD = "dinext_common.portal.news_ratings.get_article_feedback";
	const localizedFooters = new WeakSet();

	// A new visit starts only after leaving this form, even when Desk reuses its cache.
	let displayed;
	function recordVisibleArticle(frm) {
		if (!frm.doc.__onload?.record_openings || frm.doc.docstatus !== 1) return;
		const name = frm.docname;
		const check = () => {
			const [view, type, current] = frappe.get_route();
			if (view !== "Form" || type !== frm.doctype || current !== name || window.cur_frm !== frm) return;
			if (document.hidden || displayed === name || !frm.$wrapper.is(":visible")) return;
			if (!frm.get_field("article").$wrapper.find(".control-value:visible").length) return;
			displayed = name;
			const bytes = crypto.getRandomValues(new Uint8Array(16));
			const visit = Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
			frappe.call({
				method: "dinext_common.portal.news_reports.record_opening",
				args: { publication: name, visit },
				quiet: true,
				freeze: false,
			}).catch(() => {});
		};
		requestAnimationFrame(check);
	}
	if (!frappe.ui.form.dinextNewsVisits) {
		frappe.ui.form.dinextNewsVisits = true;
		frappe.router.on("change", () => {
			const [view, type, current] = frappe.get_route();
			if (view !== "Form" || type !== "Corporate News" || current !== displayed) displayed = null;
		});
		document.addEventListener("visibilitychange", () => {
			if (!document.hidden && window.cur_frm?.doctype === "Corporate News") recordVisibleArticle(cur_frm);
		});
	}

	function localizeDiscussion(frm) {
		const context = "Corporate News Comment";
		const footer = frm.footer?.wrapper?.get(0);
		const everyone = __("Visible to everyone", null, context);
		if (!footer || everyone === "Visible to everyone" || localizedFooters.has(footer)) return;

		const labels = {
			"Visible to everyone": everyone,
			"Visible to mentioned": __("Visible to mentioned", null, context),
			"Visible to only you": __("Visible to only you", null, context),
			"Comment Visibility:": __("Comment Visibility", null, context),
			"Copy Link": __("Copy Link"),
			Delete: __("Delete"),
			Edit: __("Edit"),
		};
		const setText = (element, label) => {
			if (label && element.textContent.trim() !== label) element.textContent = label;
		};
		const updateLabels = () => {
			for (const option of footer.querySelectorAll(".comment-visibility-input option")) {
				setText(option, labels[option.value]);
			}
			for (const item of footer.querySelectorAll(".comment-select-group > span, .comment-actions .dropdown-item")) {
				setText(item, labels[item.textContent.trim()]);
			}
			for (const button of footer.querySelectorAll(".reply-btn")) {
				const text = [...button.childNodes].find(node =>
					node.nodeType === Node.TEXT_NODE && node.textContent.trim() === "Reply"
				);
				if (text && __("Reply") !== "Reply") text.textContent = " " + __("Reply");
			}
			for (const item of footer.querySelectorAll(".reply-container > .text-muted, .timeline-user")) {
				const title = item.textContent.trim();
				if (title.startsWith("Replying to ")) {
					setText(item, __("Replying to {0}", [title.slice("Replying to ".length)], context));
				} else if (title.endsWith(" commented .")) {
					const person = title.slice(0, -" commented .".length);
					setText(item, person === "You"
						? __("You commented", null, context)
						: __("{0} commented", [person], context));
				}
			}
		};
		localizedFooters.add(footer);
		updateLabels();
		new MutationObserver(updateLabels).observe(footer, { subtree: true, childList: true });
	}

	function localDate(value) {
		if (!value) return;
		const date = frappe.datetime.convert_to_user_tz(value, false);
		if (!date.isValid()) return;
		const label = new Intl.DateTimeFormat(frappe.boot.lang?.replace(/_/g, "-") || "en", {
			dateStyle: "long",
			timeZone: frappe.boot.time_zone?.user || Intl.DateTimeFormat().resolvedOptions().timeZone,
		}).format(date.toDate());
		return { datetime: date.format(), label };
	}

	function showDate(details, value) {
		const date = localDate(value);
		if (!date) return;
		$("<time>", {
			class: "dinext-news-date",
			datetime: date.datetime,
			text: __("Published {0}", [date.label]),
		}).appendTo(details);
	}

	function makeButton(parent, fieldname, label, click, primary = false) {
		const control = frappe.ui.form.make_control({
			parent: parent.get(0),
			df: { fieldtype: "Button", fieldname, label, click, primary, btn_size: "sm" },
			only_input: true,
			render_input: true,
		});
		control.refresh();
		return control.$input;
	}

	function scoreLabel(score) {
		return __("{0} out of 5", [format_number(score, null, 1)], "Publication Rating");
	}

	function addKeyboardRating(dialog) {
		const field = dialog.get_field("score");
		const input = $(field.input_area).find(".rating");
		const update = () => {
			const score = (field.get_value() || 0) * 5;
			input.attr({
				"aria-valuenow": score,
				"aria-valuetext": score ? scoreLabel(score) : __("Select a rating."),
			});
		};
		input.attr({
			role: "slider", tabindex: 0, "aria-label": field.df.label, "aria-valuemin": 0, "aria-valuemax": 5,
		});
		field.df.onchange = update;
		update();
		input.on("keydown", (event) => {
			const score = (field.get_value() || 0) * 5;
			const values = {
				ArrowRight: score + 0.5, ArrowUp: score + 0.5, ArrowLeft: score - 0.5, ArrowDown: score - 0.5,
				Home: 0.5, End: 5,
			};
			const value = values[event.key];
			if (value === undefined) return;
			event.preventDefault();
			field.set_value(Math.min(5, Math.max(0.5, value)) / 5);
		});
	}

	async function openReview(publication, feedback, onSave) {
		const { current, visibility } = feedback;
		const audience = visibility === "Public"
			? __("Everyone who can read the article can see your rating and feedback.")
			: __("Your rating and feedback are visible to you, the article author, the category owner and the Administrator.");
		let saving = false;
		const dialog = new frappe.ui.Dialog({
			title: current ? __("Edit review") : __("Rate publication"),
			fields: [
				{ fieldname: "score", fieldtype: "Rating", label: __("Rating", null, "Publication Rating"), reqd: 1,
					description: audience },
				{ fieldname: "feedback", fieldtype: "Small Text", label: __("Feedback", null, "Publication Rating") },
			],
			primary_action_label: __("Save"),
			async primary_action(values) {
				if (saving) return;
				if (!values.score) {
					frappe.msgprint(__("Select a rating."));
					return;
				}
				const review = { score: values.score, feedback: values.feedback || "" };
				saving = true;
				dialog.get_primary_btn().prop("disabled", true);
				try {
					if (current) {
						await frappe.xcall("frappe.client.set_value", {
							doctype: RATING_DOCTYPE, name: current.name, fieldname: review,
						});
					} else {
						await frappe.xcall("frappe.client.insert", {
							doc: { doctype: RATING_DOCTYPE, publication, ...review },
						});
					}
					dialog.hide();
					frappe.show_alert({ message: __("Review saved."), indicator: "green" });
					onSave();
				} catch {
					// Desk shows the server error while the dialog keeps the entered values.
				} finally {
					saving = false;
					dialog.get_primary_btn().prop("disabled", false);
				}
			},
		});
		dialog.$wrapper.addClass("dinext-news-review-dialog");
		await dialog.set_values({ score: current?.score ?? 0, feedback: current?.feedback ?? "" });
		addKeyboardRating(dialog);
		dialog.show();
	}

	function renderReview(item) {
		const card = $("<article>", { class: "dinext-news-review", "data-rating-name": item.name });
		$(frappe.get_avatar("avatar-small", item.author, item.avatar)).attr("aria-hidden", "true").appendTo(card);
		const content = $("<div>", { class: "dinext-news-review-content" }).appendTo(card);
		const head = $("<div>", { class: "dinext-news-review-head" }).appendTo(content);
		$("<strong>", { text: item.author }).appendTo(head);
		const date = localDate(item.creation);
		if (date) $("<time>", { datetime: date.datetime, text: date.label }).appendTo(head);
		$("<div>", { role: "img", "aria-label": scoreLabel(item.score * 5) })
			.html(frappe.form.formatters.Rating(item.score, {})).appendTo(content);
		if (item.feedback) $("<p>", { class: "dinext-news-review-text", text: item.feedback }).appendTo(content);
		return card;
	}

	function renderSummary(summary, target) {
		target.empty();
		if (!summary) return;
		if (!summary.count) {
			target.text(__("No visible ratings yet"));
			return;
		}
		$("<strong>", { class: "dinext-news-review-average", text: scoreLabel(summary.average) })
			.prepend(frappe.utils.icon("es-line-star", "md")).appendTo(target);
		const count = format_number(summary.count, null, 0);
		const form = new Intl.PluralRules(frappe.boot.lang?.replace(/_/g, "-") || "en").select(summary.count);
		const total = form === "one" ? __("{0} rating", [count]) : __("{0} ratings", [count], form === "few" ? "few" : null);
		$("<span>", { text: total })
			.appendTo(target);
	}

	function mountFeedback(frm) {
		if (!frappe.model.can_read(RATING_DOCTYPE) && !frm.doc.__onload?.corporate_news_can_rate) return;
		const publication = frm.doc.name;
		const panel = $("<section>", { class: "dinext-news-feedback", "aria-label": __("Ratings and reviews") })
			.prependTo(frm.footer.wrapper);
		const header = $("<div>", { class: "dinext-news-feedback-header" }).appendTo(panel);
		const intro = $("<div>").appendTo(header);
		$("<h2>", { text: __("Ratings and reviews") }).appendTo(intro);
		const summary = $("<div>", { class: "dinext-news-review-summary", "aria-live": "polite" }).appendTo(intro);
		const actions = $("<div>").appendTo(header);
		const reviews = $("<div>", { class: "dinext-news-reviews" }).appendTo(panel);
		const status = $("<p>", { class: "text-muted small", role: "status" }).appendTo(panel);
		const more = $("<div>", { class: "dinext-news-review-pagination" }).appendTo(panel);
		const isActive = () => cur_frm === frm && frm.docname === publication && panel[0].isConnected;
		let revision = 0;

		async function load(cursor = null, focus = false) {
			const generation = ++revision;
			more.empty();
			status.text(__("Loading..."));
			try {
				const args = cursor ? { publication, cursor: JSON.stringify(cursor) } : { publication };
				const { message: page } = await frappe.call({
					method: FEEDBACK_METHOD, type: "GET", args, quiet: true,
				});
				if (!isActive() || generation !== revision) return;
				status.empty();
				if (!cursor) {
					if (!page.summary && !page.can_rate) return panel.remove();
					renderSummary(page.summary, summary);
					reviews.empty();
					actions.empty();
					if (page.can_rate) {
						const button = makeButton(actions, "rate_article", page.current ? __("Edit review") : __("Rate publication"),
							() => openReview(publication, page, () => load(null, true)), true);
						if (focus) button.trigger("focus");
					}
				}
				reviews.append(page.items.map(renderReview));
				if (page.next_cursor) makeButton(more, "more_reviews", __("More reviews"), () => load(page.next_cursor));
			} catch {
				if (!isActive() || generation !== revision) return;
				status.text(__("Could not load reviews."));
				makeButton(more, "retry_reviews", __("Retry"), () => load(cursor));
			}
		}

		load();
	}

	function prepareReadingLayout(frm) {
		const article = frm.get_field("article");
		const reading = Boolean(article && frm.doc.docstatus === 1);
		const { create, cancel, print, email } = frm.perm[0];
		frm.$wrapper.toggleClass("dinext-news-reader", reading);
		frm.$wrapper.toggleClass("dinext-news-reader-menu", reading && Boolean(create || cancel || print || email));
		frm.$wrapper.find(".dinext-news-lead, .dinext-news-details, .dinext-news-feedback").remove();
		article?.$wrapper.closest(".form-section").toggleClass("dinext-news-body-section", reading);
		if (!reading) {
			frm.page.main.children(".page-head").insertBefore(frm.page.container);
			return;
		}

		frm.$wrapper.children(".page-head").prependTo(frm.page.main);
		frm.set_df_property(frm.meta.title_field, "read_only", 1);
		frm.page.$title_area.removeClass("editable-title");
		const cover = frm.doc.__onload?.cover_url;
		if (frm.doc.subtitle || cover) {
			const lead = $("<div>", { class: "dinext-news-lead" }).insertBefore(article.$wrapper);
			if (frm.doc.subtitle) {
				$("<p>", { class: "dinext-news-subtitle", text: frm.doc.subtitle }).appendTo(lead);
			}
			if (cover) {
				$("<img>", { class: "dinext-news-cover", alt: "", decoding: "async" })
					.one("error", (event) => event.currentTarget.remove())
					.attr("src", cover)
					.appendTo(lead);
			}
		}
		const details = $('<div class="dinext-news-details">').insertAfter(article.$wrapper);
		showDate(details, frm.doc.published_on);
	}

	function setupReadingLayout(frm) {
		let preparedDocument;
		const waitForFields = () => {
			preparedDocument = null;
			frm.$wrapper.addClass("dinext-news-pending");
		};
		waitForFields();

		// Desk shows the page before it refreshes the document, even for a cached form.
		frm.$wrapper.on("show.dinextNewsReader", (event) => {
			if (event.target === frm.wrapper) waitForFields();
		});
		$(document).on("form-refresh.dinextNewsReader", (_event, form) => {
			if (form !== frm) return;
			waitForFields();
			prepareReadingLayout(frm);
			preparedDocument = frm.doc;
		});
		frm.$wrapper.on("refresh-fields.dinextNewsReader", () => {
			if (preparedDocument !== frm.doc) return;
			preparedDocument = null;
			frm.$wrapper.removeClass("dinext-news-pending");
		});
	}

	frappe.ui.form.on("Corporate News", {
		setup(frm) {
			setupReadingLayout(frm);
			frm.set_query("company", () => ({ ignore_user_permissions: false }));
			frm.set_query("topic", () => ({ filters: { disabled: 0 } }));
			frm.set_query("publication_kind", () => ({ filters: { disabled: 0 } }));
			frm.get_field("publication_kind").get_translated = (value) =>
				value ? __(value, null, "Publication Kind") : value;
			frm.get_field("cover_image").df.options = {
				make_attachments_public: false,
				allow_toggle_private: false,
				allow_web_link: false,
				allow_google_drive: false,
				disable_file_browser: true,
			};
		},

		refresh(frm) {
			// Datetime appends a time zone to its translated key before rendering the help box.
			for (const key of ["published_on", "publish_until"]) {
				const field = frm.get_field(key);
				const [hint, zone] = (field?.df.description || "").split("<br>");
				if (zone && __(hint) !== hint) {
					field.df.description = __(hint) + "<br>" + zone;
					field.set_description();
				}
			}
			localizeDiscussion(frm);
			if (frm.$wrapper.hasClass("dinext-news-reader")) {
				recordVisibleArticle(frm);
				frm.$wrapper.find(".dinext-news-feedback").remove();
				mountFeedback(frm);
			}
		},
	});
})();
