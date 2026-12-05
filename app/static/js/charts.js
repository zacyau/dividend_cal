/* ECharts 封装：三种视图（累计分红 / 年度分红 / 持股变化），主题随页面切换。 */
window.DividendCharts = (function (echarts) {
  const PALETTE = {
    light: {
      text: '#4b5563', muted: '#8a94a3', axis: '#e3e7ee', splitLine: '#eef1f5',
      without: '#2f6bdc', with: '#d64545', cost: '#9aa3b2', tooltipBg: '#ffffff',
      areaWithout: 'rgba(47, 107, 220, 0.12)', areaWith: 'rgba(214, 69, 69, 0.12)',
    },
    dark: {
      text: '#a3adbb', muted: '#6b7686', axis: '#273040', splitLine: '#1f2632',
      without: '#5b8dff', with: '#ff6b6b', cost: '#6b7686', tooltipBg: '#151a22',
      areaWithout: 'rgba(91, 141, 255, 0.18)', areaWith: 'rgba(255, 107, 107, 0.18)',
    },
  };

  const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const compact = (v) => {
    const n = Number(v) || 0;
    const abs = Math.abs(n);
    if (abs >= 1e8) return (n / 1e8).toFixed(2).replace(/\.?0+$/, '') + '亿';
    if (abs >= 1e4) {
      const w = n / 1e4;
      return (abs >= 1e6 ? w.toFixed(0) : w.toFixed(1).replace(/\.0$/, '')) + '万';
    }
    return String(Math.round(n));
  };
  const money = (v) => '¥' + Number(v || 0).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  function base(p) {
    return {
      animation: !reduced,
      animationDuration: 500,
      color: [p.without, p.with],
      grid: { left: 4, right: 12, top: 44, bottom: 4, containLabel: true },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'line', lineStyle: { color: p.axis } },
        backgroundColor: p.tooltipBg,
        borderColor: p.axis,
        textStyle: { color: p.text, fontSize: 12 },
        extraCssText: 'box-shadow:0 8px 24px rgba(0,0,0,.12);border-radius:10px;',
      },
      legend: {
        top: 0,
        left: 0,
        icon: 'roundRect',
        itemWidth: 10,
        itemHeight: 10,
        itemGap: 16,
        textStyle: { color: p.text, fontSize: 12 },
      },
      xAxis: {
        type: 'category',
        axisLine: { lineStyle: { color: p.axis } },
        axisTick: { show: false },
        axisLabel: { color: p.text, fontSize: 12 },
      },
      yAxis: {
        type: 'value',
        scale: true,
        axisLabel: { color: p.muted, fontSize: 11, formatter: compact },
        splitLine: { lineStyle: { color: p.splitLine } },
      },
    };
  }

  function markPointAt(idx, data, color, p) {
    if (idx === null || idx === undefined || !data[idx]) return undefined;
    return {
      data: [{ coord: [idx, data[idx].total_cash_dividend] }],
      symbol: 'circle',
      symbolSize: 9,
      itemStyle: { color, borderColor: p.tooltipBg, borderWidth: 2 },
      label: { show: true, position: 'top', formatter: '回本', color, fontSize: 11, fontWeight: 500 },
    };
  }

  function cumulativeOption(ctx, p) {
    const labels = ctx.years;
    const totalCost = ctx.result.total_cost;
    const w = ctx.result.without_reinvest.yearly_data;
    const r = ctx.result.with_reinvest.yearly_data;
    return {
      ...base(p),
      xAxis: { ...base(p).xAxis, boundaryGap: false, data: labels },
      yAxis: { ...base(p).yAxis, axisLabel: { ...base(p).yAxis.axisLabel, formatter: (v) => '¥' + compact(v) } },
      series: [
        {
          name: '不再投入 累计分红',
          type: 'line',
          smooth: 0.25,
          // 只有 1~2 年数据时隐藏符号会导致图表看起来是空白
          showSymbol: labels.length <= 2,
          symbolSize: 8,
          lineStyle: { width: 2.5 },
          areaStyle: { color: p.areaWithout },
          emphasis: { focus: 'series' },
          data: w.map((d) => d.total_cash_dividend),
          markLine: {
            silent: true,
            symbol: 'none',
            lineStyle: { type: 'dashed', color: p.cost, width: 1.5 },
            label: { formatter: '买入成本 ' + money(totalCost), color: p.muted, position: 'insideEndTop', fontSize: 11 },
            data: [{ yAxis: totalCost }],
          },
          markPoint: markPointAt(ctx.paybackIndex.without, w, p.without, p),
        },
        {
          name: '再投入 累计分红',
          type: 'line',
          smooth: 0.25,
          showSymbol: labels.length <= 2,
          symbolSize: 8,
          lineStyle: { width: 2.5 },
          areaStyle: { color: p.areaWith },
          emphasis: { focus: 'series' },
          data: r.map((d) => d.total_cash_dividend),
          markPoint: markPointAt(ctx.paybackIndex.with, r, p.with, p),
        },
      ],
      tooltip: {
        ...base(p).tooltip,
        valueFormatter: money,
      },
    };
  }

  function yearlyOption(ctx, p) {
    const w = ctx.result.without_reinvest.yearly_data;
    const r = ctx.result.with_reinvest.yearly_data;
    return {
      ...base(p),
      xAxis: { ...base(p).xAxis, boundaryGap: true, data: ctx.years },
      yAxis: { ...base(p).yAxis, axisLabel: { ...base(p).yAxis.axisLabel, formatter: (v) => '¥' + compact(v) } },
      series: [
        { name: '不再投入 当年分红', type: 'bar', barMaxWidth: 18, itemStyle: { borderRadius: [4, 4, 0, 0] }, emphasis: { focus: 'series' }, data: w.map((d) => d.yearly_cash_dividend) },
        { name: '再投入 当年分红', type: 'bar', barMaxWidth: 18, itemStyle: { borderRadius: [4, 4, 0, 0] }, emphasis: { focus: 'series' }, data: r.map((d) => d.yearly_cash_dividend) },
      ],
      tooltip: { ...base(p).tooltip, valueFormatter: money },
    };
  }

  function sharesOption(ctx, p) {
    const w = ctx.result.without_reinvest.yearly_data;
    const r = ctx.result.with_reinvest.yearly_data;
    return {
      ...base(p),
      xAxis: { ...base(p).xAxis, boundaryGap: false, data: ctx.years },
      yAxis: { ...base(p).yAxis, axisLabel: { ...base(p).yAxis.axisLabel, formatter: compact } },
      series: [
        { name: '不再投入 持股', type: 'line', step: 'end', showSymbol: true, symbolSize: 6, lineStyle: { width: 2.5 }, data: w.map((d) => d.shares_after) },
        { name: '再投入 持股', type: 'line', step: 'end', showSymbol: true, symbolSize: 6, lineStyle: { width: 2.5 }, data: r.map((d) => d.shares_after) },
      ],
      tooltip: { ...base(p).tooltip, valueFormatter: (v) => Number(v || 0).toLocaleString('zh-CN') + ' 股' },
    };
  }

  const BUILDERS = { cumulative: cumulativeOption, yearly: yearlyOption, shares: sharesOption };

  function create(el) {
    const chart = echarts.init(el, null, { renderer: 'canvas' });
    const ro = new ResizeObserver(() => chart.resize());
    ro.observe(el);
    return {
      // 供调用方判断缓存的实例是否还绑定在当前 DOM 上；
      // 结果区被 Vue 卸载重建后，旧实例会指向已脱离文档的 canvas。
      dom: el,
      render(mode, ctx, isDark) {
        const p = isDark ? PALETTE.dark : PALETTE.light;
        chart.setOption(BUILDERS[mode](ctx, p), true);
      },
      resize() { chart.resize(); },
      dispose() { ro.disconnect(); chart.dispose(); },
    };
  }

  return { create };
})(window.echarts);
