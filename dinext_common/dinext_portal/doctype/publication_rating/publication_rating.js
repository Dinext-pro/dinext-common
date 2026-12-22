(() => {
	const setAudience = (frm, visibility) => {
		let description = "";
		if (visibility === "Public") {
			description = __("Everyone who can read the article can see your rating and feedback.");
		} else if (visibility === "Private") {
			description = __("Your rating and feedback are visible to you, the article author and the category owner.");
		}
		frm.set_df_property("score", "description", description);
	};

	async function refreshAudience(frm) {
		const { publication } = frm.doc;
		if (!publication) return setAudience(frm);
		if (frm.doc.__onload?.corporate_news_rating_visibility) {
			return setAudience(frm, frm.doc.__onload.corporate_news_rating_visibility);
		}
		const rating = frm.doc.name;
		setAudience(frm);
		const { message } = await frappe.db.get_value("Corporate News", publication, "rating_visibility");
		if (frm.doc.name === rating && frm.doc.publication === publication) {
			setAudience(frm, message?.rating_visibility);
		}
	}

	frappe.ui.form.on("Publication Rating", {
		refresh: refreshAudience,
		publication: refreshAudience,
	});
})();
