import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";

const route = ["Form", "Issue", "A"];
const definitions = {
  Alpha: { name: "Alpha", document_type: "Issue", workflow_state_field: "approval_a",
    override_status: 0, states: [{ state: "Waiting A", allow_edit: "Editor A", doc_status: 0 }], transitions: [] },
  Beta: { name: "Beta", document_type: "Issue", workflow_state_field: "approval_b",
    override_status: 0, states: [{ state: "Waiting B", allow_edit: "Editor B", doc_status: 0 }], transitions: [] },
};
const editableWorkflow = {
  doctype: "Workflow", name: "Editable", workflow_name: "Editable workflow",
  document_type: "Issue", custom_selection_order: 12, custom_recheck_approver_eligibility: 1,
};
const storedWorkflows = { ...definitions };
const envelope = (workflow, process, state) => ({
  context: { workflow, process_id: process, process_status: "Prepared", state_field: definitions[workflow].workflow_state_field,
    state, definition_revision: `${workflow}-revision` }, definition: definitions[workflow],
});
const docs = Object.fromEntries([["A", "Alpha", "P-A", "Waiting A"], ["B", "Beta", "P-B", "Waiting B"]].map(
  ([name, workflow, process, state]) => [name, { name, doctype: "Issue", docstatus: 0,
    [definitions[workflow].workflow_state_field]: state,
    __onload: { dinext_workflow_context: envelope(workflow, process, state).context,
      dinext_workflow_definition: definitions[workflow] } }]
));
let batchResponse;
let resolveBatch;
const contextBatchSizes = [];
class Form {
  constructor() { this.doctype = "Issue"; this.docname = "A"; this.doc = docs.A; this.states = { update_fields: [] }; }
  refresh(name) {
    this.docname = name || this.docname;
    this.doc = docs[this.docname];
    this.read_only = frappe.workflow.is_read_only(this.doctype, this.docname);
    return this.read_only;
  }
}
class ListView {
  constructor() { this.doctype = "Issue"; this.data = [docs.A, docs.B]; this.rendered = []; }
  render() { this.rendered = this.data.map(doc => frappe.get_indicator(doc, this.doctype)); }
  refresh() { return "native list refresh"; }
}
class States {
  constructor(frm) { this.frm = frm; }
  get_state() { return "wrong-native-state"; }
  refresh() { this.observed = this.get_state(); }
  set_default_state() {}
  setup_help() {}
}
const frappe = {
  boot: { enable_parallel_workflow_approval: true, workflow_state_styles: { "Waiting A": "Warning", "Waiting B": "Success" } },
  dinext: {}, session: { user: "reviewer@example.com" }, user_roles: ["Editor A"],
  get_route: () => route, get_route_str: () => route.join("/"), get_doc: (dt, name) => dt === "Issue" ? docs[name] : storedWorkflows[name],
  get_list: (_doctype, filters = {}) => frappe.utils.filter_dict(Object.values(storedWorkflows), filters),
  meta: {
    sync(meta, marker) {
      if (meta.__workflow_docs) frappe.model.sync(meta.__workflow_docs);
      return { catalog: meta.__workflow_docs, marker };
    },
  },
  workflow: { get_state_fieldname: () => "wrong_native_field", is_read_only: () => false,
    get_state: () => "wrong-native-state", workflows: {}, state_fields: {}, avoid_status_override: {} },
  model: {
    has_workflow: doctype => doctype === "Issue",
    get_docinfo: () => undefined,
    sync(records) {
      return records.map(record => {
        if (record.doctype === "Workflow") {
          storedWorkflows[record.name] = { ...record };
          return storedWorkflows[record.name];
        }
        return record;
      });
    },
  },
  ui: { form: { Form, States, on() {} } }, views: { ListView },
  get_indicator: doc => [doc.status || "Native", "gray", "status,=,Native"], has_indicator: () => true,
  router: { on() {} },
  utils: {
    escape_html: value => String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;"),
    filter_dict: (records, filters) => records.filter(record =>
      Object.entries(filters).every(([field, expected]) => record[field] === expected)),
  },
  call: async options => {
    if (options.method === "frappe.desk.reportview.get_list") return { message: [{ name: "POSITION-1", status: "Legacy status" }] };
    contextBatchSizes.push(options.args.names.length);
    if (options.args.names.length > 500) throw new Error("Context request exceeds the server batch limit");
    if (options.method === "dinext_common.workflow_approval.api.get_my_source_transitions")
      return { message: Object.fromEntries(options.args.names.map(name => [name, []])) };
    return batchResponse ?? new Promise(resolve => { resolveBatch = resolve; });
  },
  xcall: async () => "legacy response",
};
const context = { frappe, locals: { Issue: docs, Workflow: { ...definitions,
  StatusWorkflow: { name: "StatusWorkflow", document_type: "Issue", workflow_state_field: "status" } } }, cur_frm: null, window: { frappe },
  document: { addEventListener() {} }, __: value => value, console, setTimeout, clearTimeout, structuredClone,
  $: () => ({ on() {}, bind() {} }), cint: Number };
