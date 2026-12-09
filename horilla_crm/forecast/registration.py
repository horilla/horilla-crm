"""
Feature registration for Forecast app.
"""

# First party imports (Horilla)
from horilla.registry.feature import register_model_for_feature

register_model_for_feature(
    app_label="forecast",
    model_name="ForecastType",
    features=["import_data", "export_data"],
)

# Forecasts (target, pipeline, commit and closed amounts per owner and period)
# can be reported on, for example "Forecast vs Target by Owner".
register_model_for_feature(
    app_label="forecast",
    model_name="Forecast",
    features=["report_choices"],
)

# A target (who, which period, how much) can be summed, grouped and listed on a
# dashboard component, e.g. "Targets by Owner" next to what each owner closed.
register_model_for_feature(
    app_label="forecast",
    model_name="ForecastTarget",
    features=["dashboard_component"],
)
