// Mirror the hourly timing and freshness checks in Engine.decide for display only.
export function entrySummary(
  state,
  now = state.server_time ?? state.heartbeat,
) {
  const hour = Math.floor(now / 3600) * 3600;
  const start = hour + (now > hour + 900 ? 3600 : 0) + 300;
  const utc = (t) => new Date(t * 1000).toISOString().slice(11, 16);
  if (state.auto_5m) {
    const bar = Math.floor(now / 300) * 300;
    const fresh = state.scanner.filter(
      (item) => item.bar === bar && item.version === state.version,
    );
    return {
      fresh,
      count: fresh.length,
      buys: fresh.filter((x) => x.action === "BUY").length,
      sells: fresh.filter((x) => x.action === "SELL").length,
      seconds: Math.ceil(bar + 300 - now),
      window: utc(bar + 300) + " UTC",
      inWindow: now - bar <= (state.auto_max_age ?? 75),
    };
  }
  const recent = state.scanner.filter(
    (item) =>
      item.bar === hour &&
      now - item.at <= 45 &&
      item.version === state.version,
  );
  return {
    count: recent.length,
    buys: recent.filter((item) => item.action === "BUY").length,
    fresh: recent,
    seconds: Math.ceil((now >= start ? start + 600 : start) - now),
    inWindow: now >= start && now <= start + 600,
    window: utc(start) + "–" + utc(start + 600) + " UTC",
  };
}

// Match only explicit fill records. A logged BUY intent precedes the broker call.
export function eventKind(message) {
  if (/^(BUY|SELL) .*?\bfilled \S+ .*?@ \S+/.test(message))
    return message.startsWith("BUY") ? "bought" : "sold";
  if (/^CRITICAL |^Emergency stop/.test(message)) return "alert";
  if (/^BUY /.test(message)) return "attempt";
  if (/ no fill$/.test(message)) return "unfilled";
  if (/OCO|^Reconciled /.test(message)) return "order";
  return "system";
}

// Reconstruct only the visible Channel checks from the scanner's own venue.
// Require the exact closed hour and a contiguous week, excluding the open bar.
export function channelLevels(rows, bar, price) {
  const past = rows.filter((row) => row.time < bar).slice(-170);
  if (
    past.length !== 170 ||
    past.some((row, i) => row.time !== bar - (170 - i) * 3600)
  )
    return null;
  const candle = past.at(-1);
  if (candle.close !== price) return null;
  const highest = (list) => Math.max(...list.map((x) => x.high));
  const high = highest(past.slice(1, -1));
  const previousHigh = highest(past.slice(0, -2));
  return {
    high,
    breakout: price > high && past.at(-2).close <= previousHigh,
    strength:
      candle.high > candle.low
        ? (price - candle.low) / (candle.high - candle.low)
        : null,
  };
}
