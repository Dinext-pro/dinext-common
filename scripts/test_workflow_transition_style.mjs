import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";

const localStates = {};
const labels = [];
let transitions = [];
const legacyAction = () => "original callback";
class States {
  show_actions(state) {
    this.frm.page.clear_actions_menu();
    this.frm.page.add_action_item(state, legacyAction);
    return "native form actions";
  }
  setup_btn() {}
}
class ListView {
  toggle_workflow_actions() {
    return "legacy visibility";
  }
  get_workflow_action_menu_items() {
    return this.doctype === "Example" ? [{ name: "Approve", label: "Approve", action: legacyAction }] : [];
  }
  on_row_checked() {
    return "native selection";
  }
}
const element = () => ({
  classes: new Set(),
  attributes: {},
  addClass(value) {
    this.classes.add(value);
    return this;
  },
  toggleClass(value, enabled) {
    if (enabled) this.classes.add(value);
    else this.classes.delete(value);
    return this;
  },
  find() {
    return this;
  },
  attr(key, value) {
    this.attributes[key] = value;
    return this;
  },
  on() {
    return this;
  },
  off() {
    return this;
  },
  text() {
    return this;
  },
  removeClass(value) {
    this.classes.delete(value);
    return this;
  },
  toggle(visible) {
    this.visible = visible;
    return this;
  },
  toggleClass(name, enabled) {
    if (enabled) this.classes.add(name);
    else this.classes.delete(name);
    return this;
  },
  find() {
    return this;
  },
  closest() {
    return this;
  },
});
const frappe = {
  boot: {
    enable_parallel_workflow_approval: false,
    workflow_action_icons: { Approve: "check", Reject: "close" },
    workflow_state_styles: {},
  },
  get_doc: (_doctype, name) => localStates[name],
  utils: {
    escape_html: (text) =>
      String(text)
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;"),
    icon: (name) => `<svg data-icon="${name}"><use href="#icon-${name}"></use></svg>`,
  },
  session: { user: "reviewer@example.com" },
  get_route_str: () => "Form/Example/EX-1",
  user_roles: ["Manager"],
  ui: { form: { States, on() {} } },
  views: { ListView },
  router: { on() {} },
  model: { has_workflow: (doctype) => doctype === "Example" },
  workflow: {
    workflows: {},
    get_all_transitions: () => transitions,
    get_transitions: () => Promise.resolve(transitions),
  },
};
const document = {
  getElementById: (id) => ["icon-check", "icon-close", "icon-close-alt"].includes(id),
  addEventListener() {},
};
const context = {
  frappe,
  document,
  window: { frappe },
  cur_frm: null,
  __: (text) => text,
  $: (value) => (value === document || typeof value === "string" ? element() : value),
};
vm.runInNewContext(
  fs.readFileSync(
    new URL("../dinext_common/public/js/workflow_approval.js", import.meta.url),
    "utf8"
  ),
  context
);
const {
  workflowTransitionStyle: style,
  workflowTransitionLabel: label,
  decorateWorkflowTransition: decorate,
} = frappe.dinext;