const originalCall = frappe.call;
const source = new URL("../dinext_common/public/js/workflow_scenarios.js", import.meta.url);
if (fs.existsSync(source)) vm.runInNewContext(fs.readFileSync(source, "utf8"), context);
assert.equal(typeof frappe.dinext.getWorkflowContext, "function", "Document-aware context adapter is missing");
assert.equal(frappe.call, originalCall, "A workflow adapter must leave frappe.call available to native consumers");

const projection = { doctype: "Workflow", name: "Editable", document_type: "Issue" };
const secondWorkflow = { doctype: "Workflow", name: "Unopened", document_type: "Issue" };
const stateRecord = { doctype: "Workflow State", name: "Waiting A", style: "Warning" };
const catalog = { name: "Issue", __workflow_docs: [projection, secondWorkflow, stateRecord] };

for (const engineEnabled of [true, false]) {
  frappe.boot.enable_parallel_workflow_approval = engineEnabled;
  storedWorkflows.Editable = editableWorkflow;
  const result = frappe.meta.sync(catalog, "native return");
  assert.equal(storedWorkflows.Editable, editableWorkflow,
    "A catalog projection must preserve the full editable document in both site modes");
  assert.deepEqual(storedWorkflows.Unopened, secondWorkflow,
    "An unopened workflow must remain available from the catalog");
  assert.deepEqual(Array.from(result.catalog), [secondWorkflow, stateRecord]);
  assert.equal(result.marker, "native return");
  assert.equal(catalog.__workflow_docs[0], projection, "Source metadata must remain unchanged");
}
frappe.boot.enable_parallel_workflow_approval = true;

const nativeFullWorkflow = { ...editableWorkflow, custom_selection_order: 13 };
frappe.meta.sync({ name: "Issue", __workflow_docs: [nativeFullWorkflow] });
assert.equal(storedWorkflows.Editable.custom_selection_order, 13,
  "Only a projection is skipped, an authoritative Workflow document can be synchronized");
storedWorkflows.Editable.document_type = "ToDo";
frappe.meta.sync(catalog);
assert.equal(storedWorkflows.Editable.document_type, "ToDo", "Catalog sync preserves the editable draft");
const savedWorkflow = frappe.get_list("Workflow", { document_type: "Issue" })
  .find(record => record.name === editableWorkflow.name);
assert.equal(savedWorkflow?.custom_selection_order, 13,
  "The source type's catalog keeps the latest saved Workflow after a stale projection");

