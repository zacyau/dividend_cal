/* 分红回本年限计算器 —— 页面逻辑（Vue 3，无构建） */
(function () {
  const { createApp, ref, computed, watch, onMounted, onBeforeUnmount, nextTick } = Vue;

  const fmtInt = (v) => Number(v || 0).toLocaleString('zh-CN', { maximumFractionDigits: 0 });
  const money = (v) => '¥' + Number(v || 0).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  createApp({
    delimiters: ['[[', ']]'],
    setup() {
      // ---------- 主题 ----------
      const isDark = ref(document.documentElement.getAttribute('data-theme') === 'dark');
      const toggleTheme = () => {
        isDark.value = !isDark.value;
        document.documentElement.setAttribute('data-theme', isDark.value ? 'dark' : 'light');
        try { localStorage.setItem('dividend-theme', isDark.value ? 'dark' : 'light'); } catch (e) {}
      };

      // ---------- 状态 ----------
      const searchKeyword = ref('');
      const searchResults = ref([]);
      const selectedStock = ref(null);
      const dropdownOpen = ref(false);
      const searching = ref(false);
      const activeIndex = ref(-1);
      const buyYear = ref('');
      const buyPrice = ref('');
      const buyShares = ref('1000');
      const presets = [100, 1000, 10000];
      const loading = ref(false);
      const error = ref('');
      const result = ref(null);
      const chartMode = ref('cumulative');
      const tableTab = ref('without');
      const health = ref({ status: 'unknown' });
      const toast = ref('');
      const cfg = window.__APP_CONFIG__ || { currentYear: new Date().getFullYear(), minBuyYear: 1990 };
      const yearOptions = Array.from({ length: cfg.currentYear - cfg.minBuyYear + 1 }, (_, i) => cfg.minBuyYear + i).reverse();

      const comboboxRef = ref(null);
      const stockInputRef = ref(null);
      const contentRef = ref(null);
      const chartEl = ref(null);

      // ---------- 搜索 ----------
      let searchTimer = null;
      let searchController = null;

      async function runSearch() {
        const kw = searchKeyword.value.trim();
        if (!kw) { searchResults.value = []; return; }
        if (searchController) searchController.abort();
        searchController = new AbortController();
        searching.value = true;
        try {
          const res = await fetch('/api/search_stock?keyword=' + encodeURIComponent(kw), { signal: searchController.signal });
          const data = await res.json();
          searchResults.value = data.success && Array.isArray(data.data) ? data.data : [];
        } catch (e) {
          if (e.name !== 'AbortError') searchResults.value = [];
        } finally {
          searching.value = false;
          activeIndex.value = searchResults.value.length ? 0 : -1;
        }
      }
      const onSearchInput = () => {
        dropdownOpen.value = true;
        clearTimeout(searchTimer);
        searchTimer = setTimeout(runSearch, 300);
      };
      const onSearchKeydown = (e) => {
        if (!dropdownOpen.value) { dropdownOpen.value = true; return; }
        if (e.key === 'ArrowDown') { e.preventDefault(); activeIndex.value = Math.min(activeIndex.value + 1, searchResults.value.length - 1); }
        else if (e.key === 'ArrowUp') { e.preventDefault(); activeIndex.value = Math.max(activeIndex.value - 1, 0); }
        else if (e.key === 'Enter') { e.preventDefault(); const s = searchResults.value[activeIndex.value]; if (s) selectStock(s); }
        else if (e.key === 'Escape') { dropdownOpen.value = false; }
      };
      const onSearchFocus = () => {
        dropdownOpen.value = true;
        if (searchKeyword.value.trim() && !searchResults.value.length) runSearch();
      };
      const selectStock = (s) => {
        selectedStock.value = s;
        searchResults.value = [];
        dropdownOpen.value = false;
      };
      const clearSelection = () => {
        selectedStock.value = null;
        searchKeyword.value = '';
        searchResults.value = [];
        nextTick(() => stockInputRef.value && stockInputRef.value.focus());
      };
      const onDocMouseDown = (e) => {
        if (comboboxRef.value && !comboboxRef.value.contains(e.target)) dropdownOpen.value = false;
      };
      const highlight = (text) => {
        const s = String(text);
        const kw = searchKeyword.value.trim();
        if (!kw) return esc(s);
        const i = s.toLowerCase().indexOf(kw.toLowerCase());
        if (i < 0) return esc(s);
        return esc(s.slice(0, i)) + '<mark>' + esc(s.slice(i, i + kw.length)) + '</mark>' + esc(s.slice(i + kw.length));
      };

      // ---------- 计算 ----------
      const canCalculate = computed(() =>
        !!selectedStock.value && !!buyYear.value && Number(buyShares.value) > 0 &&
        (buyPrice.value === '' || Number(buyPrice.value) > 0) && !loading.value
      );

      async function calculate() {
        if (!canCalculate.value) return;
        loading.value = true;
        error.value = '';
        try {
          const res = await fetch('/api/calculate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              stock_code: selectedStock.value.代码,
              buy_year: Number(buyYear.value),
              buy_price: buyPrice.value === '' ? null : Number(buyPrice.value),
              buy_shares: Number(buyShares.value),
            }),
          });
          const data = await res.json();
          if (data.success) {
            result.value = data.data;
            error.value = '';
          } else {
            result.value = null;
            error.value = data.error || '计算失败，请稍后重试';
          }
        } catch (e) {
          result.value = null;
          error.value = '网络异常或服务暂不可用，请稍后重试';
        } finally {
          loading.value = false;
          // 等骨架屏换成结果区、图表容器真正挂载后再渲染
          await nextTick();
          renderChart();
          if (result.value && window.innerWidth < 1024 && contentRef.value) {
            contentRef.value.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'start' });
          }
        }
      }

      // ---------- 结果派生 ----------
      const without = computed(() => (result.value ? result.value.without_reinvest : null));
      const withR = computed(() => (result.value ? result.value.with_reinvest : null));
      const years = computed(() => (without.value ? without.value.yearly_data.map((d) => String(d.year)) : []));

      const paybackIndex = computed(() => {
        const find = (arr, y) => (y === null || y === undefined ? null : arr.findIndex((d) => d.year === result.value.buy_year + y));
        return { without: without.value ? find(without.value.yearly_data, without.value.years_to_payback) : null,
                 with: withR.value ? find(withR.value.yearly_data, withR.value.years_to_payback) : null };
      });

      const chartCtx = computed(() => ({
        years: years.value,
        result: result.value,
        paybackIndex: paybackIndex.value,
      }));

      const verdict = computed(() => {
        if (!without.value) return '';
        const a = without.value.years_to_payback, b = withR.value.years_to_payback;
        if (a === null && b === null) return '两种模式均尚未回本';
        if (a === null) return '红利再投入模式下 ' + b + ' 年回本，不再投入尚未回本';
        if (b === null) return '不再投入模式下 ' + a + ' 年回本，再投入尚未回本';
        if (a === b) return '两种模式均在 ' + a + ' 年回本';
        return a < b ? '不再投入比再投入提前 ' + (b - a) + ' 年回本' : '再投入比不再投入提前 ' + (a - b) + ' 年回本';
      });
      const dividendDiff = computed(() => (without.value && withR.value ? withR.value.total_dividend - without.value.total_dividend : 0));

      function ringStyle(pct) {
        const r = 34, c = 2 * Math.PI * r;
        return { strokeDasharray: c.toFixed(2), strokeDashoffset: (c * (1 - Math.min(100, pct) / 100)).toFixed(2) };
      }
      const kpiCards = computed(() => {
        if (!without.value) return [];
        const w = without.value, r = withR.value;
        const a = w.years_to_payback, b = r.years_to_payback;
        return [
          {
            key: 'without', title: '红利不再投入', ratio: w.payback_ratio, years: a, ringStyle: ringStyle(w.payback_ratio),
            total: w.total_dividend, displayTotal: w.total_dividend, finalShares: w.final_shares,
            badge: a !== null && (b === null || a < b) ? '回本更快' : '',
            sub: a !== null ? (result.value.buy_year + a) + ' 年累计分红覆盖成本' : '截至 ' + years.value[years.value.length - 1] + ' 年仍未覆盖成本',
          },
          {
            key: 'with', title: '红利再投入', ratio: r.payback_ratio, years: b, ringStyle: ringStyle(r.payback_ratio),
            total: r.total_dividend, displayTotal: r.total_dividend, finalShares: r.final_shares,
            reinvested: r.total_reinvested, remaining: r.remaining_cash,
            badge: b !== null && (a === null || b < a) ? '回本更快' : '',
            sub: b !== null ? (result.value.buy_year + b) + ' 年累计分红覆盖成本' : '截至 ' + years.value[years.value.length - 1] + ' 年仍未覆盖成本',
          },
        ];
      });

      const chartModes = [
        { id: 'cumulative', label: '累计分红' },
        { id: 'yearly', label: '年度分红' },
        { id: 'shares', label: '持股变化' },
      ];

      // ---------- 明细表 ----------
      const moneyFmt = (v) => (v === undefined || v === null ? '—' : money(v));
      const perShareFmt = (v) => (v === undefined || v === null ? '—' : Number(v).toFixed(2));
      const sharesFmt = (v) => (v === undefined || v === null ? '—' : fmtInt(v) + ' 股');
      const pctFmt = (v) => (v === undefined || v === null ? '—' : Number(v).toFixed(2) + '%');
      const COLUMNS = {
        without: [
          { key: 'cash_per_share', label: '每股现金', format: (v) => '¥' + perShareFmt(v) },
          { key: 'stock_bonus_per_share', label: '每股送股', format: perShareFmt },
          { key: 'stock_transfer_per_share', label: '每股转增', format: perShareFmt },
          { key: 'yearly_cash_dividend', label: '当年分红', align: 'align-right', format: moneyFmt },
          { key: 'total_cash_dividend', label: '累计分红', align: 'align-right', format: moneyFmt },
          { key: 'new_shares_from_bonus', label: '送股', format: sharesFmt },
          { key: 'new_shares_from_transfer', label: '转增', format: sharesFmt },
          { key: 'shares_after', label: '期末持股', align: 'align-right', format: sharesFmt },
          { key: 'payback_ratio', label: '回本比例', align: 'align-right', format: pctFmt },
        ],
        with: [
          { key: 'cash_per_share', label: '每股现金', format: (v) => '¥' + perShareFmt(v) },
          { key: 'stock_bonus_per_share', label: '每股送股', format: perShareFmt },
          { key: 'stock_transfer_per_share', label: '每股转增', format: perShareFmt },
          { key: 'yearly_cash_dividend', label: '当年分红', align: 'align-right', format: moneyFmt },
          { key: 'total_cash_dividend', label: '累计分红', align: 'align-right', format: moneyFmt },
          { key: 'new_shares_from_reinvest', label: '再投入买入', format: sharesFmt },
          { key: 'cash_used_for_reinvest', label: '再投入金额', align: 'align-right', format: moneyFmt },
          { key: 'cash_balance', label: '剩余现金', align: 'align-right', format: moneyFmt },
          { key: 'shares_after', label: '期末持股', align: 'align-right', format: sharesFmt },
          { key: 'payback_ratio', label: '回本比例', align: 'align-right', format: pctFmt },
        ],
      };
      const tableColumns = computed(() => COLUMNS[tableTab.value]);
      const tableRows = computed(() => (tableTab.value === 'without' ? (without.value ? without.value.yearly_data : []) : (withR.value ? withR.value.yearly_data : [])));
      const paybackRowIndex = computed(() => (tableTab.value === 'without' ? paybackIndex.value.without : paybackIndex.value.with));

      function exportCsv() {
        const cols = tableColumns.value;
        const head = ['年份'].concat(cols.map((c) => c.label));
        const lines = [head].concat(tableRows.value.map((row) => [row.year].concat(cols.map((c) => row[c.key] !== undefined ? row[c.key] : ''))));
        const csv = lines.map((l) => l.map((v) => '"' + String(v).replace(/"/g, '""') + '"').join(',')).join('\r\n');
        const blob = new Blob(['\ufeff' + csv], { type: 'text/csv;charset=utf-8;' });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = result.value.stock_code + '_' + result.value.buy_year + '_' + (tableTab.value === 'without' ? '不再投入' : '再投入') + '.csv';
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(a.href);
        showToast('已导出 CSV');
      }
      let toastTimer = null;
      function showToast(msg) {
        toast.value = msg;
        clearTimeout(toastTimer);
        toastTimer = setTimeout(() => { toast.value = ''; }, 2200);
      }

      // ---------- 图表 ----------
      let chart = null;
      function renderChart() {
        // loading / 错误态会卸载结果区，旧图表实例指向已脱离文档的 canvas。
        // 此时必须销毁旧实例，等新的图表容器挂载后重新创建。
        if (!chartEl.value || !result.value) {
          if (chart) {
            chart.dispose();
            chart = null;
          }
          return;
        }
        if (!chart || chart.dom !== chartEl.value) {
          if (chart) chart.dispose();
          chart = DividendCharts.create(chartEl.value);
        }
        chart.render(chartMode.value, chartCtx.value, isDark.value);
      }
      watch([chartMode, isDark], renderChart);
      onBeforeUnmount(() => { if (chart) { chart.dispose(); chart = null; } });

      // ---------- 数据源状态 ----------
      async function pollHealth() {
        try {
          const res = await fetch('/api/health', { cache: 'no-store' });
          const data = await res.json();
          if (data.success) health.value = data.data;
        } catch (e) { health.value = { status: 'unknown' }; }
      }
      const healthLabel = computed(() => ({ ok: '数据源正常', connecting: '连接中…', degraded: '数据源异常' }[health.value.status] || '状态未知'));
      const healthTitle = computed(() => {
        const h = health.value;
        const ago = h.last_success_seconds_ago === null || h.last_success_seconds_ago === undefined ? '尚未成功连接' : '最近成功 ' + Math.round(h.last_success_seconds_ago) + ' 秒前';
        return ago + (h.recoveries ? ' · 自动恢复 ' + h.recoveries + ' 次' : '') + (h.last_error ? ' · ' + h.last_error : '');
      });

      onMounted(() => {
        document.addEventListener('mousedown', onDocMouseDown);
        pollHealth();
        const timer = setInterval(pollHealth, 60000);
        onBeforeUnmount(() => { clearInterval(timer); document.removeEventListener('mousedown', onDocMouseDown); });
      });

      return {
        isDark, toggleTheme,
        searchKeyword, searchResults, selectedStock, dropdownOpen, searching, activeIndex,
        buyYear, buyPrice, buyShares, presets, loading, error, result, chartMode, tableTab,
        health, healthLabel, healthTitle, toast,
        yearOptions, comboboxRef, stockInputRef, contentRef, chartEl,
        onSearchInput, onSearchKeydown, onSearchFocus, selectStock, clearSelection, highlight,
        canCalculate, calculate, fmtInt, money,
        verdict, dividendDiff, kpiCards, chartModes, tableColumns, tableRows, paybackRowIndex, exportCsv,
      };
    },
  }).mount('#app');
})();
