const API = "**/api/method/dinext_common.portal.staff_records.";
const TEST_ID = "staff-synthetic-portal-fixture";

function openRecords(kind, response, key) {
	const method = key ? "read_record" : "list_records";
	cy.intercept("POST", API + method, { body: { message: response } }).as("records");
	cy.openDesk("/app/staff-records/" + kind + (key ? "/" + key : ""));
	cy.wait("@records");
}

describe("Staff portal on standard records", () => {
	beforeEach(() => cy.login(Cypress.env("staffFixtureUser"), Cypress.env("staffFixturePassword")));

	it("filters the directory by published values", () => {
		openRecords("directory", { create: false, records: [
			{ name: TEST_ID, display_name: "Синтетический сотрудник", job_title: "Планирование" },
			{ name: "staff-different-fixture", display_name: "Синтетическая карточка Б" },
		] });
		cy.contains("Синтетический сотрудник").should("be.visible");
		cy.get('input[aria-label="Поиск"]').type("планирование");
		cy.contains("Синтетическая карточка Б").should("not.be.visible");
	});

	it("opens the destination from a portal material", () => {
		openRecords("resource", { name: TEST_ID, resource_title: "Синтетический материал",
			source_url: "/app/document-management-console?document=SYNTHETIC" }, TEST_ID);
		cy.contains("a", "Открыть в DMS").should("have.attr", "href")
			.and("include", "document=SYNTHETIC");
	});

	it("offers the scoped download for a training certificate", () => {
		openRecords("certificate", { name: TEST_ID, certificate_title: "Синтетический сертификат",
			certificate_file: true, actions: ["print"] }, TEST_ID);
		cy.contains("a", "Скачать PDF").should("have.attr", "href")
			.and("include", "download_certificate?name=" + TEST_ID);
		cy.contains("button", "Печать").should("be.visible");
	});

	it("displays start and end dates for the planned period", () => {
		openRecords("leave", { create: false, records: [
			{ name: TEST_ID, plan_title: "Синтетический период", from_date: "2027-02-15", to_date: "2027-02-15" },
		] });
		cy.contains("Синтетический период").should("be.visible");
		cy.contains("2027-02-15 — 2027-02-15").should("be.visible");
		cy.contains("button", "Календарь").should("be.visible");
		cy.contains("button", "Календарь").click();
		cy.get(".fc-view").should("be.visible");
		cy.contains("button", "Гант").click();
		cy.get(".gantt-container").should("be.visible");
	});
});
