import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
const escape = (s) => String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
let language = 'ru';
const dictionary = {'Manual':'Вручную','Approve':'Согласовать','Reject':'Отклонить','Completed':'Выполнено','{0} voted {1}{2}':'{0} выбрал(а) {1}{2}'};
const frappe = {utils: {escape_html: escape}, ui: {}, dinext: {}};
const context = {frappe, window: {}, document: {addEventListener() {}}, __: (s,args,ctx) => {
  let text = language === 'ru' ? dictionary[s] || s : s;
  return text.replace(/\{(\d+)\}/g, (_,i) => args?.[i] ?? `{${i}}`);
}};
vm.runInNewContext(fs.readFileSync('dinext_common/public/js/workflow_approval.js','utf8'), context);
assert.equal(typeof frappe.dinext.normalizeWorkflowComment, 'function');
const normalize = frappe.dinext.normalizeWorkflowComment;
for (const value of ['', '  ', '<p>&nbsp;</p>', '\u200B\u0000', '&lt;b&gt;&lt;/b&gt;']) assert.equal(normalize(value), '');
assert.equal(normalize(' <b>Reason</b>\u0000 '), 'Reason');
assert.equal([...normalize('😀'.repeat(4000))].length, 4000);
const format = frappe.dinext.approvalReportFormatter;
const normal = value => String(value);
assert.equal(format('Manual', null, {fieldname:'completion_source'}, {}, normal), 'Вручную');
assert.equal(format('Approve, Reject', null, {fieldname:'available_actions'}, {available_transitions:[{action:'Approve'},{action:'Reject'}]}, normal), 'Согласовать, Отклонить');
const saved = '<strong>alice@example.invalid</strong> voted <strong>Approve</strong>: &lt;script&gt;';
const event = frappe.dinext.localizeApprovalEvent(saved);
assert.equal(event, '<strong>alice@example.invalid</strong> выбрал(а) <strong>Согласовать</strong>: &lt;script&gt;');
assert.equal(frappe.dinext.localizeApprovalEvent('My arbitrary note says voted Approve'), null);
assert.equal(frappe.dinext.localizeApprovalEvent('<img src=x onerror=alert(1)> voted Approve'), null);
language = 'en';
assert.equal(format('Manual', null, {fieldname:'completion_source'}, {}, normal), 'Manual');
console.log('approval normalization, localized canonical values and safe legacy events: PASS');
frappe.query_reports = {};
frappe.datetime = {add_days: () => '', get_today: () => ''};
vm.runInNewContext(fs.readFileSync('dinext_common/dinext_common/report/approval_duration/approval_duration.js','utf8'), context);
const dateFilters = frappe.query_reports['Approval Duration'].filters.filter((df) => ['from_date','to_date'].includes(df.fieldname));
for (const filter of dateFilters) {
  assert.equal(typeof filter.on_change, 'function', 'calendar changes must exit the card cutoff');
  const state = {cutoff: '2026-10-08 13:15:42', _no_refresh: true,
    get_filter_value() {return this.cutoff;}, set_filter_value(name, value) {this.cutoff = value;}, refresh() {}};
  filter.on_change(state);
  assert.notEqual(state.cutoff, '', 'route initialization retains the timestamp cutoff');
  state._no_refresh = false;
  filter.on_change(state);
  assert.equal(state.cutoff, '', 'manual calendar editing uses standalone calendar semantics');
}
console.log('duration calendar filter preserves route cutoff and clears it on user edits: PASS');
let inputChanged, shown, focused = false, styledDisabled = false, disabled = false;
let value = '';
let required = true;
const dialog = {fields_dict: {comment: {$input: {on(_events, handler) {inputChanged = handler;}}, set_focus() {focused = true;}}},
  $wrapper: {on(_event, handler) {shown = handler;}}, get_value() {return value;},
  disable_primary_action() {styledDisabled = true;}, enable_primary_action() {styledDisabled = false;},
  get_primary_btn() {return {prop(name, state) {assert.equal(name, "disabled"); disabled = state;}};}};
