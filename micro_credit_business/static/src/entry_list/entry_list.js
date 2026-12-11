import { registry } from "@web/core/registry";
import { listView } from "@web/views/list/list_view";
import { ListRenderer } from "@web/views/list/list_renderer";

/**
 * Collection entry sheet list (js_class="mc_entry_list").
 *  - header-click sorting is disabled (rows stay in sheet order),
 *  - Enter behaves exactly like Tab (next editable cell, wrapping to next row).
 * Native Tab / Shift+Tab navigation of the editable list is reused as is.
 */
export class McEntryListRenderer extends ListRenderer {
    isSortable() {
        return false;
    }

    onClickSortColumn() {
        return;
    }

    onCellKeydownEditMode(hotkey, cell, group, record) {
        if (hotkey === "enter") {
            hotkey = "tab";
        }
        return super.onCellKeydownEditMode(hotkey, cell, group, record);
    }
}

export const mcEntryListView = {
    ...listView,
    Renderer: McEntryListRenderer,
};

registry.category("views").add("mc_entry_list", mcEntryListView);
