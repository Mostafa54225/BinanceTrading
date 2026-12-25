import React, { useState, useEffect, useRef } from "react";
import { Check, Minus, X, Clock3 } from "lucide-react";
import { channelLevels, entrySummary, eventKind } from "./entries";

function utc(time) {
  return new Date(time * 1000).toISOString().slice(11, 19);
}

function eventLabel(kind, t) {
  return {
    bought: t("Bought", "تم الشراء"),
    sold: t("Sold", "تم البيع"),
    attempt: t("Buy attempt", "محاولة شراء"),
    unfilled: t("No fill", "لم يُنفذ"),
    alert: t("Alert", "تنبيه"),
    order: t("Order", "أمر"),
    system: t("System", "النظام"),
  }[kind];
}

export function FillNotice({ logs, t, mode }) {
  const last = useRef(logs.at(-1)?.time ?? 0);
  const [updates, setUpdates] = useState([]);
  useEffect(() => {
    const next = logs.filter(
      (l) =>
        l.time > last.current &&
        ["bought", "sold", "alert"].includes(eventKind(l.message)),
    );
    last.current = logs.at(-1)?.time ?? last.current;
    if (next.length) setUpdates((old) => [...old, ...next].slice(-4));
  }, [logs]);
  if (!updates.length) return null;
  return (
    <div className="fill-notice box pad" role="status">
      <div className="between">
        <strong>
          {t("Trade update", "تحديث التداول")} · {mode}
        </strong>
        <button
          className="flat"
          aria-label={t("Dismiss", "إغلاق")}
          onClick={() => setUpdates([])}
        >
          <X size={16} />
        </button>
      </div>
      {updates.map(({ time, message }) => (
        <p key={time} dir="ltr">
          <small>{utc(time)} UTC</small> · {message}
        </p>
      ))}
    </div>
  );
}

function History({ d, t }) {
  const [trades, filter] = useState(false);
  const events = d.logs
    .map((l) => ({ ...l, kind: eventKind(l.message) }))
    .reverse()
    .filter((l) => !trades || l.kind !== "system");
  const latest = Math.max(0, ...d.scanner.map((x) => x.at));
  return (
    <section className="box pad activity-history">
      <div className="between">
        <h2>{t("Bot activity", "نشاط الروبوت")}</h2>
        <div className="activity-filter">
          <button aria-pressed={!trades} onClick={() => filter(false)}>
            {t("All", "الكل")}
          </button>
          <button aria-pressed={trades} onClick={() => filter(true)}>
            {t("Trades", "التداولات")}
          </button>
        </div>
      </div>
      <div className="between activity-caption">
        <small>
          {t("Last scan result", "آخر نتيجة فحص")}{" "}
          <bdi>{latest ? utc(latest) + " UTC" : "—"}</bdi>
        </small>
        <small>
          {d.orders.length} {t("active orders", "أوامر نشطة")}
        </small>
      </div>
      <div className="activity-list">
        {!events.length && (
          <p className="muted">
            {t(
              "No recent order events. Confirmed buys and sells will appear here.",
              "لا توجد أوامر حديثة. ستظهر عمليات الشراء والبيع المؤكدة هنا.",
            )}
          </p>
        )}
        {events.map(({ time, message, kind }) => (
          <div key={time} className="activity-event">
            <time dir="ltr">
              {new Date(time * 1000)
                .toISOString()
                .slice(5, 19)
                .replace("T", " ")}
            </time>
            <span
              className={
                "tag " +
                (kind === "bought" ? "good" : kind === "alert" ? "bad" : "")
              }
            >
              {eventLabel(kind, t)}
            </span>
            <bdi dir="ltr">
              {kind === "attempt"
                ? message.split(" ").slice(0, 2).join(" ")
                : message}
            </bdi>
          </div>
        ))}
      </div>
    </section>
  );
}

function CheckRow({ ok, title, value }) {
  return (
    <div className="check-row">
      {ok ? (
        <Check size={15} className="good" />
      ) : (
        <Minus size={15} color="#f6bd69" />
      )}
      <span>{title}</span>
      <bdi dir="ltr">{value}</bdi>
    </div>
  );
}