for (const name of [
  "Primary",
  "Info",
  "Success",
  "Warning",
  "Danger",
  "Inverse",
]) {
  frappe.boot.workflow_state_styles.Target = name;
  assert.equal(
    style({ action: "Unrelated wording", next_state: "Target" }),
    name.toLowerCase()
  );
}
frappe.boot.workflow_state_styles = {
  Green: "Success",
  Red: "Danger",
  Missing: "unsupported",
  OtherGreen: "Success",
};
assert.equal(style({ action: "Approve", next_state: "Red" }), "danger");
assert.equal(style({ action: "Reject", next_state: "Green" }), "success");
assert.match(label({ action: "Reject", next_state: "Red" }), /href="#icon-close-alt"/);
assert.match(frappe.dinext.workflowActionLabel("Reject"), /href="#icon-close"/);
assert.equal(style({ action: "Approve", next_state: "Unknown" }), "");
assert.equal(style({ action: "Approve", next_state: "Missing" }), "");
assert.equal(
  style({
    action: "Approve",
    positions: [{ next_state: "Green" }, { next_state: "OtherGreen" }],
  }),
  "success"
);
assert.equal(
  style({
    action: "Approve",
    positions: [{ next_state: "Green" }, { next_state: "Red" }],
  }),
  ""
);
assert.equal(style({ action: "Approve", positions: [] }), "");
localStates.Green = { style: "" };
assert.equal(style({ next_state: "Green" }), "");
localStates.Green.style = "Warning";
assert.equal(style({ next_state: "Green" }), "warning");
delete localStates.Green;
assert.match(
  label({ action: "Approve", next_state: "Red" }),
  /data-workflow-style="danger".*data-icon="check"/
);
assert.match(
  label({ action: '<img src=x onerror="bad">', next_state: "Green" }),
  /&lt;img/
);
assert.doesNotMatch(
  label({ action: "<img src=x>", next_state: "Green" }),
  /<img/
);
const option = element();
decorate(option, { next_state: "Red" });
assert.equal(option.attributes["data-workflow-style"], "danger");
assert.ok(option.classes.has("dinext-workflow-transition"));
decorate(option, { next_state: "Unknown" });
assert.equal(option.attributes["data-workflow-style"], "");

transitions = [
  {
    action: "Approve",
    next_state: "Red",
    allowed: "Manager",
    custom_transition_uuid: "uuid-red",
    allow_self_approval: 1,
  },
];
const state = new States();
state.frm = {
  doc: { doctype: "Example", name: "EX-1", owner: "other@example.com" },
  page: {
    actions_btn_group: element(),
    clear_actions_menu: () => labels.splice(0),
    add_action_item: (text, callback) => labels.push({ text, callback }),
  },
};
const managedList = new ListView();
managedList.doctype = "Example";
const ordinaryList = new ListView();
ordinaryList.doctype = "Ordinary";

assert.equal(state.show_actions("Approve"), "native form actions");
assert.deepEqual(labels, [{ text: "Approve", callback: legacyAction }]);
assert.deepEqual(managedList.get_workflow_action_menu_items(), [
  { name: "Approve", label: "Approve", action: legacyAction },
]);
assert.equal(managedList.toggle_workflow_actions(), "legacy visibility");
assert.equal(managedList.on_row_checked(), "native selection");

frappe.boot.enable_parallel_workflow_approval = true;
frappe.dinext.getWorkflowContext = doc => doc.workflowContext;
assert.equal(state.show_actions("Approve"), "native form actions",
  "A document without a parallel workflow uses Frappe to render its actions");
assert.deepEqual(labels, [{ text: "Approve", callback: legacyAction }]);
assert.equal(ordinaryList.toggle_workflow_actions(), "legacy visibility");
assert.deepEqual(ordinaryList.get_workflow_action_menu_items(), []);
assert.equal(ordinaryList.on_row_checked(), "native selection");

state.frm.doc.workflowContext = { workflow: "Example Workflow", process_id: "example-process" };
state.show_actions();
await Promise.resolve();
assert.match(labels[0].text, /data-workflow-style="danger"/);
assert.equal(managedList.get_workflow_action_menu_items().length, 0,
  "parallel workflow actions must not be created before looking up the selection");
const originalGetTransitions = frappe.workflow.get_transitions;
let resolveFormTransitions;
frappe.workflow.get_transitions = () => new Promise(resolve => { resolveFormTransitions = resolve; });
state.show_actions();
state.frm.doc = { doctype: "Example", name: "EX-2" };
assert.equal(state.show_actions("Other document action"), "native form actions");
resolveFormTransitions([{ action: "Reject", next_state: "Red" }]);
await Promise.resolve();
assert.deepEqual(labels, [{ text: "Other document action", callback: legacyAction }],
  "A late form response must not repaint the next document's actions");
frappe.workflow.get_transitions = originalGetTransitions;

