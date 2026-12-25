export const intervals = [
  "1s",
  "1m",
  "3m",
  "5m",
  "15m",
  "30m",
  "1h",
  "2h",
  "4h",
  "6h",
  "8h",
  "12h",
  "1d",
  "3d",
  "1w",
  "1M",
];
export const quickIntervals = ["1m", "5m", "15m", "1h", "4h", "1d"];
export const intervalKey = "meridian.chart.interval";

// Choose a time window, never change the OHLC values or clip visible wicks.
export function recentRange(bars, width) {
  const end = bars.length - 1;
  const count = Math.max(30, Math.min(90, Math.floor(width / 10)));
  let from = end;
  let { high, low, close } = bars[end];
  while (from > 0 && bars.length - from < count) {
    const older = bars[from - 1];
    const nextHigh = Math.max(high, older.high);
    const nextLow = Math.min(low, older.low);
    // A single older Testnet candle can dwarf the entire recent price range.
    // Keep at least eight bars, and don't zoom in on tiny moves in a quiet pair.
    if (
      bars.length - from >= 8 &&
      nextHigh - nextLow > Math.max(3 * (high - low), close * 0.08)
    )
      break;
    high = nextHigh;
    low = nextLow;
    from--;
  }
  return { from, to: end + 3 };
}

// Locate by actual candle starts. Binance weeks start on Monday and months vary in length.
export function alignMarkers(markers, bars) {
  return markers
    .filter((m) => m.time >= bars[0]?.time)
    .map((m) => {
      const i = bars.findLastIndex((bar) => bar.time <= m.time);
      return { ...m, time: bars[i].time };
    })
    .sort((a, b) => a.time - b.time);
}

// The SSE endpoint forwards Binance klines. REST is a degraded mode during reconnects.
export function subscribe(
  symbol,
  interval,
  onHistory,
  onBar,
  status,
  venue = "spot",
) {
  const query = new URLSearchParams({ symbol, interval, source: venue });
  let source,
    retry,
    watchdog,
    poll,
    request,
    closed = false,
    delay = 2000;
  const stopPolling = () => {
    clearTimeout(poll);
    poll = null;
    request?.abort();
    request = null;
  };
  async function refresh() {
    const controller = new AbortController();
    request = controller;
    try {
      const response = await fetch("/api/chart?" + query, {
        signal: controller.signal,
      });
      if (!response.ok) throw Error(response.status);
      const bars = await response.json();
      if (!bars.length) throw Error("empty");
      if (!closed && !controller.signal.aborted) {
        onHistory(bars);
        status("polling", Date.now());
      }
    } catch {
      if (!closed && !controller.signal.aborted) status("delayed");
    } finally {
      if (!closed && !controller.signal.aborted) {
        request = null;
        poll = setTimeout(refresh, 4000);
      }
    }
  }
  function connect() {
    if (closed) return;
    const stream = new EventSource("/api/chart/stream?" + query);
    source = stream;
    const current = () => !closed && source === stream;
    function failed() {
      if (!current()) return;
      stream.close();
      source = null;
      clearTimeout(watchdog);
      if (!poll && !request) {
        status("delayed");
        refresh();
      }
      retry = setTimeout(connect, delay);
      delay = Math.min(30000, delay * 2);
    }
    function arm() {
      clearTimeout(watchdog);
      watchdog = setTimeout(failed, 15000);
    }
    arm();
    stream.onerror = failed;
    stream.addEventListener("snapshot", (event) => {
      if (!current()) return;
      stopPolling();
      onHistory(JSON.parse(event.data));
      status("syncing", Date.now());
      arm();
    });
    stream.addEventListener("candle", (event) => {
      if (!current()) return;
      const { bar, at } = JSON.parse(event.data);
      onBar(bar);
      status("streaming", at);
      delay = 2000;
      arm();
    });
  }
  connect();
  return () => {
    closed = true;
    source?.close();
    clearTimeout(retry);
    clearTimeout(watchdog);
    stopPolling();
  };
}
