"""Aggregate and re-export report-related views for convenience imports."""

from horilla.contrib.reports.views.core import (
    ReportNavbar,
    ReportsListView,
    FavouriteReportsListView,
    CreateFolderView,
    ReportFolderListView,
    FavouriteReportFolderListView,
    ReportFolderDetailView,
    MarkFolderAsFavouriteView,
    MarkReportAsFavouriteView,
    ReportDeleteView,
    FolderDeleteView,
    SearchAvailableFieldsView,
)
from horilla.contrib.reports.views.default_reports import (
    LoadDefaultReportsModalView,
    CreateSelectedDefaultReportsView,
)
from horilla.contrib.reports.views.export_views import ReportExportView
from horilla.contrib.reports.views.report_crud import (
    ChangeChartTypeView,
    CreateReportView,
    UpdateReportView,
    MoveReportView,
    MoveFolderView,
    GetModuleColumnsHTMXView,
    ReportUpdateView,
    DiscardReportChangesView,
    SaveReportChangesView,
)
from horilla.contrib.reports.views.report_detail import ReportDetailView
from horilla.contrib.reports.views.report_filter_detail import ReportDetailFilteredView
from horilla.contrib.reports.views.report_preview import (
    ToggleAggregateView,
    UpdateAggregateFunctionView,
    UpdateTopLimitView,
    AddColumnView,
    RemoveColumnView,
    AddFilterFieldView,
    ApplyFiltersView,
    ReportFilterRowBodyView,
    ReportFilterRowView,
    RemoveFilterView,
    ToggleRowGroupView,
    RemoveRowGroupView,
    ToggleColumnGroupView,
    RemoveColumnGroupView,
    RemoveAggregateColumnView,
)

__all__ = [
    # core
    "ReportNavbar",
    "ReportsListView",
    "FavouriteReportsListView",
    "CreateFolderView",
    "ReportFolderListView",
    "FavouriteReportFolderListView",
    "ReportFolderDetailView",
    "MarkFolderAsFavouriteView",
    "MarkReportAsFavouriteView",
    "ReportDeleteView",
    "FolderDeleteView",
    "SearchAvailableFieldsView",
    # default_reports
    "LoadDefaultReportsModalView",
    "CreateSelectedDefaultReportsView",
    # export_views
    "ReportExportView",
    # report_crud
    "ChangeChartTypeView",
    "CreateReportView",
    "UpdateReportView",
    "MoveReportView",
    "MoveFolderView",
    "GetModuleColumnsHTMXView",
    "ReportUpdateView",
    "DiscardReportChangesView",
    "SaveReportChangesView",
    # report_detail
    "ReportDetailView",
    # report_filter_detail
    "ReportDetailFilteredView",
    # report_preview
    "ToggleAggregateView",
    "UpdateAggregateFunctionView",
    "UpdateTopLimitView",
    "AddColumnView",
    "RemoveColumnView",
    "AddFilterFieldView",
    "ApplyFiltersView",
    "ReportFilterRowBodyView",
    "ReportFilterRowView",
    "RemoveFilterView",
    "ToggleRowGroupView",
    "RemoveRowGroupView",
    "ToggleColumnGroupView",
    "RemoveColumnGroupView",
    "RemoveAggregateColumnView",
]
