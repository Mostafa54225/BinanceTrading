import React, { useEffect, useRef, useState } from "react";
import { Maximize, LocateFixed } from "lucide-react";
import {
  createChart,
  CandlestickSeries,
  AreaSeries,
  createSeriesMarkers,
} from "lightweight-charts";
import {
  alignMarkers,
  intervals,
  quickIntervals,
  intervalKey,
  recentRange,
  subscribe,
} from "./candles";

function makeChart(root, interval) {
  return createChart(root, {
    autoSize: true,
    layout: {
      background: { color: "transparent" },
      textColor: "#93a3b3",
      fontSize: 11,
    },
    grid: { vertLines: { visible: false }, horzLines: { color: "#202934" } },
    rightPriceScale: { borderVisible: false },
    timeScale: {
      borderVisible: false,
      timeVisible: !["1d", "3d", "1w", "1M"].includes(interval),
      secondsVisible: interval === "1s",
      lockVisibleTimeRangeOnResize: true,
      rightOffset: 3,
    },
  });
}

export function Chart({ curve, drawdown = false, height = 285 }) {
  const root = useRef();
  useEffect(() => {
    const chart = makeChart(root.current);
    const line = chart.addSeries(AreaSeries, {
      lineWidth: 2,
      lineColor: drawdown ? "#ff7885" : "#54e0ab",
      topColor: drawdown ? "#ff788533" : "#54e0ab44",
      bottomColor: "#10161e00",
    });
    let peak = 0;
    line.setData(
      curve.map(([time, v]) => {
        peak = Math.max(peak, v);
        return { time, value: drawdown ? 100 * (v / peak - 1) : v };
      }),
    );
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [JSON.stringify(curve), drawdown]);
  return <div dir="ltr" ref={root} style={{ height }} />;
}

function Candles({
  symbol,
  interval,
  markers,
  t,
  regime,
  fmt,
  viewport,
  venue,
  onVenue,
}) {
  const root = useRef(),
    updateMarkers = useRef(null);
  const [quote, setQuote] = useState(null);
  const [feed, setFeed] = useState({ state: "connecting" });
  const text = {
    connecting: t("Connecting", "جارٍ الاتصال"),
    syncing: t("Syncing", "جارٍ التحديث"),
    streaming: t("Streaming", "بث مباشر"),
    delayed: t("Reconnecting", "إعادة الاتصال"),
    polling: t("Polling", "تحديث دوري"),
  };
  useEffect(() => {
    const chart = makeChart(root.current, interval);
    const series = chart.addSeries(CandlestickSeries, {
      upColor: "#54e0ab",
      downColor: "#fc7887",
      borderVisible: false,
      wickUpColor: "#54e0ab",
      wickDownColor: "#fc7887",
    });
    const pins = createSeriesMarkers(series, []);
    let bars = [],
      trades = [];
    const scale = chart.timeScale();
    function resetView(view) {
      if (!bars.length) return;
      series.priceScale().applyOptions({ autoScale: true });
      if (view === "all") scale.fitContent();
      else scale.setVisibleLogicalRange(recentRange(bars, scale.width()));
    }
    viewport.current = resetView;
    const mark = () => pins.setMarkers(alignMarkers(trades, bars));
    updateMarkers.current = (items) => {
      trades = items;
      mark();
    };
    function history(rows) {
      const first = !bars.length;
      const range = !first && scale.getVisibleRange();
      const following = !first && scale.scrollPosition() >= 0;
      bars = rows;
      const price = bars.at(-1).close;
      const precision =
        price >= 100 ? 2 : price >= 1 ? 4 : price >= 0.01 ? 6 : 8;
      series.applyOptions({
        priceFormat: { type: "price", precision, minMove: 10 ** -precision },
      });
      series.setData(bars);
      mark();
      if (first) resetView("recent");
      else if (range && !following && range.to >= bars[0].time)
        scale.setVisibleRange(range);
      setQuote(price);
    }
    function tick(bar) {
      const latest = bars.at(-1);
      if (!latest || bar.time < latest.time) return;
      if (bar.time === latest.time) bars[bars.length - 1] = bar;
      else bars.push(bar);
      series.update(bar);
      if (bar.time !== latest.time) {
        if (bars.length > 1500) {
          const range = scale.getVisibleRange();
          bars = bars.slice(-1200);
          series.setData(bars);
          if (range && range.to >= bars[0].time) scale.setVisibleRange(range);
        }
        mark();
      }
      setQuote(bar.close);
    }
    const unsubscribe = subscribe(
      symbol,
      interval,
      history,
      tick,
      (state, at) => setFeed((prev) => ({ state, at: at ?? prev.at })),
      venue,
    );
    return () => {
      unsubscribe();
      viewport.current = null;
      updateMarkers.current = null;
      chart.remove();
    };
  }, [symbol, interval, viewport, venue]);
  useEffect(() => {
    updateMarkers.current?.(markers);
  }, [JSON.stringify(markers), symbol, interval]);
  return (
    <>
      <div className="between chart-top">
        <div className="row" dir="ltr">
          <h2>{symbol}</h2>
          <strong className="chart-price">{fmt(quote, 8)}</strong>
          {onVenue ? (
            <select
              className="chart-source"
              aria-label={t("Chart price source", "مصدر سعر الرسم")}
              value={venue}
              onChange={(event) => onVenue(event.target.value)}
            >
              <option value="spot">Binance Spot</option>
              <option value="testnet">Testnet</option>
            </select>
          ) : (
            <span className="tag">
              {venue === "spot" ? "Binance Spot" : "Testnet"}
            </span>
          )}
        </div>
        <div className="row">
          <small>{regime}</small>
          <small
            className="chart-status"
            data-state={feed.state}
            data-update={feed.at}
          >
            <i />
            {text[feed.state]}
            {feed.at && (
              <bdi>{new Date(feed.at).toISOString().slice(11, 19)} UTC</bdi>
            )}
          </small>
        </div>
      </div>
      <div className="chart-plot">
        <div dir="ltr" ref={root} style={{ height: 316 }} />
        {quote === null && (
          <p className="muted">
            {feed.state === "delayed"
              ? t(
                  "Chart data unavailable. Retrying…",
                  "بيانات الرسم غير متاحة. جارٍ إعادة المحاولة…",
                )
              : t("Waiting for candles…", "بانتظار الشموع…")}
          </p>
        )}
      </div>
    </>
  );
}

export function MarketChart({
  auto,
  symbol,
  mode,
  markers,
  t,
  regime,
  fmt,
  sources,
}) {
  const viewport = useRef(null);
  const [selected, setSelected] = useState("spot");
  const venue = sources?.includes(selected)
    ? selected
    : (sources?.[0] ?? (mode === "TESTNET" ? "testnet" : "spot"));
  const reference = mode === "TESTNET" && venue === "spot";
  const [interval, choose] = useState(() =>
    intervals.includes(localStorage.getItem(intervalKey))
      ? localStorage.getItem(intervalKey)
      : "5m",
  );
  function change(value) {
    choose(value);
    localStorage.setItem(intervalKey, value);
  }
  if (mode === "BACKTEST")
    return (
      <section className="box pad muted">
        {t(
          "Real-time charts are off during backtests.",
          "الرسوم المباشرة متوقفة أثناء الاختبار التاريخي.",
        )}
      </section>
    );
  return (
    <section className="box chart-box">
      <div dir="ltr" className="chart-tools">
        <div
          className="chart-intervals"
          role="group"
          aria-label={t("Candle interval", "الفاصل الزمني للشمعة")}
        >
          {quickIntervals.map((value) => (
            <button
              key={value}
              aria-pressed={value === interval}
              onClick={() => change(value)}
            >
              {value}
            </button>
          ))}
          <select
            aria-label={t("All timeframes", "كل الأطر الزمنية")}
            value={interval}
            onChange={(e) => change(e.target.value)}
          >
            {intervals.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </div>
        <div className="chart-views">
          <button
            onClick={() => viewport.current?.("recent")}
            title={t("Reset to recent candles", "العودة إلى أحدث الشموع")}
          >
            <LocateFixed size={14} /> {t("Recent", "الأحدث")}
          </button>
          <button
            onClick={() => viewport.current?.("all")}
            title={t("Fit all loaded candles", "عرض جميع الشموع المحمّلة")}
          >
            <Maximize size={14} /> {t("Fit all", "عرض الكل")}
          </button>
        </div>
      </div>
      <Candles
        key={[mode, venue, symbol, interval].join("/")}
        {...{ symbol, interval, t, fmt, viewport, venue }}
        onVenue={sources?.length > 1 ? setSelected : null}
        markers={reference ? [] : markers}
        regime={reference ? null : regime}
      />
      {auto ? (
        <small className="chart-note">
          {t(
            "Signals use closed 5m Spot candles. Orders and P&L use Testnet. Changing this chart does not change the strategy.",
            "تعتمد الإشارات على شموع السوق الفوري المغلقة كل ٥ دقائق. التنفيذ والأرباح على الشبكة التجريبية. تغيير الرسم لا يغيّر الاستراتيجية.",
          )}
        </small>
      ) : (
        reference && (
          <small className="chart-note">
            {t(
              "Spot prices are for reference. Signals, fills and P&L use Testnet prices.",
              "أسعار السوق الفوري للعرض فقط. تعتمد الإشارات والتنفيذ والأرباح والخسائر على أسعار الشبكة التجريبية.",
            )}
          </small>
        )
      )}
      {!sources && mode === "TESTNET" && (
        <small className="chart-note">
          {t(
            "Restart the dashboard server to enable Binance Spot prices.",
            "أعد تشغيل خادم اللوحة لتفعيل أسعار السوق الفوري.",
          )}
        </small>
      )}
    </section>
  );
}
