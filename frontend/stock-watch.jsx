import React, { useEffect, useState } from "react";
import {
  ArrowUpRight,
  ArrowRight,
  Newspaper,
  Search,
  RefreshCw,
  ChartNoAxesCombined,
} from "lucide-react";
import { parseWatch, watchRows, reactionActive } from "./watch";
import "./stock-watch.css";

const day = (value, ar) =>
  new Date(value).toLocaleDateString(ar ? "ar-EG" : "en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
const signed = (v) => (v > 0 ? "+" : "") + v.toFixed(2);
export function useStockWatch(enabled) {
  const [feed, setFeed] = useState(null),
    [failed, setFailed] = useState(false),
    [seq, refresh] = useState(0);
  useEffect(() => {
    if (!enabled) return;
    const ctrl = new AbortController();
    const check = async () => {
      try {
        const res = await fetch("/stock-watch.json", {
          signal: ctrl.signal,
          cache: "no-store",
        });
        if (!res.ok) throw Error();
        const data = parseWatch(await res.json());
        if (!ctrl.signal.aborted) {
          setFeed(data);
          setFailed(false);
        }
      } catch {
        if (!ctrl.signal.aborted) setFailed(true);
      }
    };
    check();
    const id = setInterval(check, 60000);
    return () => {
      clearInterval(id);
      ctrl.abort();
    };
  }, [enabled, seq]);
  return { feed, failed, reload: () => refresh((n) => n + 1) };
}

function Move({ r }) {
  if (!Number.isFinite(r.change)) return null;
  return (
    <bdi className={r.change > 0 ? "good" : r.change < 0 ? "bad" : "muted"}>
      {signed(r.change)}%
    </bdi>
  );
}

export function WatchStrip({ watch, session, t, now, open }) {
  const rows = watchRows(watch.feed, session, now, 7);
  return (
    <button type="button" className="box stock-strip" onClick={open}>
      <span>
        <Newspaper size={17} />
        {t("Stock news", "أخبار الأسهم")}{" "}
        <small>
          {t("· Event moves · 7 days", "· حركة السعر وقت الخبر · ٧ أيام")}
        </small>
      </span>
      <span className="watch-summary">
        {watch.failed
          ? t("Feed unavailable", "الأخبار غير متاحة")
          : !watch.feed
            ? t("Checking…", "جارٍ التحقق…")
            : !rows.length
              ? t(
                  "No positive updates in 7 days",
                  "لا توجد أخبار إيجابية خلال ٧ أيام",
                )
              : rows.slice(0, 3).map((r) => (
                  <span key={r.url} dir="ltr">
                    <b>{r.symbol}</b>
                    <Move r={r} />
                  </span>
                ))}
      </span>
      <span>
        {t("View watchlist", "عرض القائمة")} <ArrowRight size={15} />
      </span>
    </button>
  );
}

function Story({ r, t, ar, now }) {
  const reaction = r.kind === "reaction";
  const Icon = reaction ? ChartNoAxesCombined : Newspaper;
  const headline = reaction
    ? t("Strong trading after earnings", "تداول قوي بعد إعلان النتائج")
    : (ar && r.arTitle) || r.title;
  const body = reaction
    ? t(
        "The stock beat SPY by " +
          r.excess.toFixed(2) +
          " percentage points on " +
          r.volume.toFixed(2) +
          "× its usual volume after the results filing.",
        "تفوّق السهم على SPY بفارق " +
          r.excess.toFixed(2) +
          " نقطة مئوية بحجم تداول بلغ " +
          r.volume.toFixed(2) +
          " ضعف المتوسط بعد الإفصاح.",
      )
    : (ar && r.arDetail) || r.detail;
  return (
    <article className="stock-item box">
      <div className="between">
        <div className="row">
          <strong dir="ltr">{r.symbol}</strong>
          <small>
            <bdi>{r.exchange}</bdi>
          </small>
        </div>
        <span className={"tag " + (reaction ? "" : "good")}>
          <Icon size={14} />
          {reaction
            ? reactionActive(r, now)
              ? t("Confirmed reaction", "استجابة مؤكدة")
              : t("Expired reaction", "إشارة منتهية")
            : t("Company news", "خبر شركة")}
        </span>
      </div>
      <div className="stock-company">
        <bdi>{r.company}</bdi> · <time>{day(r.date, ar)}</time>
      </div>
      <h2>{headline}</h2>
      <p>{body}</p>
      {!reaction && (
        <p className="stock-risk">
          <b>{t("Watch for", "تنبيه")}</b> {(ar && r.arRisk) || r.risk}
        </p>
      )}
      <div className="stock-footer">
        <div className="between">
          <a href={r.url} target="_blank" rel="noopener noreferrer">
            <bdi>{r.source}</bdi>
            <ArrowUpRight size={15} />
          </a>
          {r.change == null ? (
            <small>
              {t("Market move unavailable", "حركة السعر غير متاحة")}
            </small>
          ) : (
            <a
              className="stock-move"
              href={r.priceUrl || r.url}
              target="_blank"
              rel="noopener noreferrer"
            >
              <small>{day(r.marketDate, ar)}</small>
              <Move r={r} />
              {r.volume != null && (
                <small>
                  <bdi>{r.volume.toFixed(2)}×</bdi> {t("vol.", "الحجم")}
                </small>
              )}
            </a>
          )}
        </div>
      </div>
    </article>
  );
}

export function StockWatch({ watch, session, now, ar, t }) {
  const [kind, filter] = useState("all"),
    [query, search] = useState(""),
    [days, range] = useState(30);
  const { feed, failed, reload } = watch;
  const rows = watchRows(feed, session, now, days);
  const visible = rows.filter(
    (r) =>
      (kind === "all" || kind === r.kind) &&
      [r.symbol, r.exchange, r.company, r.title, r.arTitle]
        .join(" ")
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  );
  const stale =
    failed || (feed && now - Date.parse(feed.checkedAt) > 3 * 3600000);
  return (
    <div className="stock-watch space-y-4">
      <div className="between">
        <div>
          <div className="row">
            <h1>{t("Stock news", "أخبار الأسهم")}</h1>
            <span className="tag">{t("Watch only", "للمتابعة فقط")}</span>
          </div>
          <p className="muted">
            {t(
              "Positive announcements and strong earnings reactions. No stock orders are placed.",
              "أخبار الشركات الإيجابية واستجابات السوق القوية للنتائج. لا يتم تنفيذ أوامر الأسهم.",
            )}
          </p>
          {feed?.coverage && (
            <small>
              {t(
                "Hourly cloud scan · issuer headlines matched by keywords",
                "مسح سحابي كل ساعة · عناوين الشركات حسب الكلمات المفتاحية",
              )}
              {" · "}
              {feed.coverage.publishers}/3
              {" · "}
              {feed.coverage.sec === "ok"
                ? t("30 US earnings checks", "فحص نتائج ٣٠ شركة أمريكية")
                : feed.coverage.sec === "off"
                  ? t("SEC checks off", "فحص الإفصاحات متوقف")
                  : t("SEC data delayed", "تأخرت بيانات الإفصاحات")}
            </small>
          )}
        </div>
        <div className="row">
          <small>
            {feed
              ? t("Last checked", "آخر تحقق") +
                " · " +
                feed.checkedAt.slice(0, 16).replace("T", " ") +
                " UTC"
              : failed
                ? t("Feed unavailable", "المصدر غير متاح")
                : t("Checking…", "جارٍ التحقق…")}
          </small>
          <button
            onClick={reload}
            aria-label={t("Reload watchlist", "تحديث القائمة")}
          >
            <RefreshCw size={15} />
          </button>
        </div>
      </div>
      {stale && (
        <p role="status" className="stock-warning">
          {t(
            "News updates delayed. Check each source date.",
            "تأخر تحديث الأخبار. تحقق من تاريخ كل مصدر.",
          )}
        </p>
      )}
      <div className="between stock-controls">
        <div className="row">
          {[
            ["all", t("All", "الكل")],
            ["headline", t("Company news", "أخبار الشركات")],
            ["reaction", t("Earnings reactions", "استجابات النتائج")],
          ].map(([value, name]) => (
            <button
              key={value}
              onClick={() => filter(value)}
              aria-pressed={kind === value}
            >
              {name}{" "}
              <bdi>
                {rows.filter((r) => value === "all" || r.kind === value).length}
              </bdi>
            </button>
          ))}
        </div>
        <div className="row">
          <label className="stock-search">
            <Search size={16} />
            <input
              type="search"
              value={query}
              placeholder={t("Ticker or company", "الرمز أو الشركة")}
              aria-label={t("Search stocks", "البحث عن سهم")}
              onChange={(e) => search(e.target.value)}
            />
          </label>
          <select
            aria-label={t("News period", "فترة الأخبار")}
            value={days}
            onChange={(e) => range(+e.target.value)}
          >
            {[7, 30, 90].map((n) => (
              <option value={n} key={n}>
                {n} {t("days", "يوم")}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div className="stock-list">
        {visible.map((r) => (
          <Story key={r.url} {...{ r, t, ar, now }} />
        ))}
      </div>
      {!visible.length && (
        <div className="box pad muted">
          {!feed
            ? t("Waiting for the news feed.", "في انتظار الأخبار.")
            : t("No stocks match these filters.", "لا توجد أسهم مطابقة.")}
        </div>
      )}
      <p className="muted">
        {t(
          "Price changes are close-to-close on the date shown. Volume is relative to the prior 20 sessions. News can already be priced in. Earnings reactions expire after 24 hours.",
          "التغيّر بين إغلاقين في التاريخ الموضح. يُقارن الحجم بمتوسط آخر ٢٠ جلسة. قد يعكس السعر الخبر بالفعل. تنتهي إشارة النتائج بعد ٢٤ ساعة.",
        )}
      </p>
    </div>
  );
}
