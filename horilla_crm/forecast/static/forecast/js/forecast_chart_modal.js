(function() {
  var box = document.getElementById('contentModalBox');
  if (box) {
    box.classList.add('!max-w-[90vw]', '!md:max-w-[800px]', '!lg:max-w-[1100px]');
  }
})();

/*
 * Chart Analysis: every chart is built by Horilla's chart library (EChartsConfig in
 * horilla_charts.js), the same one the dashboards use, so they look and behave alike.
 *
 *   Forecast vs Actual   clustered_column   target next to actual, per period
 *   Trend                multi_line         target (dashed) and actual over the periods;
 *                                           with a single period a line says nothing, so
 *                                           stacked_target shows what is in hand against
 *                                           the target instead
 *   Forecast Category    stacked_vertical   closed, commit, best case and pipeline per
 *                                           period; a single period is a share of a
 *                                           whole, so it is a donut
 */
(function() {
  var chartDataEl = document.getElementById('forecast-modal-chart-data');
  if (!chartDataEl || typeof EChartsConfig === 'undefined' || typeof echarts === 'undefined') return;
  var labels = document.getElementById('forecast-modal-chart-labels').dataset;
  var payload = JSON.parse(chartDataEl.textContent);
  var categories = payload.categories || [];
  var fva = payload.forecast_vs_actual || {};
  var trend = payload.trend || {};
  var stackedCategory = payload.stacked_category_series || [];
  var colors = EChartsConfig.defaultColors;
  var single = categories.length === 1;

  // The library formats tooltip amounts itself; while this popup is open they follow
  // Currency Management (decimals, currency label and position) and the user's number
  // format, like the table does. Anywhere else the library's own format is used.
  var isQuantity = !!payload.is_quantity_based;
  var decimals = isQuantity ? 0 : (parseInt(labels.decimals, 10) || 0);
  var numberFormat = labels.numberFormat || 'western_format';
  function formatNumber(value, places) {
    var n = Number(value) || 0;
    var opts = { minimumFractionDigits: places, maximumFractionDigits: places };
    if (numberFormat === 'indian_format') return n.toLocaleString('en-IN', opts);
    var western = n.toLocaleString('en-US', opts);
    if (numberFormat === 'european_format') return western.replace(/,/g, 'X').replace(/\./g, ',').replace(/X/g, '.');
    if (numberFormat === 'space_format') return western.replace(/,/g, ' ').replace(/\./g, ',');
    return western;
  }
  function formatAmount(value) {
    var text = formatNumber(value, decimals);
    if (isQuantity || !labels.currency) return text;
    return labels.symbolAfter ? text + ' ' + labels.currency : labels.currency + ' ' + text;
  }
  if (!EChartsConfig._libraryFormatAmount) EChartsConfig._libraryFormatAmount = EChartsConfig._formatAmount;
  EChartsConfig._formatAmount = function(value) {
    if (document.getElementById('forecast-modal-chart-data')) return formatAmount(value);
    return EChartsConfig._libraryFormatAmount.call(EChartsConfig, value);
  };

  var chartInstances = [];
  var resizeObserver = null;

  function initEChart(domId, option) {
    var dom = document.getElementById(domId);
    if (!dom) return null;

    // Ensure container can shrink/expand inside flex/grid
    dom.style.width = '100%';

    // If modal is opened multiple times, dispose old instances on same DOM
    try {
      var existing = echarts.getInstanceByDom(dom);
      if (existing) existing.dispose();
    } catch (e) {}

    var inst = echarts.init(dom);
    inst.setOption(option, { notMerge: true });
    return inst;
  }

  function initColumnChart() {
    if (!fva.categories || fva.categories.length === 0) return null;
    var option = EChartsConfig.getChartOption({
      type: 'clustered_column',
      labels: fva.categories,
      data: [],
      colors: colors,
      labelField: labels.amount,
      stackedData: {
        categories: fva.categories,
        series: [
          { name: labels.target, data: fva.target || [] },
          { name: labels.actual, data: fva.actual || [] }
        ]
      },
      urls: []
    });
    return initEChart('forecast-modal-chart-column', option);
  }

  function initTrendChart() {
    if (!trend.categories || trend.categories.length === 0) return null;
    var config;
    if (single) {
      // what is in hand, stacked, against the target
      config = {
        type: 'stacked_target',
        labels: trend.categories,
        data: [],
        colors: colors,
        labelField: labels.amount,
        stackedData: {
          categories: trend.categories,
          series: stackedCategory.map(function(item) { return { name: item.name, data: item.data }; }),
          target: (trend.target && trend.target[0]) || 0,
          targetLabel: labels.target
        },
        urls: []
      };
      var title = document.getElementById('forecast-modal-title-trend');
      if (title && labels.coverage) title.textContent = labels.coverage;
    } else {
      config = {
        type: 'multi_line',
        labels: trend.categories,
        data: [],
        colors: colors,
        labelField: labels.amount,
        stackedData: {
          categories: trend.categories,
          series: [
            { name: labels.target, data: trend.target || [], dashed: true },
            { name: labels.actual, data: trend.actual || [] }
          ]
        },
        urls: []
      };
    }
    return initEChart('forecast-modal-chart-line', EChartsConfig.getChartOption(config));
  }

  function initCategoryChart() {
    if (categories.length === 0 || stackedCategory.length === 0) return null;
    if (single) {
      var config = {
        type: 'donut',
        labels: stackedCategory.map(function(item) { return item.name; }),
        data: stackedCategory.map(function(item) { return (item.data && item.data[0]) || 0; }),
        colors: colors,
        labelField: labels.amount,
        urls: []
      };
      return initEChart('forecast-modal-chart-stacked', EChartsConfig.getChartOption(config));
    }
    var stackedData = { categories: categories, series: stackedCategory };
    var stackedConfig = {
      type: 'stacked_vertical',
      labels: categories,
      data: stackedCategory[0] ? stackedCategory[0].data : [],
      colors: colors,
      labelField: labels.amount,
      stackedData: stackedData,
      hasMultipleGroups: true,
      urls: []
    };
    var ch = initEChart('forecast-modal-chart-stacked', EChartsConfig.getChartOption(stackedConfig));
    // Enable stacked dual-legend toggling (category legend) for this chart.
    if (ch && typeof EChartsConfig.attachStackedDualLegendHandler === 'function') {
      EChartsConfig.attachStackedDualLegendHandler(ch, stackedConfig);
    }
    return ch;
  }

  chartInstances = [initColumnChart(), initTrendChart(), initCategoryChart()].filter(Boolean);

  function resizeCharts() {
    chartInstances.forEach(function(ch) { if (ch) ch.resize(); });
  }

  // Resize when modal content box changes size (common in HTMX + modal transitions)
  try {
    var modalBox = document.getElementById('contentModalBox');
    if (modalBox && typeof ResizeObserver !== 'undefined') {
      resizeObserver = new ResizeObserver(function() { resizeCharts(); });
      resizeObserver.observe(modalBox);
    }
  } catch (e) {}

  window.addEventListener('resize', resizeCharts);
  // Run a couple times to catch transition/layout settling
  requestAnimationFrame(resizeCharts);
  setTimeout(resizeCharts, 150);
  setTimeout(resizeCharts, 450);
})();