const actions = [];
const lookup = [];
const actionsMenu = element();
actionsMenu.find = () => ({ remove() { actions.length = 0; } });
actionsMenu.prepend = () => {};
const list = new ListView();
list.doctype = "Example";
list.get_checked_items = () => ["one", "two"];
list.page = {
  actions: actionsMenu,
  actions_btn_group: element(),
  add_actions_menu_item(label, action) {
    actions.push({ label, action });
    return element();
  },
};
frappe.get_route_str = () => "List/Example";
frappe.call = async ({ method, args }) => {
  lookup.push({ method, args });
  return { message: [{ action: "Approve", transition_uuid: "uuid-red", next_state: "Red" }] };
};
await list.toggle_workflow_actions();
assert.equal(lookup.length, 1);
assert.equal(lookup[0].method, "dinext_common.workflow_approval.api.get_common_list_transitions");
assert.equal(lookup[0].args.names.join(","), "one,two");
assert.equal(actions.length, 1);
assert.match(actions[0].label, /data-workflow-style="danger"/);

list.view_name = "List";
list.$result = { find: () => [{ dataset: { name: "raw%20name" } }] };
await list.toggle_workflow_actions();
assert.equal(lookup.at(-1).args.names[0], "raw%20name");
let finishLookup;
frappe.call = () => new Promise((resolve) => {
  finishLookup = resolve;
});
const staleMenu = list.toggle_workflow_actions();
list.$result = { find: () => [{ dataset: { name: "new selection" } }] };
finishLookup({ message: [{ action: "Approve", transition_uuid: "uuid-red", next_state: "Red" }] });
await staleMenu;
assert.equal(actions.length, 0, "late results do not populate actions for a different selection");

const keys = new Map();
document.addEventListener = (name, handler) => keys.set(name, handler);
document.removeEventListener = (name) => keys.delete(name);
frappe.dom = {
  freeze() {},
  unfreeze() {},
};
const page = { wrapper: [element()] };
page.wrapper[0].inert = false;
page.wrapper[0].getAttribute = (name) => page.wrapper[0].attributes[name] || null;
page.wrapper[0].setAttribute = (name, value) => { page.wrapper[0].attributes[name] = value; };
page.wrapper[0].removeAttribute = (name) => { delete page.wrapper[0].attributes[name]; };
let release;
const run = frappe.dinext.runWorkflowOperation(page, () => new Promise((resolve) => {
  release = resolve;
}));
assert.equal(page.wrapper[0].inert, true);
assert.ok(keys.has("keydown"));
let duplicate = false;
await frappe.dinext.runWorkflowOperation(page, () => { duplicate = true; });
assert.equal(duplicate, false);
release();
await run;
assert.equal(page.wrapper[0].inert, false);
assert.equal(keys.size, 0);
const events = new Map();
const counts = [];
const progressDialogEvents = new Map();
frappe.realtime = {
  on(name, handler) { events.set(name, handler); },
  off(name) { events.delete(name); },
};
frappe.show_progress = (_title, count, total) => {
  counts.push([count, total]);
  frappe.cur_progress ||= {
    is_visible: true,
    display: true,
    no_cancel() {},
    hide() { progressDialogEvents.get("hidden.bs.modal")?.(); },
    $wrapper: {
      0: { addEventListener() {} },
      one(event, handler) { progressDialogEvents.set(event, handler); },
      remove() {},
    },
  };
  return frappe.cur_progress;
};
frappe.hide_progress = () => {
  frappe.cur_progress.hide();
  frappe.cur_progress = null;
};
let finishBatch;
const batch = frappe.dinext.runWorkflowOperation(page, () => new Promise((resolve) => {
  finishBatch = resolve;
}), { count: 2, title: "Approve", requestId: "this-batch" });
const onProgress = events.get("dinext_workflow_progress");
onProgress({ request_id: "different-batch", count: 1, total: 2 });
onProgress({ request_id: "this-batch", count: 1, total: 3 });
onProgress({ request_id: "this-batch", count: 3, total: 3 });
assert.deepEqual(counts, [[0, 2], [1, 3], [3, 3]]);
assert.equal(page.wrapper[0].inert, true, "progress is not the completion signal");
finishBatch();
await batch;
assert.equal(frappe.cur_progress, null);
assert.equal(page.wrapper[0].inert, false);
assert.equal(events.size, 0);