const form = new Form();
context.cur_frm = form;
assert.equal(form.refresh("A"), false, "A permits Editor A before native refresh");
assert.equal(form.state_fieldname, "approval_a");
assert.equal(form.states.state_fieldname, "approval_a");
route[2] = "B";
assert.equal(form.refresh("B"), true, "B must be readonly for Editor A on the first native refresh");
assert.equal(form.state_fieldname, "approval_b");
assert.equal(form.states.state_fieldname, "approval_b");
assert.equal(frappe.workflow.get_state(docs.B), "Waiting B");
assert.deepEqual(Array.from(frappe.get_indicator(docs.A)), ["Waiting A", "orange", "approval_a,=,Waiting A"]);
assert.deepEqual(Array.from(frappe.get_indicator(docs.B)), ["Waiting B", "green", "approval_b,=,Waiting B"]);
assert.equal(frappe.workflow.workflows.Issue, undefined, "Selecting B must not write a global DocType schema");
const unmatched = { doctype: "Issue", name: "C", status: "Open",
  __onload: { dinext_workflow_context: { workflow: null, state_field: null } } };
assert.equal(frappe.get_indicator(unmatched)[0], "Open", "No matching schema must preserve the domain status indicator");
docs.C = unmatched;
route[2] = "C";
form.refresh("C");
assert.equal(frappe.model.has_workflow("Issue"), false, "An unmatched form must retain ordinary document actions");
route[2] = "A";
assert.equal(form.refresh("A"), false, "Returning to A must restore its permissions");
definitions.Alpha.states.push({ state: "Cancelled A", doc_status: 2 });
definitions.Alpha.transitions.push({ state: "Waiting A", next_state: "Cancelled A" });
definitions.Beta.states.push({ state: "Cancelled B", doc_status: 2 });
assert.equal(await frappe.xcall("frappe.model.workflow.can_cancel_document", { doctype: "Issue" }), false,
  "A configured cancellation transition must suppress native Cancel for this schema");
route[2] = "B";
form.refresh("B");
assert.equal(await frappe.xcall("frappe.model.workflow.can_cancel_document", { doctype: "Issue" }), true,
  "A schema without a cancellation transition must retain native Cancel");
assert.equal(await frappe.xcall("frappe.model.workflow.can_cancel_document", { doctype: "Task" }), "legacy response");
route[2] = "A";
form.refresh("A");

assert.equal(typeof frappe.dinext.paintWorkflowRoutingError, "function", "Recorded setup failures need a targeted form message");
const messages = [{ classes: new Set(["form-message", "other-banner"]), text: "Existing pending banner", color: "blue" }];
const host = { length: 1, children(selector) {
  const selected = messages.filter(row => !selector || row.classes.has(selector.slice(1)));
  return { length: selected.length,
    remove() { for (const row of selected) messages.splice(messages.indexOf(row), 1); },
    last() { return { addClass(name) { selected.at(-1).classes.add(name); } }; } };
} };
form.layout = { message: host };
form.dashboard = { add_comment(text, color) { messages.push({ classes: new Set(["form-message"]), text, color }); } };
docs.A.__onload.dinext_workflow_error = "Invalid next entry <script>bad</script>";
frappe.dinext.paintWorkflowRoutingError(form);
frappe.dinext.paintWorkflowRoutingError(form);
assert.equal(messages.length, 2, "Only the owned setup message may be replaced");
assert.equal(messages[1].color, "orange");
assert.ok(messages[1].text.includes("&lt;script&gt;"), "The recorded reason must be HTML escaped");
docs.A.__onload.dinext_workflow_error = null;
frappe.dinext.paintWorkflowRoutingError(form);
assert.equal(messages.length, 1, "Resolving the error must retain unrelated banners");
const unsupported = { doctype: "ToDo", name: "TODO-1", status: "Open" };
frappe.dinext.storeWorkflowContext(unsupported, { managed: false,
  context: { workflow: null, state_field: null }, definition: null });
assert.equal(frappe.dinext.getWorkflowContext(unsupported), undefined,
  "Unsupported producer types must retain native workflow behavior");

