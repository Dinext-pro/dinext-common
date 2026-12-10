function sparse_filters(filters) {

    if (Array.isArray(filters)) {

            filters.forEach((filter)=> {
                    if(filter[1].includes('_assign') || filter[1].includes('_liked_by')) {
                            if (filter[2] === '=') {
                                    filter[2] = 'like';
                                    filter[3] = '%'+filter[3]+'%';
                            }
                    }
            })

    } else {

            if (typeof filters === 'object' && filters != null) {
                    Object.keys(filters).forEach((key) => {
                            let filter = filters[key];
                            if (Array.isArray(filter)) {
                                    if (filter[1].includes('_assign') || filter[1].inculdes('_liked_by')){
                                            if (filter[2] === '=') {
                                                    filter[2] = 'like';
                                                    filter[3] = '%'+filter[3]+'%';
                                            }
                                    }
                            }
                    })
            }

    }

    return filters;
}

const originalGetAllFilters = frappe.dashboard_utils.get_all_filters;  

frappe.dashboard_utils.get_all_filters = function() {  
    return sparse_filters( originalGetAllFilters.apply(this, arguments) );
};

const approvalWorkspaceChartNames = new Set([
    "Pending approvals by document type",
    "Open tasks by approver",
    "Open task age by approver",
    "Open rounds by document type",
    "Approval duration by document type",
    "Approval Deadline Discipline Trend",
]);

const approvalOptionalTransitions = "include_optional_transitions";
const isApprovalWorkspaceChart = (chart) =>
    chart?.chart_type === "Report" && chart.is_standard && approvalWorkspaceChartNames.has(chart.name);

const originalGetFiltersForChartType = frappe.dashboard_utils.get_filters_for_chart_type;

frappe.dashboard_utils.get_filters_for_chart_type = async function (chart) {
    const filters = await originalGetFiltersForChartType.call(this, chart);
    if (!isApprovalWorkspaceChart(chart) || !Array.isArray(filters)) {
        return filters;
    }
    return filters.filter(({ fieldname }) => fieldname !== approvalOptionalTransitions)
        .map(({ onchange, ...definition }) => definition);
};

const approvalChartWidget = frappe.widget.widget_factory.chart.prototype;
const originalChartFetch = approvalChartWidget.fetch;
const originalChartFilterDialog = approvalChartWidget.setup_filter_dialog;

approvalChartWidget.fetch = function (filters, ...args) {
    if (isApprovalWorkspaceChart(this.chart_doc)) {
        this.filters = { ...filters, [approvalOptionalTransitions]: 0 };
        filters = this.filters;
    }
    return originalChartFetch.call(this, filters, ...args);
};

approvalChartWidget.setup_filter_dialog = function (fields) {
    if (!isApprovalWorkspaceChart(this.chart_doc)) {
        return originalChartFilterDialog.call(this, fields);
    }
    // Frappe creates a temporary QueryReport for the dialog's fields.
    const report = frappe.query_report;
    try {
        return originalChartFilterDialog.call(this, fields);
    } finally {
        frappe.query_report = report;
    }
};
