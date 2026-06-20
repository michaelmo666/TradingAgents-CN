<template>
  <div class="monitor-dashboard">
    <div class="page-header">
      <div>
        <h1 class="page-title"><el-icon><DataAnalysis /></el-icon> 日内监控</h1>
        <p class="page-description">自选股分钟行情、技术指标与信号监控</p>
      </div>
      <div class="header-actions">
        <el-select v-model="interval" style="width: 100px" @change="loadSnapshot">
          <el-option label="1分钟" value="1m" />
          <el-option label="5分钟" value="5m" />
          <el-option label="15分钟" value="15m" />
        </el-select>
        <el-button :loading="loading" @click="refreshAll">
          <el-icon><Refresh /></el-icon> 刷新
        </el-button>
      </div>
    </div>

    <el-alert
      title="技术指标信号仅供研究参考，不构成投资建议"
      type="warning"
      :closable="false"
      show-icon
      class="risk-alert"
    />

    <el-row :gutter="16" class="summary-row">
      <el-col :xs="12" :sm="6"><el-card shadow="never"><el-statistic title="监控股票" :value="overview.length" /></el-card></el-col>
      <el-col :xs="12" :sm="6"><el-card shadow="never"><el-statistic title="偏多信号" :value="bullishCount" /></el-card></el-col>
      <el-col :xs="12" :sm="6"><el-card shadow="never"><el-statistic title="偏空信号" :value="bearishCount" /></el-card></el-col>
      <el-col :xs="12" :sm="6"><el-card shadow="never"><el-statistic title="行情缺失" :value="missingQuoteCount" /></el-card></el-col>
    </el-row>

    <el-card shadow="never" class="overview-card">
      <template #header><span class="card-title">监控总览</span></template>
      <el-table :data="overview" v-loading="loading" highlight-current-row @current-change="selectStock">
        <el-table-column prop="symbol" label="代码" width="100" />
        <el-table-column prop="stock_name" label="名称" min-width="120" />
        <el-table-column label="最新价" width="100">
          <template #default="{ row }">{{ formatPrice(row.current_price) }}</template>
        </el-table-column>
        <el-table-column label="涨跌幅" width="100">
          <template #default="{ row }">
            <span :class="changeClass(row.change_percent)">{{ formatPercent(row.change_percent) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="最新信号" min-width="180">
          <template #default="{ row }">
            <el-tag v-if="row.latest_signal" :type="signalTag(row.latest_signal.direction)">
              {{ signalText(row.latest_signal.direction) }} · {{ row.latest_signal.rule_code }}
            </el-tag>
            <span v-else class="muted">暂无</span>
          </template>
        </el-table-column>
        <el-table-column label="行情时间" min-width="160">
          <template #default="{ row }">{{ formatTime(row.quote_updated_at) }}</template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!loading && !overview.length" description="请先为自选股开启日内监控" />
    </el-card>

    <el-card v-if="selected" shadow="never" class="chart-card" v-loading="snapshotLoading">
      <template #header>
        <div class="chart-header">
          <span class="card-title">{{ selected.stock_name }}（{{ selected.symbol }}）</span>
          <span class="muted">{{ interval }} · {{ snapshot?.bars.length || 0 }} 根K线</span>
        </div>
      </template>
      <v-chart class="market-chart" :option="chartOption" autoresize />
    </el-card>

    <el-card v-if="selected" shadow="never" class="signal-card">
      <template #header><span class="card-title">信号记录</span></template>
      <el-table :data="snapshot?.signals || []" max-height="360">
        <el-table-column label="时间" width="170"><template #default="{ row }">{{ formatTime(row.detected_at) }}</template></el-table-column>
        <el-table-column label="方向" width="90"><template #default="{ row }"><el-tag :type="signalTag(row.direction)">{{ signalText(row.direction) }}</el-tag></template></el-table-column>
        <el-table-column prop="rule_code" label="规则" width="180" />
        <el-table-column prop="current_price" label="价格" width="100" />
        <el-table-column prop="reason" label="触发原因" min-width="280" show-overflow-tooltip />
      </el-table>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { DataAnalysis, Refresh } from '@element-plus/icons-vue'
import { use as echartsUse } from 'echarts/core'
import { BarChart, CandlestickChart, LineChart } from 'echarts/charts'
import { CanvasRenderer } from 'echarts/renderers'
import { DataZoomComponent, GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import type { EChartsOption } from 'echarts'
import VChart from 'vue-echarts'
import { watchlistMonitorApi } from '@/api/watchlistMonitor'
import type { DashboardItem, MonitorInterval, SignalDirection, SymbolSnapshot } from '@/api/watchlistMonitor'

echartsUse([BarChart, CandlestickChart, LineChart, CanvasRenderer, DataZoomComponent, GridComponent, LegendComponent, TooltipComponent])

const loading = ref(false)
const snapshotLoading = ref(false)
const overview = ref<DashboardItem[]>([])
const selected = ref<DashboardItem | null>(null)
const snapshot = ref<SymbolSnapshot | null>(null)
const interval = ref<MonitorInterval>('1m')
let socket: WebSocket | null = null
let reconnectTimer: number | null = null
let snapshotRefreshTimer: number | null = null
let reconnectAttempts = 0

const bullishCount = computed(() => overview.value.filter(item => item.latest_signal?.direction === 'bullish').length)
const bearishCount = computed(() => overview.value.filter(item => item.latest_signal?.direction === 'bearish').length)
const missingQuoteCount = computed(() => overview.value.filter(item => item.current_price == null).length)

const chartOption = computed<EChartsOption>(() => {
  const bars = snapshot.value?.bars || []
  const indicators = snapshot.value?.indicators || []
  const signals = snapshot.value?.signals || []
  const times = bars.map(item => formatTime(item.bar_time, true))
  const indicatorKeys = Object.keys(indicators[0] || {}).filter(key => key.startsWith('ma'))
  const series: any[] = [
    {
      name: 'K线',
      type: 'candlestick',
      xAxisIndex: 0,
      yAxisIndex: 0,
      data: bars.map(item => [item.open, item.close, item.low, item.high]),
      itemStyle: { color: '#ef4444', color0: '#16a34a', borderColor: '#ef4444', borderColor0: '#16a34a' },
      markPoint: {
        symbolSize: 42,
        data: signals.map(signal => ({
          name: signal.rule_code,
          coord: [formatTime(signal.bar_time, true), signal.current_price],
          value: signal.direction === 'bullish' ? '多' : signal.direction === 'bearish' ? '空' : '中',
          itemStyle: { color: signal.direction === 'bullish' ? '#ef4444' : signal.direction === 'bearish' ? '#16a34a' : '#909399' }
        }))
      }
    },
    ...indicatorKeys.map(key => ({ name: key.toUpperCase(), type: 'line', xAxisIndex: 0, yAxisIndex: 0, showSymbol: false, smooth: true, data: indicators.map(item => item[key]) })),
    { name: '成交量', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, data: bars.map(item => item.volume), itemStyle: { color: '#409eff' } },
    { name: 'DIF', type: 'line', xAxisIndex: 2, yAxisIndex: 2, showSymbol: false, data: indicators.map(item => item.macd_dif) },
    { name: 'DEA', type: 'line', xAxisIndex: 2, yAxisIndex: 2, showSymbol: false, data: indicators.map(item => item.macd_dea) },
    { name: 'MACD', type: 'bar', xAxisIndex: 2, yAxisIndex: 2, data: indicators.map(item => item.macd_hist), itemStyle: { color: (params: any) => params.value >= 0 ? '#ef4444' : '#16a34a' } },
    { name: 'RSI', type: 'line', xAxisIndex: 3, yAxisIndex: 3, showSymbol: false, data: indicators.map(item => item.rsi), lineStyle: { color: '#e6a23c' } }
  ]
  return {
    animation: false,
    legend: { top: 0 },
    tooltip: { trigger: 'axis', axisPointer: { type: 'cross' } },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    grid: [{ left: 60, right: 30, top: 45, height: '43%' }, { left: 60, right: 30, top: '52%', height: '11%' }, { left: 60, right: 30, top: '67%', height: '13%' }, { left: 60, right: 30, top: '84%', height: '11%' }],
    xAxis: [0, 1, 2, 3].map((_, index) => ({ type: 'category', gridIndex: index, data: times, boundaryGap: true, axisLabel: { show: index === 3 } })),
    yAxis: [
      { scale: true, gridIndex: 0 },
      { scale: true, gridIndex: 1, splitNumber: 2 },
      { scale: true, gridIndex: 2, splitNumber: 3 },
      { min: 0, max: 100, gridIndex: 3, splitNumber: 2 }
    ],
    dataZoom: [{ type: 'inside', xAxisIndex: [0, 1, 2, 3], start: 60, end: 100 }, { type: 'slider', xAxisIndex: [0, 1, 2, 3], bottom: 0, start: 60, end: 100 }],
    series
  }
})

async function loadOverview() {
  loading.value = true
  try {
    const result = await watchlistMonitorApi.dashboard()
    overview.value = result.items
    if (!selected.value && result.items.length) await selectStock(result.items[0])
  } catch (error) {
    ElMessage.error('加载监控总览失败')
  } finally {
    loading.value = false
  }
}

async function loadSnapshot() {
  if (!selected.value) return
  snapshotLoading.value = true
  try {
    snapshot.value = await watchlistMonitorApi.snapshot(selected.value.symbol, interval.value, selected.value.market)
  } catch (error) {
    ElMessage.error('加载日内图表失败')
  } finally {
    snapshotLoading.value = false
  }
}

async function selectStock(row: DashboardItem | undefined) {
  if (!row) return
  selected.value = row
  await loadSnapshot()
}

async function refreshAll() {
  await loadOverview()
  await loadSnapshot()
}

function websocketUrl(token: string) {
  const configured = import.meta.env.VITE_API_BASE_URL || window.location.origin
  const url = new URL(configured, window.location.origin)
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
  url.pathname = '/api/ws/notifications'
  url.search = `token=${encodeURIComponent(token)}`
  return url.toString()
}

function scheduleSnapshotRefresh() {
  if (snapshotRefreshTimer) window.clearTimeout(snapshotRefreshTimer)
  snapshotRefreshTimer = window.setTimeout(() => loadSnapshot(), 300)
}

function applyWatchlistUpdate(data: any) {
  const item = overview.value.find(row => row.symbol === data.symbol)
  if (item && data.bar) {
    item.current_price = data.bar.close
    item.quote_updated_at = data.bar.bar_time
    if (data.events?.length) item.latest_signal = data.events[data.events.length - 1]
  }
  if (selected.value?.symbol === data.symbol && interval.value === data.interval) {
    scheduleSnapshotRefresh()
  }
}

function connectWebSocket() {
  const token = localStorage.getItem('auth-token')
  if (!token || socket?.readyState === WebSocket.OPEN) return
  socket = new WebSocket(websocketUrl(token))
  socket.onopen = () => { reconnectAttempts = 0 }
  socket.onmessage = event => {
    try {
      const message = JSON.parse(event.data)
      if (message.type === 'watchlist_update') applyWatchlistUpdate(message.data)
      if (message.type === 'connected') refreshAll()
    } catch (error) {
      console.warn('无法解析日内监控 WebSocket 消息', error)
    }
  }
  socket.onclose = () => {
    socket = null
    reconnectAttempts += 1
    const delay = Math.min(30000, 1000 * 2 ** Math.min(reconnectAttempts, 5))
    reconnectTimer = window.setTimeout(connectWebSocket, delay)
  }
  socket.onerror = () => socket?.close()
}

function handleVisibilityChange() {
  if (document.visibilityState === 'visible') {
    refreshAll()
    connectWebSocket()
  }
}

const formatPrice = (value: number | null) => value == null ? '-' : value.toFixed(2)
const formatPercent = (value: number | null) => value == null ? '-' : `${value > 0 ? '+' : ''}${value.toFixed(2)}%`
const changeClass = (value: number | null) => value == null ? '' : value > 0 ? 'up' : value < 0 ? 'down' : ''
const signalTag = (direction: SignalDirection) => direction === 'bullish' ? 'danger' : direction === 'bearish' ? 'success' : 'info'
const signalText = (direction: SignalDirection) => direction === 'bullish' ? '偏多' : direction === 'bearish' ? '偏空' : '中性'
const formatTime = (value: string | null, short = false) => {
  if (!value) return '-'
  const date = new Date(value)
  return short ? date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' }) : date.toLocaleString('zh-CN', { hour12: false })
}

onMounted(() => {
  loadOverview()
  connectWebSocket()
  document.addEventListener('visibilitychange', handleVisibilityChange)
})

onBeforeUnmount(() => {
  document.removeEventListener('visibilitychange', handleVisibilityChange)
  if (reconnectTimer) window.clearTimeout(reconnectTimer)
  if (snapshotRefreshTimer) window.clearTimeout(snapshotRefreshTimer)
  if (socket) {
    socket.onclose = null
    socket.close()
  }
})
</script>

<style scoped lang="scss">
.monitor-dashboard { padding: 0; }
.page-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 16px; }
.page-title { display: flex; align-items: center; gap: 8px; margin: 0; font-size: 24px; color: var(--el-text-color-primary); }
.page-description { margin: 8px 0 0; color: var(--el-text-color-secondary); }
.header-actions { display: flex; gap: 12px; }
.risk-alert, .summary-row, .overview-card, .chart-card { margin-bottom: 16px; }
.card-title { font-weight: 600; color: var(--el-text-color-primary); }
.chart-header { display: flex; justify-content: space-between; align-items: center; }
.market-chart { height: 660px; width: 100%; }
.muted { color: var(--el-text-color-secondary); }
.up { color: #ef4444; }
.down { color: #16a34a; }
@media (max-width: 768px) {
  .page-header { flex-direction: column; gap: 12px; }
  .market-chart { height: 560px; }
}
</style>
