import { registry } from "@web/core/registry";
import { stepUtils } from "@web_tour/tour_utils";

const tours = registry.category("web_tour.tours");
const { DateTime } = luxon;

/** Fill a many2one by typing and choosing the first dropdown entry containing ``text``. */
function m2o(field, text, selector = "") {
    return [
        {
            content: `Type ${text} in ${field}`,
            trigger: `${selector} .o_field_widget[name='${field}'] input`,
            run: `edit ${text}`,
        },
        {
            content: `Pick ${text} in ${field}`,
            trigger: `.o-autocomplete--dropdown-item:contains('${text}')`,
            run: "click",
        },
    ];
}

function fmtDate(days) {
    return DateTime.now().plus({ days }).toFormat("MM/dd/yyyy");
}

// (a) member creation: validation error first, then fixed
tours.add("mc_tour_member", {
    steps: () => [
        { trigger: ".o_form_view .o_field_widget[name='name'] input", run: "edit Tour Member" },
        { trigger: ".o_field_widget[name='mc_code'] input", run: "edit TM001" },
        { trigger: ".o_field_widget[name='nid_no'] input", run: "edit 123" },
        { trigger: ".o_field_widget[name='father_name'] input", run: "edit Tour Father" },
        { trigger: ".o_field_widget[name='mother_name'] input", run: "edit Tour Mother" },
        { trigger: ".o_field_widget[name='mobile'] input", run: "edit 01712345678" },
        ...m2o("mc_territory_id", "Rampura"),
        { trigger: ".o_field_widget[name='street'] input", run: "edit Main Road" },
        { trigger: ".o_field_widget[name='city'] input", run: "edit Dhaka" },
        { trigger: ".o_field_x2many_list_row_add button", run: "click" },
        { trigger: ".o_data_row.o_selected_row .o_field_widget[name='name'] input", run: "edit Tour Nominee" },
        { trigger: ".o_data_row.o_selected_row .o_field_widget[name='relation'] input", run: "edit Wife" },
        { content: "Save with invalid NID", trigger: ".o_form_button_save", run: "click" },
        {
            content: "Validation error is displayed",
            trigger: ".modal .modal-body:contains('NID must contain digits only')",
        },
        { trigger: ".modal .modal-footer .btn-primary, .modal .modal-footer button", run: "click" },
        { trigger: ".o_field_widget[name='nid_no'] input", run: "edit 1234567890" },
        ...stepUtils.saveForm(),
        {
            content: "Member saved",
            trigger: ".o_field_widget[name='nid_no']:contains('1234567890'), .o_field_widget[name='nid_no'] input:value('1234567890')",
        },
    ],
});

// (b) account + loan: 1150 / 47 / 13 shown, confirm
tours.add("mc_tour_account_loan", {
    steps: () => [
        { trigger: ".o_field_widget[name='name'] input", run: "edit TA-001" },
        ...m2o("partner_id", "Tour Borrower"),
        ...m2o("account_type_id", "General Savings"),
        ...stepUtils.saveForm(),
    ],
});

tours.add("mc_tour_loan", {
    steps: () => [
        ...m2o("account_id", "TA-001"),
        ...m2o("duration_type_id", "6 Months"),
        ...m2o("collection_type_id", "Weekly"),
        { trigger: ".o_notebook .nav-link:contains('Pricing')", run: "click" },
        { trigger: ".o_field_widget[name='principal'] input", run: "edit 1000" },
        { trigger: ".o_field_widget[name='actual_installment_amount'] input", run: "edit 60" },
        { trigger: ".o_notebook .nav-link:contains('Schedule')", run: "click" },
        {
            trigger: ".o_field_widget[name='first_collection_date'] input",
            run: `edit ${fmtDate(7)}`,
        },
        { trigger: ".o_notebook .nav-link:contains('Pricing')", run: "click" },
        { content: "Total payable", trigger: ".o_field_widget[name='total_payable']:contains('1,150')" },
        { content: "Installment", trigger: ".o_field_widget[name='installment_amount']:contains('47')" },
        { content: "Savings per visit", trigger: ".o_field_widget[name='savings_amount']:contains('13')" },
        ...stepUtils.saveForm(),
        { content: "Confirm", trigger: "button[name='action_confirm']", run: "click" },
        {
            content: "Running",
            trigger: ".o_statusbar_status .o_arrow_button_current:contains('Running')",
        },
    ],
});