const validation = frappe.dinext.bindWorkflowCommentValidation(dialog, () => required);
assert.equal(disabled, true);
shown();
assert.equal(focused, true);
for (const invalid of ['', '   ', '<p>&nbsp;</p>', '\u200b\u0000', 'x'.repeat(4001)]) {
  value = invalid; inputChanged(); assert.equal(disabled, true);
}
value = 'Valid reason'; inputChanged(); assert.equal(disabled, false);
validation.setSubmitting(true); inputChanged(); assert.equal(disabled, true);
validation.setSubmitting(false); assert.equal(disabled, false);
required = false; value = ''; inputChanged(); assert.equal(disabled, false);
value = 'x'.repeat(4001); inputChanged(); assert.equal(disabled, true);
console.log('dialog focus, normalized validity and in-flight primary-button state: PASS');
const nested = '&amp;lt;b&amp;gt;&amp;lt;/b&amp;gt;';
assert.equal(normalize(nested), '&lt;b&gt;&lt;/b&gt;');
let submitted;
frappe.ui.Dialog = class {
  constructor(options) {
    this.options = options;
    this.fields_dict = {comment: {$input: {on() {}}, set_focus() {}}};
    this.$wrapper = {on() {}, one() {}};
  }
  get_value() { return nested; }
  get_primary_btn() { return {prop() {}}; }
  disable_primary_action() {}
  enable_primary_action() {}
  show() {}
  hide() {}
};
const single = frappe.dinext.withWorkflowComment({action: 'Approve', comment_is_required: 1}, (raw) => {submitted = raw;});
await single.options.primary_action();
assert.equal(submitted, nested, 'single dialog must submit raw input for exactly one server normalization');
assert.equal(frappe.dinext.localizeApprovalEvent('<strong>alice@example.invalid</strong> voted <strong>Approve</strong>: It&apos;s fine'),
  '<strong>alice@example.invalid</strong> voted <strong>Approve</strong>: It\'s fine');
console.log('single raw nested-entity submission and legacy apostrophes: PASS');

const parityCases = JSON.parse(fs.readFileSync('dinext_common/tests/fixtures/approval_comment_normalization.json', 'utf8'));
assert.deepEqual(parityCases.map(({raw}) => normalize(raw)), parityCases.map(({normalized}) => normalized),
  'client matches authoritative Python normalization without joining split references');
console.log('split controls, tags, numeric and nested entities match authoritative Python: PASS');

vm.runInNewContext(fs.readFileSync('dinext_common/dinext_common/report/my_approval_history/my_approval_history.js', 'utf8'), context);
for (const lang of ['ru', 'en', 'ru']) {
  language = lang;
  const filter = {df: {options: '\nManual\nSigned Link\nBulk\nAutomatic Unchanged'},
    value: 'Manual', get_value() {return this.value;},
    refresh() {}, set_input(value) {this.value = value;}};
  frappe.query_reports['My Approval History'].onload({get_filter: () => filter});
  assert.equal(filter.df.options.find(option => option.value === 'Manual').label, lang === 'ru' ? 'Вручную' : 'Manual');
  assert.equal(filter.get_value(), 'Manual');
  assert.equal(filter.df.options[0], '', 'blank options must remain scalar for deployed Select controls');
}
console.log('history completion filter translates labels and retains canonical values across reuse: PASS');

{
  const filters = [
    frappe.dinext.approvalOptionalTransitionsFilter(),
    { fieldname: "workflow", on_change() {} },
  ];
  frappe.dashboards = { chart_sources: {} };
  frappe.provide = () => {};
  frappe.report_utils = { async get_report_filters(reportName) {
    assert.equal(reportName, "My Approvals");
    return filters;
  } };
  const path = "dinext_common/dinext_common/dashboard_chart_source/my_approvals/my_approvals.js";
  vm.runInNewContext(fs.readFileSync(path, "utf8"), context);

  const source = frappe.dashboards.chart_sources["My Approvals"];
  assert.equal(source.method, "dinext_common.workflow_approval.dashboard.get_chart_data");
  const sourceFilters = await source.filters;
  assert.equal(sourceFilters.some(({ fieldname }) => fieldname === "include_optional_transitions"), false);
  assert.equal(sourceFilters.find(({ fieldname }) => fieldname === "workflow").on_change, undefined);
  assert.equal(filters[0].default, 0);
  assert.equal(typeof filters[1].on_change, "function");

  const core = {
    dashboard_utils: { get_all_filters() {}, get_filters_for_chart_type() {} },
    widget: { widget_factory: { chart: class { fetch() {} setup_filter_dialog() {} } } },
  };
  const getFilters = core.dashboard_utils.get_filters_for_chart_type;
  const { fetch, setup_filter_dialog } = core.widget.widget_factory.chart.prototype;
  vm.runInNewContext(fs.readFileSync("dinext_common/public/js/dashboard_filters_fix.js", "utf8"), { frappe: core });
  assert.equal(core.dashboard_utils.get_filters_for_chart_type, getFilters);
  assert.equal(core.widget.widget_factory.chart.prototype.fetch, fetch);
  assert.equal(core.widget.widget_factory.chart.prototype.setup_filter_dialog, setup_filter_dialog);
  console.log("The native chart source preserves report filters and standard chart methods: PASS");
}

{
  const router = {
    on() {},
    render() {},
    convert_to_standard_route(route) { return route; },
    slug(name) { return name.toLowerCase(); },
  };
  const { render, convert_to_standard_route } = router;
  const frappe = { dinext: {}, router };

  vm.runInNewContext(fs.readFileSync("dinext_common/public/js/workflow_approval.js", "utf8"), {
    frappe, window: { frappe }, document: {}, $: () => ({ on() {} }),
  });

  assert.equal(router.render, render);
  assert.equal(router.convert_to_standard_route, convert_to_standard_route);
  console.log("The approval script preserves both Frappe router methods: PASS");
}
