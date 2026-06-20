"""Aggregate stored quote snapshots and evaluate enabled watchlist monitors."""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime
from typing import Dict, Iterable, List, Optional

from app.core.database import get_mongo_db
from app.models.intraday_monitor import IntradayBar, IntradayInterval, WatchlistMonitorConfig
from app.services.intraday_bar_repository import get_intraday_bar_repository
from app.services.watchlist_monitor_config_repository import get_watchlist_monitor_config_repository
from app.services.watchlist_monitor_service import get_watchlist_monitor_service
from app.utils.timezone import ensure_timezone, now_tz
from app.utils.trading_time import is_strict_trading_time

logger = logging.getLogger("webapi.watchlist_monitor")

_PERIODS = {
    IntradayInterval.ONE_MINUTE: 1,
    IntradayInterval.FIVE_MINUTES: 5,
    IntradayInterval.FIFTEEN_MINUTES: 15,
}


class WatchlistMonitorJob:
    def __init__(self, *, config_repository=None, bar_repository=None, monitor_service=None, db=None):
        self.config_repository = config_repository or get_watchlist_monitor_config_repository()
        self.bar_repository = bar_repository or get_intraday_bar_repository()
        self.monitor_service = monitor_service or get_watchlist_monitor_service()
        self.db = db
        self._states: Dict[str, IntradayBar] = {}
        self._last_cumulative: Dict[str, tuple[float, float]] = {}

    def get_db(self):
        return self.db or get_mongo_db()

    async def run_once(self, *, current_time: Optional[datetime] = None, force: bool = False) -> dict:
        now = current_time or now_tz()
        strict_session = is_strict_trading_time(now)
        configs = [
            WatchlistMonitorConfig.model_validate(item)
            for item in await self.config_repository.list_enabled_configs(limit=1000)
        ]
        symbols = sorted({item.symbol for item in configs})
        if not symbols:
            return {"status": "completed", "symbols": 0, "completed_bars": 0}

        completed: Dict[str, IntradayBar] = {}
        if strict_session or force:
            quotes = await self.get_db()["market_quotes"].find(
                {"code": {"$in": symbols}},
                {
                    "_id": 0,
                    "code": 1,
                    "close": 1,
                    "vol": 1,
                    "volume": 1,
                    "amount": 1,
                    "updated_at": 1,
                    "source": 1,
                },
            ).to_list(length=len(symbols))
            quote_map = {str(item.get("code")): item for item in quotes}
            for symbol in symbols:
                quote = quote_map.get(symbol)
                if quote and quote.get("close") is not None and not self._is_stale(quote, now):
                    bar = self._consume_quote(symbol, quote, now)
                    if bar:
                        completed[symbol] = bar
        for symbol, bar in self._flush_incomplete_states(
            symbols,
            current_time=now,
            force=force,
        ).items():
            completed.setdefault(symbol, bar)
        if not strict_session and not force and not completed:
            return {"status": "skipped", "reason": "outside_trading_hours"}

        by_symbol: Dict[str, List[WatchlistMonitorConfig]] = defaultdict(list)
        for config in configs:
            by_symbol[config.symbol].append(config)
        evaluated = 0
        for symbol, completed_bar in completed.items():
            await self.bar_repository.upsert_bars([completed_bar])
            rows = await self.bar_repository.list_bars(
                symbol=symbol, market="CN", interval=IntradayInterval.ONE_MINUTE, limit=500
            )
            minute_bars = [IntradayBar.model_validate(item) for item in rows]
            for config in by_symbol[symbol]:
                for interval in config.intervals:
                    period = _PERIODS[interval]
                    if period > 1 and completed_bar.bar_time.minute % period != period - 1:
                        continue
                    bars = minute_bars if period == 1 else self.aggregate(minute_bars, interval)
                    if bars:
                        await self.monitor_service.evaluate_and_persist(
                            config, bars[-200:], detected_at=now
                        )
                        evaluated += 1
        logger.info(
            "Watchlist monitor polling cycle completed",
            extra={
                "feature": "watchlist_monitor",
                "operation": "poll_watchlist_quotes",
                "result_count": evaluated,
                "symbol_count": len(symbols),
                "completed_bar_count": len(completed),
            },
        )
        return {
            "status": "completed",
            "symbols": len(symbols),
            "completed_bars": len(completed),
            "evaluated": evaluated,
        }

    def _flush_incomplete_states(
        self,
        symbols: Iterable[str],
        *,
        current_time: datetime,
        maximum_idle_seconds: int = 120,
        force: bool = False,
    ) -> Dict[str, IntradayBar]:
        completed: Dict[str, IntradayBar] = {}
        for symbol in symbols:
            current = self._states.get(symbol)
            if current is None or current.is_complete:
                continue
            if self._should_flush_state(
                current,
                current_time=current_time,
                maximum_idle_seconds=maximum_idle_seconds,
                force=force,
            ):
                current.is_complete = True
                completed[symbol] = current
                self._states.pop(symbol, None)
        return completed

    @staticmethod
    def _should_flush_state(
        current: IntradayBar,
        *,
        current_time: datetime,
        maximum_idle_seconds: int = 120,
        force: bool = False,
    ) -> bool:
        normalized_current = ensure_timezone(current_time)
        current_bar_time = ensure_timezone(current.bar_time)
        if normalized_current is None or current_bar_time is None:
            return force
        if force:
            return True
        if not is_strict_trading_time(normalized_current):
            return True
        idle_reference = (
            ensure_timezone(current.source_timestamp)
            or ensure_timezone(current.received_at)
            or current_bar_time
        )
        return (
            normalized_current > current_bar_time
            and (normalized_current - idle_reference).total_seconds() > maximum_idle_seconds
        )

    @staticmethod
    def _is_stale(quote: dict, current_time: datetime, maximum_delay_seconds: int = 120) -> bool:
        source_time = quote.get("updated_at")
        if not isinstance(source_time, datetime):
            return False
        normalized_source = ensure_timezone(source_time)
        normalized_current = ensure_timezone(current_time)
        if not normalized_source or not normalized_current:
            return False
        return (normalized_current - normalized_source).total_seconds() > maximum_delay_seconds

    def _consume_quote(self, symbol: str, quote: dict, received_at: datetime) -> Optional[IntradayBar]:
        source_time = quote.get("updated_at")
        if not isinstance(source_time, datetime):
            source_time = received_at
        minute = source_time.replace(second=0, microsecond=0)
        price = float(quote["close"])
        volume = float(quote.get("vol") or quote.get("volume") or 0)
        amount = float(quote.get("amount") or 0)
        previous_volume, previous_amount = self._last_cumulative.get(
            symbol, (volume, amount)
        )
        volume_delta = max(0.0, volume - previous_volume)
        amount_delta = max(0.0, amount - previous_amount)
        self._last_cumulative[symbol] = (volume, amount)
        current = self._states.get(symbol)
        if current is None:
            self._states[symbol] = self._new_bar(
                symbol, quote, minute, price, volume_delta, amount_delta, received_at
            )
            return None
        if current.bar_time == minute:
            current.high = max(current.high, price)
            current.low = min(current.low, price)
            current.close = price
            current.volume += volume_delta
            current.amount += amount_delta
            current.source_timestamp = source_time
            current.received_at = received_at
            return None
        if minute < current.bar_time:
            return None
        current.is_complete = True
        self._states[symbol] = self._new_bar(
            symbol, quote, minute, price, volume_delta, amount_delta, received_at
        )
        return current

    @staticmethod
    def _new_bar(symbol, quote, minute, price, volume, amount, received_at):
        source_time = quote.get("updated_at")
        if not isinstance(source_time, datetime):
            source_time = minute
        return IntradayBar(
            symbol=symbol, bar_time=minute, open=price, high=price, low=price, close=price,
            volume=volume, amount=amount, source=quote.get("source") or "market_quotes",
            source_timestamp=source_time, received_at=received_at, is_complete=False,
        )

    @staticmethod
    def aggregate(bars: Iterable[IntradayBar], interval: IntradayInterval) -> List[IntradayBar]:
        period = _PERIODS[interval]
        groups: Dict[datetime, List[IntradayBar]] = defaultdict(list)
        for bar in sorted(bars, key=lambda item: item.bar_time):
            bucket = bar.bar_time.replace(
                minute=bar.bar_time.minute - bar.bar_time.minute % period,
                second=0,
                microsecond=0,
            )
            groups[bucket].append(bar)
        output = []
        for bucket, members in sorted(groups.items()):
            if len(members) < period:
                continue
            output.append(IntradayBar(
                market=members[0].market, symbol=members[0].symbol, interval=interval,
                bar_time=bucket, open=members[0].open, high=max(item.high for item in members),
                low=min(item.low for item in members), close=members[-1].close,
                volume=sum(item.volume for item in members), amount=sum(item.amount for item in members),
                source=members[-1].source, source_timestamp=members[-1].source_timestamp,
                received_at=members[-1].received_at, is_complete=True,
            ))
        return output


_job: Optional[WatchlistMonitorJob] = None


async def run_watchlist_monitor_job() -> dict:
    global _job
    if _job is None:
        _job = WatchlistMonitorJob()
    return await _job.run_once()