// (c) keyboard entry on today's sheet
tours.add("mc_tour_sheet", {
    steps: () => [
        { content: "first line savings", trigger: ".o_data_row:eq(0) td[name='savings']", run: "click" },
        { trigger: ".o_data_row:eq(0) td[name='savings'] input", run: "edit 25" },
        { trigger: ".o_data_row:eq(0) td[name='savings'] input", run: "press Tab" },
        { trigger: ".o_data_row:eq(0) td[name='installment'] input", run: "edit 95" },
        { trigger: ".o_data_row:eq(0) td[name='installment'] input", run: "press Enter" },
        { trigger: ".o_data_row:eq(0) td[name='dps'] input", run: "edit 30" },
        { content: "Enter moves to the next row", trigger: ".o_data_row:eq(0) td[name='dps'] input", run: "press Enter" },
        { trigger: ".o_data_row:eq(1) td[name='savings'] input", run: "edit 25" },
        { trigger: ".o_data_row:eq(1) td[name='savings'] input", run: "press Tab" },
        { trigger: ".o_data_row:eq(1) td[name='installment'] input", run: "edit 95" },
        { trigger: ".o_data_row:eq(1) td[name='installment'] input", run: "press Tab" },
        { trigger: ".o_data_row:eq(1) td[name='dps'] input", run: "edit 30" },
        { trigger: ".o_form_sheet_bg, .o_form_view", run: "click" },
        { content: "Totals", trigger: ".o_list_footer .o_list_number:contains('300')" },
        { content: "Post", trigger: "button[name='action_post']", run: "click" },
        { trigger: ".o_statusbar_status .o_arrow_button_current:contains('Posted')" },
    ],
});

// (d) reports
function openReport(menu) {
    return [
        { content: "Reports menu", trigger: ".o_menu_sections .dropdown-toggle:contains('Reports')", run: "click" },
        { content: `Open ${menu}`, trigger: `.o-dropdown--menu .dropdown-item:contains('${menu}')`, run: "click" },
    ];
}

function printWizard() {
    return [
        { content: "Print", trigger: ".modal button[name='action_print']", run: "click" },
        // close_on_report_download: the wizard closes itself once the report is downloaded
        { content: "Wizard closed after download", trigger: "body:not(:has(.modal))" },
        { content: "No error", trigger: "body:not(:has(.o_error_dialog))" },
    ];
}

const reportMenus = [
    "Daily Cash Book", "Income vs Expense", "Date-wise Income & Expense",
    "Date-wise Collection & Distribution", "Loan Distribution List", "Saving Return List",
];

tours.add("mc_tour_reports", {
    steps: () => [
        ...openReport("Print Collection Sheet"),
        ...m2o("territory_id", "Rampura", ".modal"),
        ...printWizard(),
        ...openReport("Print Collection Sheet"),
        ...m2o("territory_id", "Rampura", ".modal"),
        { trigger: ".modal .o_field_widget[name='format'] label:contains('Karim Daily')", run: "click" },
        ...printWizard(),
        ...openReport("Print Collection Sheet"),
        ...m2o("territory_id", "Rampura", ".modal"),
        { trigger: ".modal .o_field_widget[name='format'] label:contains('Karim Weekly')", run: "click" },
        ...printWizard(),
        ...reportMenus.flatMap((menu) => [...openReport(menu), ...printWizard()]),
    ],
});

// (e) change manager
tours.add("mc_tour_change_manager", {
    steps: () => [
        { trigger: "button[name='action_change_manager']", run: "click" },
        ...m2o("user_id", "Collector Two", ".modal"),
        { trigger: ".modal .o_field_widget[name='reason'] input", run: "edit Rotation" },
        { trigger: ".modal button[name='action_apply']", run: "click" },
        { content: "New manager shown", trigger: ".o_form_view .o_field_widget[name='manager_id']:contains('Collector Two')" },
    ],
});

// (f) close loan
tours.add("mc_tour_close_loan", {
    steps: () => [
        { trigger: "button[name='action_open_close_wizard']", run: "click" },
        { trigger: ".modal .o_field_widget[name='option'] input[data-value='writeoff']", run: "click" },
        { trigger: ".modal .o_field_widget[name='reason'] textarea", run: "edit Tour write-off" },
        { trigger: ".modal button[name='action_close']", run: "click" },
        { trigger: ".o_statusbar_status .o_arrow_button_current:contains('Closed')" },
    ],
});

// (g) collector sees only his own territory
tours.add("mc_tour_collector_scope", {
    steps: () => [
        { content: "Own territory is listed", trigger: ".o_list_view .o_data_row:contains('Rampura')" },
        { content: "Other territories are hidden", trigger: ".o_list_view:not(:has(.o_data_row:contains('Mirpur'))):not(:has(.o_data_row:contains('Savar')))" },
    ],
});
