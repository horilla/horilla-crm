/**
 * Default home dashboard: chart rendering and layout (reorder) editing.
 *
 * Loaded by home/home.html when is_default_home is true. The script tag
 * carries the endpoints, the CSRF token and the dashboard being shown:
 *   data-save-url, data-reset-url, data-csrf-token, data-scope
 * Chart data comes from sibling elements with class "js-default-chart-data"
 * (data-chart-key, data-chart-type) wrapping a json_script block.
 * Cards are reordered inside their card group (".default-home-card-group"), never
 * between card groups. The layout is saved as {kpis: [card key, ...], cards: [card key, ...]}.
 * Re-runs on every HTMX swap of the home view, like the inline script it
 * replaces.
 */
(function () {
  var script = document.currentScript;
  var dataset = (script && script.dataset) || {};
  var DEFAULT_HOME_SAVE_URL = dataset.saveUrl || "";
  var DEFAULT_HOME_RESET_URL = dataset.resetUrl || "";
  var DEFAULT_HOME_CSRF_TOKEN = dataset.csrfToken || "";
  var DEFAULT_HOME_SCOPE = dataset.scope || "";

  function initializeCharts() {
    document.querySelectorAll(".js-default-chart-data").forEach(function (holder) {
      var dataEl = holder.querySelector('script[type="application/json"]');
      if (!dataEl) return;
      var chartData;
      try {
        chartData = JSON.parse(dataEl.textContent);
      } catch (e) {
        return;
      }
      initializeDefaultChart(
        holder.dataset.chartKey,
        chartData,
        holder.dataset.chartType
      );
    });
  }

  function initializeDefaultChart(chartKey, chartData, chartType) {
    const chartDom = document.getElementById('default-chart-' + chartKey);
    if (chartDom && typeof echarts !== 'undefined' && typeof EChartsConfig !== 'undefined') {
      var key = 'default-chart-' + chartKey;
      if (window.chartInstances && window.chartInstances[key] && window.chartInstances[key].instance) {
        try { window.chartInstances[key].instance.dispose(); } catch (e) {}
      }
      const myChart = echarts.init(chartDom);

      const config = {
        type: chartType,
        labels: chartData.labels,
        data: chartData.data,
        labelField: chartData.labelField,
        colors: EChartsConfig.defaultColors,
        urls: chartData.urls || [],
        stackedData: chartData.stackedData,
        hasMultipleGroups: chartData.hasMultipleGroups
      };

      const option = EChartsConfig.getChartOption(config);
      myChart.setOption(option);

      if (chartData.urls && chartData.urls.length > 0) {
        EChartsConfig.attachClickHandler(myChart, chartData.urls);
      }

      if (typeof window.chartInstances === 'undefined') {
        window.chartInstances = {};
      }
      window.chartInstances[key] = { instance: myChart, config: config };

      setTimeout(function() { myChart.resize(); }, 350);

      window.addEventListener('resize', function() {
        myChart.resize();
      });
    }
  }

  // Called from inline onclick handlers in home/home.html. Exported before the first chart
  // render so a chart that throws cannot leave the Reorder button dead.
  window.initializeDefaultChart = initializeDefaultChart;
  window.initializeCharts = initializeCharts;
  window.toggleDefaultHomeEditMode = toggleDefaultHomeEditMode;
  window.saveDefaultHomeOrder = saveDefaultHomeOrder;
  window.resetDefaultHomeToDefault = resetDefaultHomeToDefault;

  if (typeof EChartsConfig !== 'undefined') {
    EChartsConfig.whenPageReady(initializeCharts);
  }

  var groupSortables = [], defaultHomeEditMode = false;

  function cardGroupGrids() {
    return Array.prototype.slice.call(
      document.querySelectorAll('.default-home-card-group[data-group-id]')
    );
  }

  function setEditChrome(editing) {
    var $view = $('#default-home-view');
    $('#editLayoutBtn').toggleClass('hidden', editing);
    $('#editModeActions').toggleClass('hidden', !editing).toggleClass('flex', editing);
    // The date range and the dashboard switch reload the page, which would drop the edit.
    $('#dateRangeFilterContainer, #scopeSwitchContainer').toggleClass('hidden', editing);
    $view.toggleClass('edit-mode', editing);
    $view.find('.edit-drag-handle').toggleClass('hidden', !editing);
  }

  function toggleDefaultHomeEditMode() {
    defaultHomeEditMode = !defaultHomeEditMode;
    setEditChrome(defaultHomeEditMode);
    if (defaultHomeEditMode) {
      initDefaultHomeSortables();
    } else {
      destroyDefaultHomeSortables(true);
    }
  }

  function initDefaultHomeSortables() {
    if (typeof Sortable === 'undefined') return;
    var opts = window.getHorillaDashboardSortableOptions
      ? window.getHorillaDashboardSortableOptions({ dataIdAttr: "data-id" })
      : { handle: '.edit-drag-handle', animation: 150, ghostClass: 'opacity-50', dataIdAttr: 'data-id' };
    cardGroupGrids().forEach(function (grid) {
      if (window.prepareHorillaDashboardSortableContainer) {
        window.prepareHorillaDashboardSortableContainer(grid);
      }
      groupSortables.push({ grid: grid, sortable: Sortable.create(grid, opts) });
    });
  }

  function destroyDefaultHomeSortables(restoreOriginal) {
    groupSortables.forEach(function (entry) {
      if (window.resetHorillaDashboardSortableContainer) {
        window.resetHorillaDashboardSortableContainer(entry.grid, restoreOriginal);
      }
      entry.sortable.destroy();
    });
    groupSortables = [];
  }

  function collectCardGroups() {
    var cardGroups = {};
    groupSortables.forEach(function (entry) {
      cardGroups[entry.grid.dataset.groupId] = window.collectHorillaDashboardSortableOrder
        ? window.collectHorillaDashboardSortableOrder(entry.grid, entry.sortable)
        : entry.sortable.toArray().filter(Boolean);
    });
    return cardGroups;
  }

  function saveDefaultHomeOrder() {
    $.ajax({
      url: DEFAULT_HOME_SAVE_URL,
      method: 'POST',
      contentType: 'application/json',
      data: JSON.stringify({ scope: DEFAULT_HOME_SCOPE, order: collectCardGroups() }),
      headers: { 'X-CSRFToken': DEFAULT_HOME_CSRF_TOKEN },
    }).done(function(res) {
      if (res && res.success) {
        $('#setToDefaultBtn').toggleClass('hidden', !res.is_custom);
        defaultHomeEditMode = false;
        setEditChrome(false);
        destroyDefaultHomeSortables(false);
      } else {
        destroyDefaultHomeSortables(true);
        applyDefaultHomeOrder(res && res.order);
      }
      $('#reloadMessagesButton').click();
    }).fail(function() {
      destroyDefaultHomeSortables(true);
      $('#reloadMessagesButton').click();
    });
  }

  function applyDefaultHomeOrder(order) {
    if (order && order.kpis && order.cards) {
      Object.keys(order).forEach(function (groupId) {
        reorderElementsByIdList(groupId, order[groupId]);
      });
    } else {
      window.location.reload();
    }
  }

  function reorderElementsByIdList(groupId, idList) {
    var container = document.querySelector(
      '.default-home-card-group[data-group-id="' + groupId + '"]'
    );
    if (!container || !idList.length) return;
    var byId = {};
    container.querySelectorAll(':scope > [data-id]').forEach(function(n) {
      byId[n.getAttribute('data-id')] = n;
    });
    idList.forEach(function(id) {
      if (byId[id]) container.appendChild(byId[id]);
    });
  }

  function resetDefaultHomeToDefault() {
    $('#setToDefaultBtn').prop('disabled', true);
    $.ajax({
      url: DEFAULT_HOME_RESET_URL,
      method: 'POST',
      data: { scope: DEFAULT_HOME_SCOPE },
      headers: { 'X-CSRFToken': DEFAULT_HOME_CSRF_TOKEN },
      success: function() {
        toggleDefaultHomeEditMode();
        window.location.reload();
      },
      complete: function() {
        $('#setToDefaultBtn').prop('disabled', false);
      },
      error: function() {
        window.location.reload();
      },
    });
  }
})();
