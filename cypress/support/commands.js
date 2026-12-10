const assertLoggedUser = (user) => cy.request({
	url: "/api/method/frappe.auth.get_logged_user",
	failOnStatusCode: false,
	log: false,
}).then(({ status, body }) => {
	expect(status, "Frappe session status").to.eq(200);
	expect(body.message).to.eq(user);
});

Cypress.Commands.add("login", (email, password) => {
	const sid = Cypress.env("sid");
	if (sid && (!email || email === "Administrator")) {
		return cy.session(
			["ut-sid"],
			() => {
				cy.setCookie("sid", sid, { httpOnly: true, log: false });
			},
			{
				cacheAcrossSpecs: false,
				validate() {
					assertLoggedUser("Administrator");
				},
			}
		);
	}
	if (!email) {
		email = "Administrator";
	}
	if (!password && email === "Administrator") {
		password = Cypress.env("adminPassword");
	}
	if (!password) {
		throw new Error(`Cypress requires credentials for ${email} on the test site`);
	}
	return cy.session(
		[email, "password"],
		() => {
			cy.request({
				url: "/api/method/login",
				method: "POST",
				body: { usr: email, pwd: password },
				failOnStatusCode: false,
				log: false,
			}).its("status", { log: false }).should("eq", 200);
		},
		{
			cacheAcrossSpecs: false,
			validate() {
				assertLoggedUser(email);
			},
		}
	);
});

Cypress.Commands.add("call", (method, args, { failOnStatusCode = true, timeout } = {}) => {
	return cy.window({ log: false }).then((win) => {
		const csrfToken = win.frappe.csrf_token;
		const request = {
			url: `/api/method/${method}`,
			method: "POST",
			body: args || {},
			failOnStatusCode: false,
			headers: {
				Accept: "application/json",
				"Content-Type": "application/json",
				"X-Frappe-CSRF-Token": csrfToken,
			},
		};
		if (timeout) request.timeout = timeout;
		return cy.request(request).then((res) => {
			if (failOnStatusCode) {
				expect(res.status, res.body?.exception || "Frappe API status").to.eq(200);
			}
			return res;
		});
	});
});

Cypress.Commands.add("openDesk", (path) => {
	cy.request({ url: path || "/app", timeout: 180000 });
	cy.visit(path || "/app");
	cy.window({ log: false }).should((win) => {
		const token = win.frappe?.csrf_token;
		expect(typeof token === "string" && token.length > 0 && token !== "None", "Frappe CSRF is ready").to.eq(true);
	});
	cy.window().its("frappe.session.user").should("not.eq", "Guest");
});

Cypress.Commands.add("noPermissionDialog", () => {
	cy.get("body").should(($body) => {
		const text = $body[0].innerText;
		expect(text.includes("Нет разрешения"), "Russian permission error").to.eq(false);
		expect(text.includes("Not permitted"), "permission error").to.eq(false);
		expect(/no permission/i.test(text), "permission error").to.eq(false);
	});
});
