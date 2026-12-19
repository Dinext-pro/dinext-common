(() => {
	const RATING_DOCTYPE = "Publication Rating";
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

	const viewRatings = (publication) => frappe.set_route("List", RATING_DOCTYPE, { publication });

	function rate(frm, publication) {
		return frappe.xcall("frappe.desk.reportview.get_list", {
			doctype: RATING_DOCTYPE,
			filters: { publication, owner: frappe.session.user },
			fields: ["name"],
			limit_page_length: 1,
		}).then(([existing]) => {
			if (cur_frm !== frm || frm.docname !== publication || !frm.$wrapper.is(":visible")) return;
			return existing
				? frappe.set_route("Form", RATING_DOCTYPE, existing.name)
				: frappe.new_doc(RATING_DOCTYPE, { publication });
		});
	}

	function showDate(details, value) {
		if (!value) return;
		const date = frappe.datetime.convert_to_user_tz(value, false);
		if (!date.isValid()) return;
		const label = new Intl.DateTimeFormat(frappe.boot.lang?.replace(/_/g, "-") || "en", {
			dateStyle: "long",
			timeZone: frappe.boot.time_zone?.user || Intl.DateTimeFormat().resolvedOptions().timeZone,
		}).format(date.toDate());
		$("<time>", {
			class: "dinext-news-date",
			datetime: date.format(),
			text: __("Published {0}", [label]),
		}).appendTo(details);
	}

	function makeButton(parent, fieldname, label, click) {
		frappe.ui.form.make_control({
			parent: parent.get(0),
			df: { fieldtype: "Button", fieldname, label, click, btn_size: "sm" },
			only_input: true,
			render_input: true,
		}).refresh();
	}

	frappe.ui.form.on("Corporate News", {
		setup(frm) {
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
			const article = frm.get_field("article");
			const reading = Boolean(article && frm.doc.docstatus === 1);
			const { create, cancel, print, email } = frm.perm[0];
			frm.$wrapper.toggleClass("dinext-news-reader", reading);
			frm.$wrapper.toggleClass("dinext-news-reader-menu", reading && Boolean(create || cancel || print || email));
			frm.$wrapper.find(".dinext-news-lead, .dinext-news-details, .dinext-news-feedback").remove();
			localizeDiscussion(frm);
			if (!reading) return;

			frm.set_df_property(frm.meta.title_field, "read_only", 1);
			frm.page.$title_area.removeClass("editable-title");
			article.$wrapper.closest(".form-section").addClass("dinext-news-body-section");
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
			recordVisibleArticle(frm);

			const publication = frm.doc.name;
			const canReadRatings = frappe.model.can_read(RATING_DOCTYPE);
			const canRate = frm.doc.__onload?.corporate_news_can_rate;
			if (!canReadRatings && !canRate) return;
			const actions = $('<div class="dinext-news-feedback">').prependTo(frm.footer.wrapper);
			if (canRate) {
				makeButton(actions, "rate_article", __("Rate publication"), () => rate(frm, publication));
			}
			if (canReadRatings) {
				makeButton(actions, "view_article_ratings", __("View Ratings"), () => viewRatings(publication));
			}
		},
	});
})();
