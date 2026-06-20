import { ApiClient } from './request'

export type SignalDirection = 'bullish' | 'bearish' | 'neutral'
export type MonitorInterval = '1m' | '5m' | '15m'

export interface MonitorSignal {
  id: string
  symbol: string
  rule_code: string
  direction: SignalDirection
  strength: 'weak' | 'medium' | 'strong'
  current_price: number
  reason: string
  bar_time: string
  detected_at: string
  indicator_values: Record<string, number>
}

export interface DashboardItem {
  symbol: string
  stock_name: string
  market: string
  monitor_enabled: boolean
  intervals: MonitorInterval[]
  current_price: number | null
  change_percent: number | null
  amount: number | null
  quote_updated_at: string | null
  latest_signal: MonitorSignal | null
}

export interface IntradayBar {
  bar_time: string
  open: number
  high: number
  low: number
  close: number
  volume: number
  amount: number
}

export interface IndicatorPoint {
  bar_time: string
  macd_dif: number
  macd_dea: number
  macd_hist: number
  rsi: number
  [key: string]: string | number | null
}

export interface SymbolSnapshot {
  config: Record<string, any>
  bars: IntradayBar[]
  indicators: IndicatorPoint[]
  signals: MonitorSignal[]
}

export const watchlistMonitorApi = {
  dashboard: async () => {
    const response = await ApiClient.get<{ items: DashboardItem[]; total: number }>('/api/watchlist-monitor/dashboard')
    return response.data
  },

  snapshot: async (symbol: string, interval: MonitorInterval = '1m', market = 'CN') => {
    const response = await ApiClient.get<SymbolSnapshot>(`/api/watchlist-monitor/dashboard/${symbol}`, {
      params: { interval, market, limit: 500 }
    })
    return response.data
  }
}
