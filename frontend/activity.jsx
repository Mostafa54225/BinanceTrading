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
      {ok == null ? (
        <Minus size={15} aria-label="Pending" className="muted" />
      ) : ok ? (
        <Check size={15} className="good" />
      ) : (
        <X size={15} className="bad" aria-label="Failed" />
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
            value={
              fmt(item.spot_volume, 0) +
              " / " +
              fmt(Math.max(2000000, d.plan.min_volume), 0) +
              " USDT"
            }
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
      {item.entry_checks && <EntryBreakdown {...{ item, d, t, fmt }} />}
      {(!item.entry_checks ||
        item.action !== "HOLD" ||
        d.positions[item.symbol]) && (
        <small>
          {channel
            ? t(
                "Channel also requires 1.25× average volume, positive momentum and BTC trend, and volatility below 3%.",
                "تتطلب الاستراتيجية حجم تداول يعادل ١٫٢٥ مرة من المتوسط وزخماً واتجاهاً إيجابياً لبيتكوين وتذبذباً أقل من ٣٪.",
              )
            : item.why}
        </small>
      )}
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

function EntryBreakdown({ item, d, t, fmt }) {
  const checks = item.entry_checks,
    ex = item.execution,
    order = item.order_checks || {};
  const titles = {
    history: t(
      "Valid hourly average and positive 5m / 15m ATR",
      "متوسط ساعي صالح وتذبذب موجب لـ ٥ و١٥ دقيقة",
    ),
    trend: t(
      "1h MA20 rising over 3 bars, above MA50, close above MA20",
      "متوسط ٢٠ صاعد خلال ٣ ساعات وفوق ٥٠ والإغلاق أعلى منه",
    ),
    rising: t("1h MA9 > MA20", "متوسط ٩ أعلى من ٢٠ على الساعة"),
    rsi: "1h RSI · 50–78",
    volatility: "1h ATR / close < 3.2%",
    stable: t("15m price change ≥ −4%", "تغير السعر خلال ١٥ دقيقة ≥ −٤٪"),
    gap: t("Stop distance ≤ 6%", "مسافة الوقف ≤ ٦٪"),
    neutral: t(
      "No volatility or trend exit",
      "لا توجد إشارة خروج بسبب التذبذب أو الاتجاه",
    ),
    quarter: t("15m candle just closed", "إغلاق شمعة ١٥ دقيقة الآن"),
    ceiling: t(
      "15m close > prior 24h high",
      "إغلاق ١٥ دقيقة فوق أعلى سعر خلال ٢٤ ساعة سابقة",
    ),
    prior: t(
      "Previous close ≤ its prior 24h high",
      "الإغلاق السابق لم يتجاوز قمة اليوم السابق",
    ),
    volume15: t(
      "15m volume ≥ 1.5× prior 20 bars’ mean",
      "حجم ١٥ دقيقة ≥ ١٫٥ من متوسط آخر ٢٠ شمعة",
    ),
    strength70: t(
      "15m close in top 30% of range",
      "إغلاق ١٥ دقيقة في أعلى ٣٠٪ من النطاق",
    ),
    distance: t(
      "Close ≤ breakout level + 1.5 ATR",
      "الإغلاق ≤ مستوى الاختراق + ١٫٥ ATR",
    ),
    support: t("15m close ≥ MA20", "إغلاق ١٥ دقيقة ≥ متوسط ٢٠"),
    hour: t("Hourly candle just closed", "إغلاق شمعة الساعة الآن"),
    touch: t("1h low ≤ MA20", "أدنى سعر للساعة ≤ متوسط ٢٠"),
    above: t("1h close > MA20", "إغلاق الساعة أعلى من متوسط ٢٠"),
    green: t("1h close > open", "إغلاق الساعة أعلى من الافتتاح"),
    previous: t(
      "Previous hourly close ≤ its MA20",
      "إغلاق الساعة السابقة ≤ متوسط ٢٠ حينها",
    ),
    momentum: "1h RSI > 50",
    volume60: t(
      "1h volume ≥ 1.05× prior 20 bars’ mean",
      "حجم الساعة ≥ ١٫٠٥ من متوسط ٢٠ شمعة",
    ),
    confirm: t(
      "15m volume ≥ 1× prior 20 bars’ mean",
      "حجم ١٥ دقيقة ≥ متوسط ٢٠ شمعة",
    ),
    strength55: t(
      "15m close in top 45% of range",
      "إغلاق ١٥ دقيقة في أعلى ٤٥٪ من النطاق",
    ),
  };
  const value = (k) => {
    const key =
      { confirm: "volume15", strength55: "strength70", momentum: "rsi" }[k] ||
      k;
    if (!(key in checks.values)) return "";
    return (
      fmt(checks.values[key]) +
      (key.startsWith("volume") ? "×" : key === "rsi" ? "" : "%")
    );
  };
  const group = (title, rows) => {
    const failed = rows.filter(([, ok]) => ok === false);
    const pending = rows.filter(([, ok]) => ok == null);
    return (
      <details className="check-group">
        <summary>
          <strong>{title}</strong>
          <span
            className={
              failed.length ? "bad" : pending.length ? "muted" : "good"
            }
          >
            {failed.length
              ? failed.length + t(" failed", " غير مستوفى")
              : pending.length
                ? t("Pending", "قيد الانتظار")
                : t("Passed", "مستوفى")}
          </span>
        </summary>
        {rows.map(([title, ok, v]) => (
          <CheckRow key={title} title={title} ok={ok} value={v} />
        ))}
      </details>
    );
  };
  const section = (key, title) =>
    group(
      title,
      Object.entries(checks[key]).map(([k, ok]) => [titles[k], ok, value(k)]),
    );
  const min = Math.max(2000000, d.plan.min_volume);
  const why = [
    item.spot_volume < min &&
      t("Spot volume below minimum", "حجم التداول دون الحد الأدنى"),
    item.score < item.cutoff &&
      t("Score below minimum", "النقاط أقل من المطلوب"),
    !checks.common.trend &&
      t("Hourly trend not bullish", "اتجاه الساعة غير صاعد"),
    Object.values(checks.common).includes(false) &&
      checks.common.trend &&
      t("Shared checks failed", "شروط مشتركة غير مستوفاة"),
    !checks.channel_ready &&
      !checks.pullback_ready &&
      (!checks.channel.quarter
        ? t(
            "No 15m or hourly close on this scan",
            "لم تغلق شمعة ربع ساعة أو ساعة في هذا الفحص",
          )
        : t("Neither setup confirmed", "لم تتأكد أي من الإشارتين")),
    ex &&
      item.quote_volume < d.plan.min_volume &&
      t("Low Testnet volume", "حجم الشبكة التجريبية منخفض"),
    ex?.minimum > d.auto_amount &&
      t("Order cap below exchange minimum", "سقف الطلب دون حد المنصة"),
    order.size === false && t("Order size rejected", "حجم الطلب مرفوض"),
  ].filter(Boolean);
  const rate = (v) => fmt(v * 100, 3) + "%";
  const limit = d.plan.max_spread;
  const atMost = (v, b) => (v == null ? null : v <= b);
  return (
    <>
      {why.length > 0 && !d.positions[item.symbol] && (
        <p className="blockers">{why.join(" · ")}</p>
      )}
      <small>
        {t(
          "All shared checks and either entry setup must pass. Values use closed candles.",
          "يلزم تحقق الشروط المشتركة وإحدى طريقتي الدخول. القيم من الشموع المغلقة.",
        )}
      </small>
      {section("common", t("Shared checks", "الشروط المشتركة"))}
      {section(
        "channel",
        t("Channel · 15m breakout", "القناة · اختراق ربع ساعة"),
      )}
      {section("pullback", t("Trend Pullback · 1h", "التراجع · ساعة"))}
      {ex &&
        group(t("Testnet eligibility", "أهلية الشبكة التجريبية"), [
          [
            t(
              "Entry window open after close",
              "فترة الدخول بعد الإغلاق مفتوحة",
            ),
            ex.window,
            "≤ " + d.auto_max_age + "s",
          ],
          [
            t(
              "Storage online, no recovery review",
              "التخزين متصل ولا توجد مراجعة معلقة",
            ),
            ex.ready,
          ],
          [
            t("Engine running, funded and synced", "المحرك يعمل وممول ومتزامن"),
            d.status === "running" &&
              !d.observer &&
              d.cash != null &&
              ex.synced &&
              !d.recovering,
          ],
          [
            t("No risk or performance block", "لا قيود مخاطر أو أداء"),
            !d.reason && !ex.suspended,
          ],
          [
            t(
              "Free slot, pair unheld and no attempt this bar",
              "مركز متاح والزوج غير مملوك ولا محاولة في الشمعة",
            ),
            Object.keys(d.positions).length < d.plan.limits.slots &&
              !d.positions[item.symbol] &&
              !ex.attempted,
          ],
          [
            t("Listed pair and fresh quote", "زوج مدرج وسعر حديث"),
            ex.listed && ex.fresh,
          ],
          [
            t(
              "Market order and OCO protection supported",
              "أوامر السوق والحماية متاحة",
            ),
            ex.protected,
          ],
          [
            t("Testnet volume ≥ minimum", "حجم الشبكة التجريبية ≥ الحد الأدنى"),
            item.quote_volume >= d.plan.min_volume,
            fmt(item.quote_volume, 0) +
              " / " +
              fmt(d.plan.min_volume, 0) +
              " USDT",
          ],
          [
            t("Order cap ≥ minimum", "سقف الطلب ≥ الحد الأدنى"),
            ex.minimum == null ? null : d.auto_amount >= ex.minimum,
            fmt(d.auto_amount) + " / " + fmt(ex.minimum) + " USDT",
          ],
        ])}
      {ex &&
        group(
          t("After a BUY signal · order checks", "بعد إشارة شراء · شروط الطلب"),
          [
            [
              t("Fresh, valid order book", "دفتر أوامر صالح وحديث"),
              order.book === false ? false : order.quote,
            ],
            [
              t("Quote vs ask ≤ 0.3%", "فرق السعر عن العرض ≤ ٠٫٣٪"),
              atMost(order.quote_gap, 0.003),
              rate(order.quote_gap),
            ],
            [
              t("Ask vs Spot ≤ 1%", "فرق العرض عن السوق ≤ ١٪"),
              atMost(order.spot_gap, 0.01),
              rate(order.spot_gap),
            ],
            [
              t("Spread ≤ ", "الفارق ≤ ") + rate(limit),
              atMost(order.spread, limit),
              rate(order.spread),
            ],
            [
              t("Slippage ≤ ", "الانزلاق ≤ ") + rate(limit),
              atMost(order.slip, limit),
              rate(order.slip),
            ],
            [
              t("Depth ≥ ", "العمق ≥ ") + fmt(3 * d.auto_amount) + " USDT",
              order.depth == null ? null : order.depth >= 3 * d.auto_amount,
              fmt(order.depth),
            ],
            [
              t(
                "Round-trip cost ≤ 25% of stop gap",
                "تكلفة التداول ≤ ٢٥٪ من مسافة الوقف",
              ),
              order.cost == null ? null : order.cost > 0 && order.cost <= 0.25,
              rate(order.cost),
            ],
            [
              t("Valid stop and target prices", "الوقف والهدف ضمن حدود المنصة"),
              order.prices,
            ],
            [
              t("Reward/risk ≥ ", "العائد للمخاطرة ≥ ") + d.plan.limits.rr,
              order.reward == null ? null : order.reward >= d.plan.limits.rr,
              fmt(order.reward),
            ],
            [
              t(
                "Risk budget, lot size and protective sell minimum",
                "ميزانية المخاطر والكمية والحد الأدنى للبيع الوقائي",
              ),
              order.experiment,
            ],
            [
              t("Final wallet and size limits", "حدود المحفظة والحجم النهائية"),
              order.experiment === false ? null : order.size,
            ],
          ],
        )}
    </>
  );
}