const exactTargets = [{ name: "A", workflow: "Alpha", process_id: "P-A", task_name: "TASK-A", transition_uuid: "UUID-A" }];
assert.equal(typeof frappe.dinext.withWorkflowTargets, "function", "Selected actions must retain the selected transition targets");
await frappe.dinext.withWorkflowTargets({ action: "Approve", targets: exactTargets }, async () => {
  const args = { action: "Approve", names: ["A"] };
  const method = "dinext_common.workflow_approval.api.bulk_vote";
  assert.equal(frappe.dinext.prepareWorkflowRequest(method, args).targets, exactTargets);
  assert.equal(frappe.dinext.prepareWorkflowRequest("example_module.approvals.apply_action", args), args,
    "Only known common requests get implicit targets");
  await Promise.resolve();
  assert.equal(frappe.dinext.prepareWorkflowRequest(method, args).targets, exactTargets);
});
assert.equal(frappe.dinext.prepareWorkflowRequest("dinext_common.workflow_approval.api.bulk_vote",
  { action: "Approve" }).targets, undefined, "Targets must leave the request scope after completion");

const list = new ListView();
delete docs.A.__onload;
delete docs.B.__onload;
list.render();
assert.equal(list.rendered.length, 0, "Rows must wait for the context batch");
resolveBatch({ message: { A: envelope("Alpha", "P-A", "Waiting A"), B: envelope("Beta", "P-B", "Waiting B") } });
await list._dinext_workflow_render_promise;
assert.equal(list.rendered[0][0], "Waiting A");
assert.equal(list.rendered[1][0], "Waiting B");

batchResponse = { message: { A: envelope("Alpha", "P-old", "Waiting A") } };
list.data = [docs.A];
list.render();
list.data = [docs.B];
await list._dinext_workflow_render_promise;
assert.equal(list.rendered.length, 2, "A stale context response must not render replaced rows");
const longList = new ListView();
longList.data = Array.from({ length: 501 }, (_, index) => ({ doctype: "Issue", name: `LONG-${index}`, status: "Open" }));
batchResponse = { message: {} };
longList.render();
await longList._dinext_workflow_render_promise;
assert.equal(longList.rendered.length, 501, "Native large list pages must render within the context batch limit");
assert.ok(contextBatchSizes.every(size => size <= 500));
const longApprovals = await frappe.dinext.loadWorkflowSourceTransitions("Issue", longList.data.map(row => row.name));
assert.equal(Object.keys(longApprovals).length, 501,
  "A large document list must load every personal action within the server batch limit");

// Domain code owns any changes to the row returned by ordinary reportview requests.
batchResponse = { message: { "POSITION-1": envelope("Alpha", "P-POSITION", "Waiting A") } };
const positions = await frappe.call({ method: "frappe.desk.reportview.get_list",
  args: { doctype: "Example Line" } });
assert.equal(positions.message[0].status, "Legacy status");
const lineContexts = await frappe.dinext.loadWorkflowContexts("Example Line", ["POSITION-1"]);
assert.equal(lineContexts["POSITION-1"].context.state, "Waiting A", "Aggregate views can load state for their rows");

const projectedList = new ListView();
projectedList.data = [{ doctype: "Issue", name: "POSITION-1", status: "Native" }];
projectedList.settings = { project_workflow_status(row, context) { row.status = context.state; } };
projectedList.render();
await projectedList._dinext_workflow_render_promise;
assert.equal(projectedList.data[0].status, "Waiting A", "The owning list may project each resolved workflow state");

const ordinaryList = new ListView();
ordinaryList.doctype = "ToDo";
assert.equal(ordinaryList.refresh(), "native list refresh");
frappe.boot.enable_parallel_workflow_approval = false;
assert.equal(list.refresh(), "native list refresh");
assert.equal(Object.keys(await frappe.dinext.loadWorkflowSourceTransitions("Issue", ["A"])).length, 0);
assert.equal(frappe.workflow.get_state(docs.A), "wrong-native-state");
assert.equal(frappe.get_indicator(docs.A)[0], "Native");
console.log("Workflow scenarios: first-refresh readonly, state fields, per-row indicators, gated rendering and stale responses passed");
