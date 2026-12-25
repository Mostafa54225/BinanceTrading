const DAY = 86400000;
function safeLink(value) {
  if (typeof value !== "string") return false;
  try {
    const u = new URL(value);
    return u.protocol === "https:" && !u.username && !u.password;
  } catch {
    return false;
  }
}
const present = (v) =>
  typeof v === "string" && v.trim().length > 0 && v.length < 600;
const utc = (v) =>
  typeof v === "string" &&
  /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)$/.test(v) &&
  Number.isFinite(Date.parse(v));
const dateOnly = (v) =>
  /^\d{4}-\d\d-\d\d$/.test(v) &&
  Number.isFinite(Date.parse(v)) &&
  new Date(v).toISOString().slice(0, 10) === v;

export function validItem(r) {
  if (
    !r ||
    ![r.symbol, r.company, r.exchange, r.source].every(present) ||
    !dateOnly(r.date) ||
    !safeLink(r.url)
  )
    return false;
  if (r.priceUrl && !safeLink(r.priceUrl)) return false;
  if (
    r.change != null &&
    (!Number.isFinite(r.change) ||
      !dateOnly(r.marketDate) ||
      !safeLink(r.priceUrl))
  )
    return false;
  if (r.volume != null && (!Number.isFinite(r.volume) || r.volume < 0))
    return false;
  if (r.kind === "reaction")
    return (
      utc(r.ready) &&
      r.ready.slice(0, 10) === r.date &&
      r.change > 0 &&
      Number.isFinite(r.excess) &&
      r.excess >= 1.5 &&
      r.volume >= 1.25 &&
      new URL(r.url).hostname === "www.sec.gov"
    );
  return (
    r.kind === "headline" &&
    [r.title, r.detail, r.risk].every(present) &&
    [r.arTitle, r.arDetail, r.arRisk].every((v) => v == null || present(v))
  );
}

export function parseWatch(data) {
  if (
    !utc(data?.checkedAt) ||
    !Array.isArray(data.items) ||
    !data.items.every(validItem)
  )
    throw Error("Invalid feed");
  return data;
}

export function watchRows(data, session, now, days = 30) {
  const rows = [...(data?.items || [])];
  for (const r of [...(session?.events || []), ...(session?.recent || [])]) {
    if (r.action !== "BUY" || !Number.isFinite(r.ready)) continue;
    const ready = new Date(r.ready * 1000).toISOString(),
      date = ready.slice(0, 10);
    const item = {
      symbol: r.symbol,
      company: r.symbol,
      exchange: "US",
      kind: "reaction",
      url: r.url,
      source: "SEC",
      ready,
      date,
      marketDate: date,
      change: r.change * 100,
      excess: r.excess * 100,
      volume: r.volume_ratio,
      priceUrl:
        "https://finance.yahoo.com/quote/" +
        encodeURIComponent(r.symbol) +
        "/history/",
    };
    if (validItem(item)) rows.push(item);
  }
  const seen = new Set();
  const today = Math.floor(now / DAY) * DAY;
  return rows
    .filter((r) => {
      const t = Date.parse(r.date);
      if (
        t > today ||
        t <= today - days * DAY ||
        seen.has(r.url) ||
        (r.kind === "reaction" && Date.parse(r.ready) > now)
      )
        return false;
      seen.add(r.url);
      return true;
    })
    .sort((a, b) => b.date.localeCompare(a.date));
}

export function reactionActive(row, now) {
  const age = now - Date.parse(row.ready);
  return row.kind === "reaction" && age >= 0 && age < DAY;
}
