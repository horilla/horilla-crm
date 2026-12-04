/**
 * Scripts shared by the role, user and bulk-assign permission pages.
 *
 * - Bulk assign: helpers that read the selected users, and keep the hidden
 *   `selected-user-ids` field in sync with the select2 user picker.
 * - Role page: highlights the active tab button.
 * - Permission checkboxes:
 * - toggle*Checked / toggleAll*Checked: called from the checkboxes' hx-on
 *   handlers to tick or untick everything under a model / under "Select All".
 * - The delegated handlers below keep the checkboxes in step the other way.
 *
 * A model's checkbox is ticked only when every permission under it is ticked,
 * and the "Select All" checkbox only when every model checkbox is ticked.
 * Used by the role, user and bulk-assign permission pages (bulk rows use the
 * "bulk-" class prefix). Handlers are delegated, so rows swapped in by a
 * search are covered too.
 */
// ---- Bulk assign: selected users ----
function getBulkSelectedUsers() {
    var users = [];
    $('#selected-users option:selected').each(function () {
        users.push($(this).val());
    });
    return users;
}
function updateSelectedUserIds() {
    var users = getBulkSelectedUsers();
    $('#selected-user-ids').val(users.join(','));
    console.log('Updated selected user IDs:', users.join(','));
}
function getSelectedUserIds() {
    updateSelectedUserIds();
    return $('#selected-user-ids').val();
}

$(document).ready(function () {
    // Bulk assign page
    $('#selected-users').on('select2:select select2:unselect', function () {
        updateSelectedUserIds();
    });
    if ($('#selected-users').length) {
        setTimeout(updateSelectedUserIds, 500);
    }

    // Role page: active tab button
    const tabButtons = document.querySelectorAll('.fu-tab-btn');
    tabButtons.forEach((btn) => {
        btn.addEventListener('click', (e) => {
            e.preventDefault();

            tabButtons.forEach((b) => {
                b.classList.remove('bg-primary-600', 'text-white');
                b.classList.add('bg-primary-200', 'text-primary-600');
            });

            btn.classList.remove('bg-primary-200', 'text-primary-600');
            btn.classList.add('bg-primary-600', 'text-white');
        });
    });
});

// ---- Permission checkboxes ----
// Model checkbox -> all permissions of that model.
function toggleChecked($elm) {
    $elm.closest('.permItem').find('.individual-perm').prop('checked', $elm.is(':checked'));
}
function toggleUserChecked($elm) {
    toggleChecked($elm);
}
function toggleBulkChecked($elm) {
    $elm.closest('.bulk-permItem').find('.bulk-individual-perm').prop('checked', $elm.is(':checked'));
}

// "Select All" -> every model checkbox and permission.
function toggleAllChecked(el) {
    $('#followup-contents')
        .find('.model-select-all, .individual-perm')
        .prop('checked', $(el).is(':checked'));
}
function toggleAllUserChecked(el) {
    $('.model-select-all, .individual-perm').prop('checked', $(el).is(':checked'));
}
function toggleAllBulkChecked(el) {
    $('.bulk-model-select-all, .bulk-individual-perm').prop('checked', $(el).is(':checked'));
}

(function ($) {
    var MASTER = '#master-select-all, #master-select-all-user';
    var PREFIXES = ['', 'bulk-'];

    function allChecked($boxes) {
        return $boxes.length > 0 && $boxes.filter(':not(:checked)').length === 0;
    }

    function syncMaster(prefix) {
        $(MASTER).prop('checked', allChecked($('.' + prefix + 'permItem .' + prefix + 'model-select-all')));
    }

    PREFIXES.forEach(function (prefix) {
        var perm = '.' + prefix + 'individual-perm';
        var model = '.' + prefix + 'model-select-all';
        var item = '.' + prefix + 'permItem';

        $(document)
            .off('change.permSync' + prefix)
            .on('change.permSync' + prefix, perm, function () {
                var $row = $(this).closest(item);
                $row.find(model).prop('checked', allChecked($row.find(perm)));
                syncMaster(prefix);
            })
            .on('change.permSync' + prefix, item + ' ' + model, function () {
                syncMaster(prefix);
            });
    });
})(jQuery);