function PairChecks({ item, d, t, fmt, label }) {
  const { symbol, bar, entry, strategy, score, action } = item;
  const [levels, setLevels] = useState(null);
  const source = d.mode === "TESTNET" ? "testnet" : "spot";
  const channel = strategy === "Channel";
  useEffect(() => {
    if (!channel) return;
    const controller = new AbortController();
    const query = new URLSearchParams({ symbol, interval: "1h", source });
    fetch("/api/chart?" + query, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) return;
        const levels = channelLevels(await response.json(), bar, entry);
        if (!controller.signal.aborted) setLevels(levels);
      })
      .catch(() => {}); // Scanner decisions remain available if candle history is offline.
    return () => controller.abort();
  }, [channel, symbol, bar, entry, source]);
  return (
    <>
      <div className="between activity-caption">
        <strong dir="ltr">
          {symbol} · {strategy}
        </strong>
        <small>
          {utc(bar)} UTC ·{" "}
          <span className={"tag " + (action === "BUY" ? "good" : "")}>
            {label(action)}
          </span>
        </small>
      </div>
      <div className="entry-checks">
        <CheckRow
          title={t("Signal score", "نقاط الإشارة")}
          ok={score >= (item.cutoff ?? d.plan.min_score)}
          value={fmt(score) + " / " + (item.cutoff ?? d.plan.min_score)}
        />
        {d.active_model && (
          <CheckRow
            title={t("24h Spot volume", "حجم السوق الفوري خلال ٢٤ ساعة")}
            ok={item.spot_volume >= Math.max(2000000, d.plan.min_volume)}
            value={fmt(item.spot_volume, 0) + " USDT"}
          />
        )}
        {d.auto_5m && item.checks && (
          <>
            <CheckRow
              title={t("EMA9 / EMA21", "المتوسطات ٩ و٢١")}
              ok={item.checks.trend}
              value={fmt(item.ema9, 8) + " / " + fmt(item.ema21, 8)}
            />
            <CheckRow
              title={t("Rising close", "إغلاق صاعد")}
              ok={item.checks.momentum}
              value={fmt(item.entry, 8)}
            />
            <CheckRow
              title="RSI · 50–73"
              ok={item.checks.rsi}
              value={fmt(item.rsi)}
            />
            <CheckRow
              title={t("Volume ≥ 0.7× average", "الحجم ≥ ٠٫٧ من المتوسط")}
              ok={item.checks.volume}
              value={fmt(item.volume_ratio) + "×"}
            />
            <CheckRow
              title={t("ATR below 3%", "التذبذب أقل من ٣٪")}
              ok={item.checks.volatility}
              value={fmt(item.volatility * 100) + "%"}
            />
          </>
        )}
        {levels && (
          <>
            <CheckRow
              title={t(
                "Close / prior weekly high",
                "الإغلاق / أعلى سعر أسبوعي سابق",
              )}
              ok={levels.breakout}
              value={fmt(entry, 8) + " / " + fmt(levels.high, 8)}
            />
            <CheckRow
              title={t("Close within hourly range", "الإغلاق ضمن نطاق الساعة")}
              ok={levels.strength >= 0.65}
              value={
                levels.strength == null
                  ? "—"
                  : fmt(levels.strength * 100) + "% / 65%"
              }
            />
          </>
        )}
      </div>
      <small>
        {channel
          ? t(
              "Channel also requires 1.25× average volume, positive momentum and BTC trend, and volatility below 3%.",
              "تتطلب الاستراتيجية حجم تداول يعادل ١٫٢٥ مرة من المتوسط وزخماً واتجاهاً إيجابياً لبيتكوين وتذبذباً أقل من ٣٪.",
            )
          : item.why}
      </small>
    </>
  );
}

export function ActivityPanel({ d, current, t, fmt, label }) {
  const stamp = d.server_time ?? d.heartbeat;
  const [clock, setClock] = useState({ stamp, elapsed: 0 });
  useEffect(() => {
    const start = Date.now();
    const timer = setInterval(
      () => setClock({ stamp, elapsed: (Date.now() - start) / 1000 }),
      1000,
    );
    return () => clearInterval(timer);
  }, [stamp]);
  const elapsed = clock.stamp === stamp ? clock.elapsed : 0;
  const entries = entrySummary(d, stamp + elapsed);
  const focus =
    current ??
    entries.fresh.find((x) => d.positions[x.symbol]) ??
    entries.fresh[0] ??
    d.scanner[0];
  const stale = elapsed > 12;
  const reason = stale
    ? t("Dashboard updates delayed", "تأخر تحديث اللوحة")
    : d.observer
      ? t("Observation only", "المراقبة فقط")
      : d.status !== "running"
        ? label(d.status)
        : d.reason
          ? label(d.reason)
          : d.auto_5m
            ? d.auto_note ||
              (!entries.count
                ? t("Reading closed candles", "قراءة الشموع المغلقة")
                : !entries.inWindow
                  ? t(
                      "Waiting for the next 5m close",
                      "بانتظار إغلاق الخمس دقائق",
                    )
                  : t(
                      "Checking Testnet conditions",
                      "فحص شروط الشبكة التجريبية",
                    ))
            : !entries.inWindow
              ? t("Waiting for the entry window", "بانتظار فترة الدخول")
              : !entries.count
                ? t("Waiting for fresh scans", "بانتظار فحص حديث")
                : !entries.buys
                  ? t(
                      "No BUY signals on fresh scans",
                      "لا توجد إشارات شراء حديثة",
                    )
                  : t(
                      "BUY signal detected. Check activity for fills.",
                      "ظهرت إشارة شراء. راجع النشاط للتأكد من التنفيذ.",
                    );
  if (d.practice)
    return (
      <div id="bot-activity">
        <History d={d} t={t} />
      </div>
    );
  return (
    <div id="bot-activity" className="activity-grid">
      <section className="box pad">
        <div className="between">
          <h2>
            {t("Entry watch", "مراقبة الدخول")}{" "}
            <span className="tag">{d.mode}</span>
          </h2>
          {!stale && (
            <small className="entry-timer">
              <Clock3 size={14} />
              {d.auto_5m
                ? t("Next 5m close in", "الإغلاق التالي خلال")
                : entries.inWindow
                  ? t("Window closes in", "تنتهي الفترة خلال")
                  : t("Window opens in", "تبدأ الفترة خلال")}
              <bdi>
                {new Date(entries.seconds * 1000).toISOString().slice(14, 19)}
              </bdi>
            </small>
          )}
        </div>
        <p className="activity-state">{reason}</p>
        {focus && !stale && entries.fresh.includes(focus) ? (
          <PairChecks
            key={[
              d.mode,
              focus.symbol,
              focus.bar,
              focus.strategy,
              focus.entry,
            ].join("/")}
            item={focus}
            {...{ d, t, fmt, label }}
          />
        ) : (
          <small>
            {d.auto_5m
              ? t("Waiting for the latest 5m scan.", "بانتظار فحص الخمس دقائق.")
              : t(
                  "Waiting for a fresh result for this hour.",
                  "بانتظار نتيجة حديثة لهذه الساعة.",
                )}
          </small>
        )}
      </section>
      <History d={d} t={t} />
    </div>
  );
}