const results = [];
frappe.msgprint = (message) => results.push(message);
let refreshedLists = 0;
list.view_name = undefined;
list.page.wrapper = page.wrapper;
list.refresh = async () => { refreshedLists += 1; };
const outcomes = [
  { succeeded: [{ name: "one" }, { name: "two" }], failed: [] },
  { succeeded: [{ name: "one" }], failed: [{ name: "two", error: "Task already completed" }] },
];
for (const outcome of outcomes) {
  results.length = 0;
  frappe.call = async ({ method }) => ({
    message: method.endsWith("get_common_list_transitions")
      ? [{ action: "Approve", transition_uuid: "uuid-red", next_state: "Red" }]
      : outcome,
  });
  await list.toggle_workflow_actions();
  await actions[0].action();
  assert.equal(results.length, outcome.failed.length ? 1 : 0,
    "list actions show errors and finish successful batches quietly");
}
assert.equal(refreshedLists, 2);

let reportButton;
let reportDialog;
let refreshedReports = 0;
frappe.query_reports = {};
frappe.ui.Dialog = class {
  constructor(options) {
    this.options = options; reportDialog = this;
    this.values = {action: options.fields.find((field) => field.fieldname === "action").default || "", comment: ""};
    this.fields_dict = {comment: {$input: {on() {}}, set_focus() {}}};
    this.$wrapper = {on() {}, one() {}};
  }
  get_value(name) { return this.values[name]; }
  set_df_property(field, property, value) { this.fields_dict[field].df ||= {}; this.fields_dict[field].df[property] = value; }
  get_primary_btn() { return {prop: (name, value) => { this[name] = value; }}; }
  disable_primary_action() {}
  enable_primary_action() {}
  show() {}
  hide() { this.closed = true; }
};
vm.runInContext(fs.readFileSync(
  "dinext_common/dinext_common/report/my_approvals/my_approvals.js", "utf8"
), context);
const report = {
  page: { add_inner_button(_label, handler) { reportButton = handler; } },
  datatable: { rowmanager: { getCheckedRows: () => [0, 1] } },
  data: ["one", "two"].map((name) => ({
    name, available_transitions: [{ action: "Approve", transition_uuid: "uuid-red", comment_is_required: true }],
  })),
  refresh() { refreshedReports += 1; },
};
frappe.query_reports["My Approvals"].onload(report);
for (const outcome of outcomes) {
  results.length = 0;
  let submittedComment;
  frappe.xcall = async (_method, args) => { submittedComment = args.comment; return outcome; };
  await reportButton();
  assert.equal(reportDialog.get_value("action"), "Approve", "bulk dialog starts with its canonical common action");
  assert.equal(reportDialog.fields_dict.comment.df.reqd, 1);
  assert.equal(reportDialog.disabled, true, "initial required comment disables native button");
  const rawComment = "&amp;lt;b&amp;gt;&amp;lt;/b&amp;gt;";
  reportDialog.values.comment = rawComment;
  await reportDialog.options.primary_action({ action: "Approve", comment: rawComment });
  assert.equal(submittedComment, rawComment, "selected report rows submit raw text for one server normalization");
  assert.equal(results.length, outcome.failed.length ? 1 : 0,
    "My Approvals shows errors and finishes successful selections quietly");
  assert.equal(reportDialog.closed, true);
}
assert.equal(refreshedReports, 2);

const approverNames = frappe.dinext.getPendingApproverNames([
  { approver: "reviewer@example.com", approver_name: "Current User" },
  { approver: "a@example.com", approver_name: "Alpha" },
  { approver: "a@example.com", approver_name: "Duplicate" },
  { approver: "b@example.com", approver_name: "Same Name" },
  { approver: "c@example.com", approver_name: "Same Name" },
  { approver: "fallback@example.com", approver_name: "" },
  {},
]);
assert.deepEqual(Array.from(approverNames), ["Alpha", "fallback@example.com", "Same Name", "Same Name"]);
assert.equal(frappe.dinext.getPendingApproverNames([
  { approver: "reviewer@example.com", approver_name: "Current User" },
]).length, 0);

console.log(
  "Workflow styles, form/list actions, operation cleanup and quiet success passed."
);