export function Practice({ d, t, send, fmt }) {
  const run = d.practice;
  const p = d.positions[run.symbol];
  const [now, setNow] = useState(d.server_time);
  useEffect(() => {
    const start = Date.now();
    setNow(d.server_time);
    const timer = setInterval(
      () => setNow(d.server_time + (Date.now() - start) / 1000),
      1000,
    );
    return () => clearInterval(timer);
  }, [d.server_time]);
  const running = d.status === "running";
  const remaining = Math.max(
    0,
    Math.ceil((p ? p.opened + run.hold : run.next) - now),
  );
  const message =
    {
      Holding: t("Holding", "احتفاظ"),
      "Waiting for safe exit": t(
        "Waiting for verified account and fresh quote",
        "بانتظار التحقق وسعر حديث",
      ),
      Buying: t("Buying", "جارٍ الشراء"),
      Selling: t("Selling", "جارٍ البيع"),
      "Checking liquidity": t("Checking liquidity", "فحص السيولة"),
      Reconciling: t("Checking fills and balance", "مراجعة التنفيذ والرصيد"),
      "Waiting for liquid pair": t(
        "Waiting for a liquid pair with a fresh price",
        "بانتظار زوج بسعر حديث وسيولة كافية",
      ),
    }[run.message] ?? run.message;
  return (
    <section className="box pad space-y-4">
      <div className="between">
        <h2>{t("Testnet cycles", "دورات تجريبية")}</h2>
        <span className="tag good">{t("Virtual funds", "أموال افتراضية")}</span>
      </div>
      <small>
        {t("Buy attempts", "محاولات الشراء")} · {run.attempts}/{run.limit} · ~
        {run.amount} USDT
      </small>
      <div className="bar">
        <i style={{ width: (100 * run.attempts) / run.limit + "%" }} />
      </div>
      <div>
        <strong>
          {run.symbol ?? "—"} · {!running ? d.status : message}
        </strong>
        {running && !run.ending && remaining > 0 && (
          <p className="muted mt-2">
            {p
              ? t("Timed exit in", "الخروج خلال")
              : t("Next check in", "الفحص التالي خلال")}{" "}
            {remaining}s
          </p>
        )}
        {run.ending && (
          <p>
            {t(
              "Finishing. No further buys.",
              "جارٍ الإنهاء. لا عمليات شراء إضافية.",
            )}
          </p>
        )}
        {p && (
          <div className="mt-3">
            <p>
              {t("Entry", "الدخول")} · {fmt(p.entry, 8)}
            </p>
            <p>
              {t("Stop / target", "الوقف / الهدف")} · {fmt(p.stop, 8)} /{" "}
              {fmt(p.target, 8)}
            </p>
            <p>
              {p.oco
                ? t("Protective orders acknowledged", "تم تأكيد أوامر الحماية")
                : t("Protection unconfirmed", "الحماية غير مؤكدة")}
            </p>
          </div>
        )}
      </div>
      <p className="muted">
        {t(
          "The strategy is suspended. Timed exits require a running session, verified orders and a fresh quote. Pause and Stop leave protective orders in place.",
          "الاستراتيجية معلقة. يتطلب الخروج المؤقت جلسة نشطة وأوامر مؤكدة وسعراً حديثاً. تبقى أوامر الحماية عند الإيقاف.",
        )}
      </p>
      {!run.ending && (
        <button onClick={() => send("end_practice")}>
          {t("End cycles", "إنهاء الدورات")}
        </button>
      )}
    </section>
  );
}
