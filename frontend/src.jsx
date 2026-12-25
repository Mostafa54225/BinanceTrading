import React, { useState, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { Chart, MarketChart } from "./chart";
import { entrySummary } from "./entries";
import { StockWatch, WatchStrip, useStockWatch } from "./stock-watch";
import { ActivityPanel, FillNotice, Practice } from "./activity";
import {
  Activity,
  Newspaper,
  ChartNoAxesCombined,
  LayoutDashboard,
  Settings2,
  LogOut,
  ShieldAlert,
  Play,
  Pause,
  Square,
  FlaskConical,
  Globe,
  Wallet,
  ArrowUpRight,
  Radio,
  ShieldCheck,
} from "lucide-react";
import "./style.css";
import benchmark from "./benchmark";

const fmt = (v, n = 2) =>
  Number.isFinite(v)
    ? v.toLocaleString("en-US", {
        maximumFractionDigits: n,
        minimumFractionDigits: Math.min(n, 2),
      })
    : "—";
const pct = (v) => fmt(v * 100) + "%";
const positive = (v) => (v > 0 ? "good" : v < 0 ? "bad" : "");
const money = (v) => (
  <bdi className={positive(v)}>
    {v > 0 ? "+" : ""}
    {fmt(v)}
  </bdi>
);
const logo = (
  <div className="logo">
    <ChartNoAxesCombined size={29} strokeWidth={2.6} />
    Meridian
  </div>
);
async function api(path, body) {
  const res = await fetch(
    "/api/" + path,
    body
      ? {
          method: "POST",
          headers: { "X-Meridian": "1", "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : {},
  );
  if (!res.ok) throw Error(res.status);
  return res.json();
}
function Table({ labels, rows, empty }) {
  return (
    <div className="overflow-auto">
      <table>
        <thead>
          <tr>
            {labels.map((l, i) => (
              <th key={i}>{l}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              {row.map((v, j) => (
                <td key={j}>{v}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && <p className="text-center muted py-8">{empty}</p>}
    </div>
  );
}
function Settings({ t, d, send }) {
  const [plan, set] = useState(d.plan);
  const [pairs, setPairs] = useState(d.plan.pairs.join(", "));
  const names = {
    risk: "المخاطرة لكل صفقة",
    maximum: "أقصى مخاطرة",
    daily: "الخسارة اليومية",
    weekly: "الخسارة الأسبوعية",
    drawdown: "التراجع",
    slots: "عدد المراكز",
    asset: "تخصيص الأصل",
    exposure: "التعرض",
    rr: "العائد إلى المخاطرة",
    streak: "خسائر متتالية",
    cooldown: "الانتظار بالثواني",
    aggregate: "المخاطر المفتوحة",
    trailing: "وقف متحرك",
    breakeven: "نقطة التعادل",
    partial: "جني جزئي",
  };
  return (
    <form
      className="box pad space-y-6"
      onSubmit={(e) => {
        e.preventDefault();
        send("settings", { plan });
      }}
    >
      <h2>{t("Hourly strategies", "استراتيجيات الساعة")}</h2>
      {d.auto_5m && (
        <p className="muted">
          {d.active_model
            ? d.active_models[d.active_model] + " · 1,000 USDT · Testnet"
            : t(
                "5m auto uses Momentum 5m. Hourly strategies are suspended. Pair and risk settings still apply.",
                "وضع الخمس دقائق يستخدم استراتيجية الزخم. استراتيجيات الساعة معلّقة وتظل إعدادات الأزواج والمخاطر سارية.",
              )}
        </p>
      )}
      <div className="row">
        {[
          "Channel",
          "Reclaim",
          "Recovery",
          "Sweep",
          "Trend",
          "Reversion",
          "Breakout",
          "Momentum",
        ].map((n) => (
          <button
            type="button"
            key={n}
            className={plan.strategies.includes(n) ? "primary" : ""}
            onClick={() =>
              set({
                ...plan,
                strategies: plan.strategies.includes(n)
                  ? plan.strategies.filter((k) => k !== n)
                  : [...plan.strategies, n],
              })
            }
          >
            {n}
          </button>
        ))}
      </div>
      <label>
        {t(
          "USDT pairs, comma separated · leave empty to rotate through the eligible universe",
          "الأزواج مفصولة بفواصل إنجليزية، اتركها فارغة لفحص جميع الأزواج المؤهلة",
        )}
        <input
          dir="ltr"
          value={pairs}
          placeholder="BTCUSDT, ETHUSDT"
          onChange={(e) => {
            setPairs(e.target.value);
            set({
              ...plan,
              pairs: e.target.value
                .toUpperCase()
                .split(",")
                .map((v) => v.trim())
                .filter(Boolean),
            });
          }}
        />
      </label>
      {d.mode === "TESTNET" && !d.auto_5m && !d.practice && (
        <button
          type="button"
          onClick={() => {
            const selected = [
              "DOGEUSDT",
              "VTHOUSDT",
              "SHIBUSDT",
              "PEOPLEUSDT",
              "PEPEUSDT",
              "FLOKIUSDT",
              "MEMEUSDT",
              "1000SATSUSDT",
              "BONKUSDT",
              "WIFUSDT",
              "BOMEUSDT",
              "DOGSUSDT",
              "NEIROUSDT",
              "TURBOUSDT",
              "1MBABYDOGEUSDT",
              "CATIUSDT",
              "ACTUSDT",
              "1000CATUSDT",
              "PENGUUSDT",
              "TRUMPUSDT",
              "1000CHEEMSUSDT",
              "TSTUSDT",
              "MUBARAKUSDT",
              "TUTUSDT",
              "BROCCOLI714USDT",
              "BANANAS31USDT",
              "GIGGLEUSDT",
            ];
            setPairs(selected.join(", "));
            set({ ...plan, pairs: selected });
          }}
        >
          {t(
            "Load 27 study pairs · save to apply",
            "تحميل أزواج الدراسة الـ٢٧ · احفظ للتطبيق",
          )}
        </button>
      )}
      <h2>
        {t(
          "Risk limits · fractions of equity (0.01 = 1%)",
          "حدود المخاطر كنسبة من الرصيد (0.01 = 1%)",
        )}
      </h2>
      <div className="grid4">
        {Object.entries(plan.limits).map(([k, v]) => (
          <label key={k}>
            {t(k, names[k])}{" "}
            <input
              type={typeof v === "boolean" ? "checkbox" : "number"}
              step="any"
              disabled={d.mode === "TESTNET" && typeof v === "boolean"}
              checked={typeof v === "boolean" ? v : undefined}
              defaultValue={typeof v === "boolean" ? undefined : v}
              onChange={(e) =>
                set({
                  ...plan,
                  limits: {
                    ...plan.limits,
                    [k]:
                      typeof v === "boolean"
                        ? e.target.checked
                        : +e.target.value,
                  },
                })
              }
            />
          </label>
        ))}
      </div>
      <div className="grid4">
        {["min_score", "min_volume", "max_spread", "fee", "slip"].map(
          (k, i) => (
            <label key={k}>
              {t(
                k,
                [
                  "الحد الأدنى للنقاط",
                  "الحد الأدنى للحجم",
                  "أقصى فارق",
                  "العمولة",
                  "الانزلاق",
                ][i],
              )}
              <input
                type="number"
                step="any"
                defaultValue={plan[k]}
                onChange={(e) => set({ ...plan, [k]: +e.target.value })}
              />
            </label>
          ),
        )}
      </div>
      <button className="primary">{t("Save settings", "حفظ الإعدادات")}</button>{" "}
      {d.previous && (
        <button
          type="button"
          onClick={() => send("settings", { plan: d.previous })}
        >
          {t("Restore previous settings", "استعادة الإعدادات السابقة")}
        </button>
      )}{" "}
      <small>
        {t(
          "Locked with open positions or in live mode",
          "مقفل عند وجود مراكز مفتوحة أو في الوضع الحقيقي",
        )}
      </small>
    </form>
  );
}
function App() {
  const [profile, chooseProfile] = useState("pullback");
  const [chartOn, setChartOn] = useState(
    () => localStorage.meridianChart === "on",
  );
  const [visible, setVisible] = useState(!document.hidden);
  useEffect(() => {
    const change = () => setVisible(!document.hidden);
    document.addEventListener("visibilitychange", change);
    return () => document.removeEventListener("visibilitychange", change);
  }, []);
  const [ar, lang] = useState(localStorage.lang === "ar"),
    [d, set] = useState(),
    [err, error] = useState(""),
    [tab, go] = useState(0),
    [pair, select] = useState("BTCUSDT"),
    [study, setStudy] = useState(null),
    [reports, report] = useState([]),
    [view, show] = useState(0);
  const watch = useStockWatch(!!d);
  const t = (en, arabic) => (ar ? arabic : en);
  const label = (word) =>
    ar
      ? {
          running: "قيد التشغيل",
          paused: "متوقف مؤقتاً",
          stopped: "متوقف",
          emergency: "إيقاف طارئ",
          BUY: "شراء",
          SELL: "بيع",
          HOLD: "انتظار",
          "weak bullish": "صعود ضعيف",
          "strong bullish": "صعود قوي",
          bearish: "هبوط",
          sideways: "عرضي",
          "high volatility": "تقلب مرتفع",
          "low volatility": "تقلب منخفض",
          crash: "انهيار",
          abnormal: "غير طبيعي",
          "market data unavailable": "بيانات السوق غير متاحة",
          "exchange unverified": "تعذر التحقق من الحساب",
          "offline replay": "اختبار تاريخي",
          "day loss limit": "بلغت الخسارة الحد اليومي",
          "week loss limit": "بلغت الخسارة الحد الأسبوعي",
          "drawdown halt": "تم بلوغ حد التراجع",
          "loss cooldown": "فترة الانتظار بعد الخسائر",
          "stale holding": "أسعار المراكز قديمة",
        }[word] || word
      : word;
  useEffect(() => {
    document.documentElement.dir = ar ? "rtl" : "ltr";
    document.documentElement.lang = localStorage.lang = ar ? "ar" : "en";
  }, [ar]);
  async function refresh() {
    try {
      set(await api("state"));
    } catch (e) {
      if (e.message === "401") set(null);
      else error(t("Connection interrupted", "انقطع الاتصال"));
    }
  }
  useEffect(() => {
    refresh();
    const id = setInterval(() => {
      if (d) refresh();
    }, 4000);
    return () => clearInterval(id);
  }, [!!d]);
  useEffect(() => {
    if (tab === 2 && d)
      api("study")
        .then(setStudy)
        .catch(() => setStudy(null));
    if (tab === 2 && d)
      api("reports")
        .then(report)
        .catch(() => report([]));
  }, [tab, d?.job]);
  useEffect(() => {
    if (d?.practice?.symbol) select(d.practice.symbol);
  }, [d?.practice?.symbol]);
  async function send(action, fields = {}) {
    let confirm = [
      "start",
      "settings",
      "close",
      "close_all",
      "mode",
      "practice",
      "end_practice",
      "auto_5m",
      "profile",
      "hourly",
    ].includes(action);
    if (
      confirm &&
      !window.confirm(
        action === "profile"
          ? t(
              "Change the paused Testnet strategy to ",
              "تغيير الاستراتيجية التجريبية المتوقفة إلى ",
            ) +
              d.cloud_profiles[fields.profile] +
              "?"
          : action === "auto_5m" && fields.profile
            ? d.active_models[fields.profile] +
              " · " +
              (d.observer
                ? t("Preview signals only?", "معاينة الإشارات فقط؟")
                : t(
                    "Start this Testnet strategy on the saved pairs with a shared 1,000 USDT test budget and a maximum of 100 USDT per entry?",
                    "تشغيل هذه الاستراتيجية التجريبية على الأزواج المحفوظة بميزانية مشتركة قدرها ٢٠ USDT وبحد أقصى ٣ USDT لكل صفقة؟",
                  ))
            : action === "auto_5m"
              ? d.observer
                ? t(
                    "Preview 5m Spot signals without orders?",
                    "معاينة إشارات الخمس دقائق بدون أوامر؟",
                  )
                : t(
                    "Start continuous Testnet trading on 5m Spot signals? One position at a time, about 25 virtual USDT per buy. Positions stay open until a sell signal or protective exit. Hourly strategies will be suspended.",
                    "تشغيل تداول تجريبي مستمر بناءً على إشارات السوق الفوري كل خمس دقائق؟ مركز واحد بنحو ٢٥ USDT افتراضية حتى إشارة البيع أو أمر الحماية. سيتم تعليق استراتيجيات الساعة.",
                  )
              : action === "hourly"
                ? t(
                    "Switch back to hourly strategies and pause trading?",
                    "العودة إلى استراتيجيات الساعة وإيقاف التداول مؤقتاً؟",
                  )
                : action === "practice"
                  ? t(
                      "Start up to 3 Testnet buy attempts at about 25 virtual USDT each? This suspends the strategy, buys a liquid configured pair and attempts to sell after 60 seconds. It pauses when finished. These are execution tests, not profit signals.",
                      "بدء ثلاث محاولات شراء بحد أقصى بنحو ٢٥ USDT تجريبية لكل محاولة؟ سيتم تعليق الاستراتيجية ومحاولة البيع بعد ٦٠ ثانية والتوقف مؤقتاً عند الانتهاء.",
                    )
                  : action === "end_practice"
                    ? t(
                        "End the test and attempt to close the test position when running and verified?",
                        "إنهاء الاختبار ومحاولة إغلاق المركز عند التشغيل والتحقق؟",
                      )
                    : t("Confirm operation", "تأكيد العملية") +
                      " · " +
                      d.mode +
                      " / " +
                      action +
                      " " +
                      (fields.symbol || fields.mode || ""),
      )
    )
      return;
    try {
      await api("control", { action, confirm, ...fields });
      error("");
      await refresh();
    } catch {
      error(
        t(
          "Operation blocked. Check limits, credentials, positions and engine status.",
          "تعذر تنفيذ الطلب. تحقق من الحدود وبيانات الاتصال والمراكز وحالة المحرك.",
        ),
      );
    }
  }
  const language = (
    <button className="flat" onClick={() => lang(!ar)}>
      <Globe size={16} />
      {t("العربية", "English")}
    </button>
  );
  if (d === undefined && !err) return <div className="p-10">{logo}</div>;
  if (!d)
    return (
      <div className="login-bg min-h-screen grid place-items-center">
        <form
          className="box login space-y-6"
          onSubmit={async (e) => {
            e.preventDefault();
            try {
              await api("login", { password: e.target.password.value });
              error("");
              await refresh();
            } catch {
              error(
                t(
                  "Sign-in failed. Check your password or try again later.",
                  "تعذر الدخول. تحقق من كلمة المرور أو حاول لاحقاً.",
                ),
              );
            }
          }}
        >
          <div className="between">
            {logo}
            {language}
          </div>
          <div>
            <h1>{t("Spot trading desk", "منصة التداول الفوري")}</h1>
            <small>
              {t(
                "Sign in to manage your trading engine.",
                "سجّل الدخول لإدارة محرك التداول.",
              )}
            </small>
          </div>
          <label>
            {t("Password", "كلمة المرور")}
            <input
              type="password"
              autoComplete="current-password"
              name="password"
              required
            />
          </label>
          {err && <p className="bad">{err}</p>}
          <button className="primary w-full">
            {t("Sign in", "دخول")} <ArrowUpRight size={17} />
          </button>
        </form>
      </div>
    );
  const nav = [
    t("Overview", "نظرة عامة"),
    t("Portfolio", "المحفظة"),
    t("Research", "الأبحاث"),
    t("System", "النظام"),
    t("Settings", "الإعدادات"),
    t("Stock news", "أخبار الأسهم"),
  ];
  const current = d.scanner.find((x) => x.symbol === pair),
    empty = t("No records yet", "لا توجد بيانات بعد");
  const positions = Object.entries(d.positions);
  const entries = entrySummary(d);
  const markers = [
    ...d.closed,
    ...positions.map(([symbol, p]) => ({ ...p, symbol })),
  ]
    .filter((p) => p.symbol === pair)
    .flatMap((p) => [
      {
        time: p.opened,
        position: "belowBar",
        color: "#54e0ab",
        shape: "arrowUp",
      },
      ...(p.time
        ? [
            {
              time: p.time,
              position: "aboveBar",
              color: "#ff7885",
              shape: "arrowDown",
            },
          ]
        : []),
    ]);
  const pos = (
    <section className="box">
      <div className="between pad">
        <h2>
          {t("Open positions", "المراكز المفتوحة")} · {positions.length}/
          {d.plan.limits.slots}
        </h2>
        {!!positions.length && (
          <button className="danger" onClick={() => send("close_all")}>
            {t("Close all", "إغلاق الكل")}
          </button>
        )}
      </div>
      <Table
        empty={t(
          "No open positions. Available funds remain in USDT.",
          "لا توجد مراكز مفتوحة. الرصيد المتاح بالدولار الرقمي.",
        )}
        labels={[
          t("Pair", "الزوج"),
          t("Opened (UTC)", "وقت الفتح (UTC)"),
          t("Size", "الكمية"),
          t("Entry", "الدخول"),
          t("Mark", "السعر"),
          t("Stop", "الوقف"),
          t("Target", "الهدف"),
          t("Unrealized", "غير محقق"),
          "",
        ]}
        rows={positions.map(([s, p]) => [
          s,
          new Date(p.opened * 1000)
            .toISOString()
            .slice(0, 19)
            .replace("T", " "),
          fmt(p.qty, 8),
          fmt(p.entry, 6),
          fmt(p.mark, 6),
          fmt(p.stop, 6),
          fmt(p.target, 6),
          money(p.qty * (p.mark - p.basis)),
          <button onClick={() => send("close", { symbol: s })}>
            {t("Close", "إغلاق")}
          </button>,
        ])}
      />
    </section>
  );
  const cards = (items) => (
    <div className="grid4">
      {items.map(([name, value, sub], i) => (
        <div className="box pad" key={i}>
          <div className="between muted">
            {name}
            {React.createElement([Wallet, Activity, Radio, ShieldCheck][i], {
              size: 17,
            })}
          </div>
          <div className="num">{value}</div>
          <small>{sub}</small>
        </div>
      ))}
    </div>
  );
  return (
    <>
      <header>
        {logo}
        <nav>
          {[0, 5, 1, 2, 3, 4].map((i) => (
            <button
              key={i}
              className={tab === i ? "active" : ""}
              onClick={() => go(i)}
            >
              {React.createElement(
                [
                  LayoutDashboard,
                  Wallet,
                  FlaskConical,
                  Activity,
                  Settings2,
                  Newspaper,
                ][i],
                { size: 16 },
              )}
              {nav[i]}
            </button>
          ))}
        </nav>
        <div className="row">
          {language}
          <button
            className="flat"
            aria-label="Logout"
            onClick={async () => {
              await api("logout", {});
              set(null);
            }}
          >
            <LogOut size={17} />
          </button>
        </div>
      </header>
      <FillNotice key={d.mode} logs={d.logs} mode={d.mode} t={t} />
      <main className="space-y-4">
        {tab === 5 ? (
          <StockWatch
            watch={watch}
            session={d.stock_news}
            now={Date.now()}
            ar={ar}
            t={t}
          />
        ) : (
          <div className="between">
            <div>
              <div className="row">
                <h1>{nav[tab]}</h1>
                <span className={"tag " + (d.mode === "LIVE" ? "bad" : "good")}>
                  {d.mode}
                </span>
                {d.auto_5m && (
                  <span className="tag">
                    {d.active_model
                      ? d.active_models[d.active_model] +
                        " · " +
                        fmt(d.active_equity, 2) +
                        " USDT"
                      : t("5m signals", "إشارات ٥ دقائق")}
                  </span>
                )}
                <span className="muted">
                  {label(d.status)} ·{" "}
                  {d.feed
                    ? t("Feed online", "البيانات متصلة")
                    : t("Feed offline", "البيانات غير متصلة")}
                </span>
              </div>
              <small>
                {d.observer
                  ? t(
                      "Testnet observer · no trading credentials",
                      "مراقبة الشبكة التجريبية · لا توجد مفاتيح تداول",
                    )
                  : d.mode === "TESTNET" && !d.verified
                    ? t(
                        "Waiting for Testnet account verification",
                        "بانتظار التحقق من الحساب التجريبي",
                      )
                    : d.cloud && d.recovering
                      ? t(
                          "Waiting for a verified account and fresh 5m scan",
                          "بانتظار التحقق من الحساب ومسح حديث لخمس دقائق",
                        )
                      : d.practice
                        ? t(
                            "Testnet cycles · normal strategy suspended",
                            "دورات تجريبية · الاستراتيجية معلقة",
                          )
                        : label(d.reason) ||
                          t(
                            "Scanning for eligible entries",
                            "جارٍ فحص فرص الدخول",
                          )}
              </small>
            </div>
            <div className="row">
              {tab === 0 &&
                d.mode === "TESTNET" &&
                !d.cloud &&
                !d.practice &&
                d.auto_5m !== undefined && (
                  <>
                    {!d.active_models && (
                      <small>
                        {t(
                          "Restart Testnet to load the new strategies",
                          "أعد تشغيل الشبكة التجريبية لتحميل الاستراتيجيات الجديدة",
                        )}
                      </small>
                    )}
                    {!d.auto_5m && d.active_models && (
                      <select
                        aria-label={t(
                          "Testnet strategy",
                          "استراتيجية التداول التجريبي",
                        )}
                        style={{ width: "auto" }}
                        value={profile}
                        onChange={(e) => chooseProfile(e.target.value)}
                      >
                        <option value="">Momentum 5m · 25 USDT</option>
                        {Object.entries(d.active_models).map(([key, name]) => (
                          <option key={key} value={key}>
                            {name} · 1,000 USDT
                          </option>
                        ))}
                      </select>
                    )}
                    <button
                      className={d.auto_5m ? "" : "primary"}
                      disabled={
                        (!d.observer && !d.verified) ||
                        !!positions.length ||
                        !!d.orders.length ||
                        d.status === "emergency" ||
                        (!d.auto_5m &&
                          (!d.plan.pairs.length || !d.active_models))
                      }
                      onClick={() =>
                        d.auto_5m
                          ? send("hourly")
                          : send("auto_5m", profile ? { profile } : {})
                      }
                    >
                      <Radio size={15} />
                      {d.auto_5m
                        ? t("Return to hourly", "العودة للساعة")
                        : d.observer
                          ? t("Preview 5m signals", "معاينة إشارات ٥ دقائق")
                          : t("Start 5m auto", "بدء التداول كل ٥ دقائق")}
                    </button>
                  </>
                )}
              {tab === 0 && d.practice_available && !d.practice && (
                <button
                  disabled={
                    !d.verified ||
                    !!positions.length ||
                    !!d.orders.length ||
                    !["running", "paused"].includes(d.status) ||
                    !d.plan.pairs.length
                  }
                  onClick={() => send("practice")}
                >
                  <FlaskConical size={15} />
                  {t("60s Testnet cycles", "دورات تجريبية ٦٠ ثانية")}
                </button>
              )}
              {tab === 0 && d.mode !== "BACKTEST" && (
                <button
                  className="flat"
                  onClick={() =>
                    document
                      .getElementById("bot-activity")
                      ?.scrollIntoView({ block: "center" })
                  }
                >
                  <Activity size={15} />
                  {t("Bot activity", "نشاط الروبوت")}
                </button>
              )}
              {d.status === "running" || d.recovering ? (
                <button onClick={() => send("pause")}>
                  <Pause size={15} />
                  {t("Pause", "إيقاف مؤقت")}
                </button>
              ) : (
                <button
                  className="primary"
                  disabled={d.mode === "TESTNET" && !d.verified}
                  onClick={() =>
                    send(d.status === "paused" ? "resume" : "start")
                  }
                >
                  <Play size={15} />
                  {d.status === "paused"
                    ? t("Resume", "استئناف")
                    : t("Start", "تشغيل")}
                </button>
              )}
              <button onClick={() => send("stop")}>
                <Square size={14} />
                {t("Stop", "توقف")}
              </button>
              <button className="danger" onClick={() => send("emergency")}>
                <ShieldAlert size={16} />
                {t("Emergency stop", "إيقاف طارئ")}
              </button>
            </div>
          </div>
        )}
        {err && (
          <button className="danger" onClick={() => error("")}>
            {err} ×
          </button>
        )}
        {tab === 0 && (
          <>
            {cards([
              [t("Portfolio equity", "قيمة المحفظة"), fmt(d.equity), "USDT"],
              [
                t("Available USDT", "الرصيد المتاح"),
                fmt(d.cash),
                t("Unallocated cash", "السيولة المتاحة"),
              ],
              [
                t("Today’s P&L", "ربح اليوم"),
                money(d.periods.day),
                t("UTC day", "بتوقيت UTC"),
              ],
              [
                t("Market exposure", "التعرض للسوق"),
                d.equity == null ? "—" : pct(d.exposure),
                <div className="bar">
                  <i
                    style={{ width: pct(d.exposure / d.plan.limits.exposure) }}
                  />
                </div>,
              ],
            ])}
            <WatchStrip
              watch={watch}
              session={d.stock_news}
              now={Date.now()}
              t={t}
              open={() => go(5)}
            />
            {d.active_model === "news" && (
              <section className="box pad" data-testid="earnings">
                <div className="between">
                  <h2>
                    {t("US earnings signals", "إشارات نتائج الشركات الأمريكية")}{" "}
                    · 30 {t("stocks", "سهماً")}
                  </h2>
                  <span className="tag">
                    {d.stock_news?.action || "HOLD"} · Testnet
                  </span>
                </div>
                <p className="muted">
                  {d.stock_news?.error
                    ? t(
                        "News unavailable. New entries blocked.",
                        "البيانات غير متاحة. تم منع الشراء.",
                      )
                    : !d.stock_news?.ready
                      ? t(
                          "Checking SEC filings and completed sessions…",
                          "جارٍ التحقق من الإفصاحات والجلسات المكتملة…",
                        )
                      : t("Session review", "مراجعة الجلسة") +
                        " · " +
                        new Date(d.stock_news.ready * 1000)
                          .toISOString()
                          .slice(0, 16)
                          .replace("T", " ") +
                        " UTC · " +
                        t(
                          "Stock signals only. A positive balance of signals permits a technical crypto entry. A negative balance requests an exit.",
                          "إشارات الأسهم فقط. المحصلة الإيجابية تسمح بدخول فني للعملات الرقمية والسلبية تطلب الخروج.",
                        )}
                </p>
                {d.stock_news?.ready && !d.stock_news.events.length && (
                  <p>
                    {t(
                      "No qualifying filings this session. New entries blocked.",
                      "لا توجد إفصاحات مؤهلة في هذه الجلسة. تم منع الشراء.",
                    )}
                  </p>
                )}
                {d.stock_news?.events?.length > 0 && (
                  <Table
                    labels={[
                      t("Stock", "السهم"),
                      t("Signal", "الإشارة"),
                      t("Change", "التغير"),
                      t("vs SPY", "مقابل SPY"),
                      t("Volume", "الحجم"),
                    ]}
                    rows={d.stock_news.events.map((r) => [
                      <a href={r.url} target="_blank" rel="noreferrer">
                        {r.symbol} ↗
                      </a>,
                      r.action,
                      pct(r.change),
                      pct(r.excess),
                      fmt(r.volume_ratio, 2) + "×",
                    ])}
                  />
                )}
                {!!d.stock_news?.recent?.length && (
                  <details className="mt-3">
                    <summary className="cursor-pointer">
                      {t(
                        "Previous signals · expired",
                        "الإشارات السابقة · منتهية",
                      )}
                    </summary>
                    {d.stock_news.recent.map((r) => (
                      <p key={r.accession}>
                        <a href={r.url} target="_blank" rel="noreferrer">
                          {r.symbol} ↗
                        </a>{" "}
                        · {new Date(r.ready * 1000).toISOString().slice(0, 10)}{" "}
                        · {r.action} · {pct(r.excess)} vs SPY ·{" "}
                        {fmt(r.volume_ratio, 2)}×
                      </p>
                    ))}
                  </details>
                )}
              </section>
            )}
            {d.cloud && (
              <div className="between">
                <small>
                  {t(
                    "Select a pair to inspect its entry checks.",
                    "اختر زوجاً لعرض شروط الدخول.",
                  )}
                </small>
                <button
                  aria-expanded={chartOn}
                  onClick={() => {
                    localStorage.meridianChart = chartOn ? "off" : "on";
                    setChartOn(!chartOn);
                  }}
                >
                  <ChartNoAxesCombined size={16} />
                  {chartOn
                    ? t("Hide chart", "إخفاء الرسم")
                    : t("Show chart", "عرض الرسم")}{" "}
                  · {pair}
                </button>
              </div>
            )}
            <div
              className={
                d.cloud && (!chartOn || !visible) ? "scanner-only" : "split"
              }
            >
              {d.cloud && (!chartOn || !visible) ? null : !d.chart_stream ? (
                <section className="box pad muted">
                  {t(
                    "Restart the dashboard server to enable streaming charts.",
                    "أعد تشغيل خادم اللوحة لتفعيل بث الشموع.",
                  )}
                </section>
              ) : (
                <MarketChart
                  symbol={pair}
                  mode={d.mode}
                  auto={d.auto_5m}
                  sources={d.practice ? ["testnet"] : d.chart_sources}
                  markers={markers}
                  regime={label(current?.regime)}
                  t={t}
                  fmt={fmt}
                />
              )}
              {d.practice ? (
                <Practice {...{ d, t, send, fmt }} />
              ) : (
                <section className="box">
                  <div className="between pad">
                    <h2>
                      {d.auto_5m
                        ? t(
                            "Spot signals · 5m",
                            "إشارات السوق الفوري · ٥ دقائق",
                          )
                        : t("Market scanner", "ماسح السوق")}{" "}
                      {d.mode === "TESTNET" && (
                        <span className="tag">Testnet</span>
                      )}
                    </h2>
                    <span className="tag">
                      {d.scanner.length} / {d.eligible}
                    </span>
                  </div>
                  <div className="max-h-[306px] overflow-auto">
                    <Table
                      empty={empty}
                      labels={[
                        t("Pair", "الزوج"),
                        t("Signal", "الإشارة"),
                        t("Score", "النقاط"),
                        d.auto_5m
                          ? t("Testnet spread", "فارق التجريبي")
                          : t("Spread", "الفارق"),
                      ]}
                      rows={d.scanner.map((x) => [
                        <button
                          className={pair === x.symbol ? "good" : "flat"}
                          onClick={() => select(x.symbol)}
                        >
                          {x.symbol}
                        </button>,
                        <span
                          title={x.why}
                          className={
                            "tag " +
                            (x.action === "BUY"
                              ? "good"
                              : x.action === "SELL"
                                ? "bad"
                                : "")
                          }
                        >
                          {label(x.action)}
                        </span>,
                        fmt(x.score, 2),
                        x.spread == null ? "—" : fmt(x.spread * 100, 3) + "%",
                      ])}
                    />
                  </div>
                  {d.auto_5m ? (
                    <div className="px-5 py-3 muted">
                      <p>
                        {entries.buys} BUY · {entries.sells} SELL ·{" "}
                        {entries.count - entries.buys - entries.sells} HOLD
                      </p>
                      <p>
                        {t("Next 5m close", "الإغلاق التالي")}{" "}
                        <bdi>{entries.window}</bdi> ·{" "}
                        {d.cloud
                          ? t("Up to 5 positions", "حتى ٥ مراكز")
                          : t("One position", "مركز واحد")}{" "}
                        · {d.active_model ? "≤" : "~"}
                        {d.auto_amount} USDT
                      </p>
                    </div>
                  ) : (
                    d.mode !== "BACKTEST" && (
                      <div className="px-5 py-3 muted">
                        <p>
                          {entries.count
                            ? t(
                                `${entries.buys} BUY signals across ${entries.count} fresh scans`,
                                `${entries.buys} إشارة شراء من ${entries.count} فحوص حديثة`,
                              )
                            : t(
                                "Waiting for fresh scans",
                                "بانتظار نتائج فحص حديثة",
                              )}
                          {" · "}
                          {t(
                            "Score alone cannot trigger a trade.",
                            "النقاط وحدها لا تكفي للشراء.",
                          )}
                        </p>
                        <p>
                          {entries.inWindow
                            ? t("Current entry window", "فترة الدخول الحالية")
                            : t(
                                "Next entry window",
                                "فترة الدخول التالية",
                              )}{" "}
                          <bdi>{entries.window}</bdi>
                        </p>
                      </div>
                    )
                  )}
                </section>
              )}
            </div>
            {d.mode !== "BACKTEST" && (
              <ActivityPanel {...{ d, current, t, fmt, label }} />
            )}
            {current && (
              <details className="box pad">
                <summary className="cursor-pointer">
                  {pair} · {t("Decision details", "تفاصيل القرار")}
                </summary>
                {current.signals.map((x) => (
                  <p key={x.strategy} className="mt-3">
                    <b>{x.strategy}</b> · {x.why}
                    {d.active_model ? (
                      <>
                        {" "}
                        · {x.regime} · {t("Spot volume", "حجم السوق الفوري")}{" "}
                        {fmt(x.spot_volume, 0)} USDT{" "}
                        {x.source && " · " + d.active_models[x.source]}
                      </>
                    ) : d.auto_5m ? (
                      <>
                        {" "}
                        · EMA9 {fmt(x.ema9, 8)} · EMA21 {fmt(x.ema21, 8)} · RSI{" "}
                        {fmt(x.rsi)} · {t("Volume", "الحجم")}{" "}
                        {fmt(x.volume_ratio)}×
                      </>
                    ) : (
                      <>
                        {" "}
                        · R/R {fmt(x.rr)} · {t("Cost", "التكلفة")}{" "}
                        {fmt(x.cost, 6)}
                      </>
                    )}
                  </p>
                ))}
              </details>
            )}
            {pos}
          </>
        )}
        {tab === 1 && (
          <>
            {cards([
              [t("Realized P&L", "الربح المحقق"), money(d.realized), "USDT"],
              [t("Week", "الأسبوع"), money(d.periods.week), "USDT"],
              [t("Month", "الشهر"), money(d.periods.month), "USDT"],
              [t("Fees", "العمولات"), fmt(d.fees, 4), "USDT"],
            ])}
            <section className="box">
              <div className="row pad">
                {[
                  t("Equity · USDT", "الرصيد"),
                  t("Drawdown · %", "التراجع"),
                ].map((n, i) => (
                  <button
                    key={i}
                    onClick={() => show(i)}
                    className={view === i ? "primary" : ""}
                  >
                    {n}
                  </button>
                ))}
              </div>
              <Chart curve={d.curve} drawdown={!!view} />
              <div className="between pad muted">
                <span>
                  {t("Current drawdown", "التراجع الحالي")} {pct(d.drawdown)}
                </span>
                <span>
                  {t("Unrealized", "غير محقق")}{" "}
                  {money(
                    positions.reduce(
                      (acc, [, p]) => acc + p.qty * (p.mark - p.basis),
                      0,
                    ),
                  )}{" "}
                  USDT
                </span>
              </div>
            </section>
            {pos}
            <section className="box">
              <h2 className="pad">
                {t("Active exchange orders", "الأوامر النشطة")}
              </h2>
              <Table
                empty={empty}
                labels={[
                  t("Symbol", "الزوج"),
                  t("Side", "الاتجاه"),
                  t("Type", "النوع"),
                  t("Quantity", "الكمية"),
                  t("Price", "السعر"),
                  t("Status", "الحالة"),
                ]}
                rows={d.orders.map((o) => [
                  o.symbol,
                  o.side,
                  o.type,
                  o.origQty,
                  o.price,
                  o.status,
                ])}
              />
            </section>
            <section className="box">
              <h2 className="pad">{t("Closed trades", "الصفقات المغلقة")}</h2>
              <Table
                empty={empty}
                labels={[
                  "UTC",
                  t("Symbol", "الزوج"),
                  t("Strategy", "الاستراتيجية"),
                  t("Entry", "الدخول"),
                  t("Exit", "الخروج"),
                  t("Net", "الصافي"),
                  t("Reason", "السبب"),
                ]}
                rows={d.closed
                  .slice()
                  .reverse()
                  .map((p) => [
                    new Date(p.time * 1000).toISOString().slice(0, 16),
                    p.symbol,
                    p.strategy,
                    fmt(p.entry, 6),
                    fmt(p.exit, 6),
                    money(p.net),
                    p.reason,
                  ])}
              />
            </section>
          </>
        )}
        {tab === 2 && (
          <>
            {d.cloud_profiles && (
              <section className="box">
                <div className="pad space-y-2">
                  <h2>
                    {t(
                      "56-pair comparison · 1,000 USDT per strategy",
                      "مقارنة ٥٦ زوجاً · ١٠٠٠ USDT لكل استراتيجية",
                    )}
                  </h2>
                  <p>
                    {t(
                      "September–November 2026 · Spot replay with fees, spread and slippage. All five lost money and suspended entries. Suspension dates differ.",
                      "سبتمبر إلى نوفمبر ٢٠٢٦ · محاكاة تشمل الرسوم والفارق والانزلاق. خسرت كل الاستراتيجيات وتوقفت عن الدخول في تواريخ مختلفة.",
                    )}
                  </p>
                  <small>
                    {t(
                      "Historical simulation across 56 pairs. The cloud scanner uses 8 pairs. Higher costs include a one-bar delay.",
                      "محاكاة تاريخية على ٥٦ زوجاً، والفحص السحابي على ٨ أزواج. سيناريو التكاليف الأعلى يشمل تأخير شمعة.",
                    )}
                  </small>
                </div>
                <Table
                  empty={empty}
                  labels={[
                    t("Strategy", "الاستراتيجية"),
                    t("Trades", "الصفقات"),
                    t("Net USDT", "الصافي"),
                    t("Higher costs", "تكاليف أعلى"),
                    t("Fees", "رسوم"),
                    t("Win %", "الفوز %"),
                    t("Drawdown %", "التراجع %"),
                    t("Suspended", "التوقف"),
                  ]}
                  rows={benchmark.map((r) => [
                    d.cloud_profiles[r.key],
                    r.trades,
                    money(r.net),
                    money(r.stress),
                    fmt(r.fees),
                    fmt(r.win),
                    fmt(r.drawdown),
                    r.halt,
                  ])}
                />
              </section>
            )}
            {study && (
              <section className="box">
                <div className="pad space-y-2">
                  <h2>
                    {t(
                      "Out-of-sample results · January–November 2026",
                      "نتائج خارج العينة · يناير إلى نوفمبر ٢٠٢٦",
                    )}
                  </h2>
                  <p>
                    {study.leader} ·{" "}
                    {t("Shared 10,000 USDT balance", "رصيد مشترك ١٠٬٠٠٠ USDT")}{" "}
                    {money(study.basket.base.net_profit)} ·{" "}
                    {t("Higher costs", "تكاليف أعلى")}{" "}
                    {money(study.basket.stress.net_profit)} ·{" "}
                    {t("Max drawdown", "أقصى تراجع")}{" "}
                    {pct(study.basket.base.max_drawdown)}
                  </p>
                  <p className="muted">
                    {t(
                      "Below are averages across eight separate 10,000 USDT accounts. No strategy proved consistently profitable.",
                      "يعرض الجدول متوسط ثمانية حسابات منفصلة بقيمة ١٠٬٠٠٠ USDT لكل حساب. لم تثبت أي استراتيجية ربحية مستمرة.",
                    )}
                  </p>
                </div>
                <Table
                  empty={empty}
                  labels={[
                    t("Strategy", "الاستراتيجية"),
                    t("Mean net", "متوسط الصافي"),
                    t("Higher costs", "تكاليف أعلى"),
                    t("Positive pairs", "الأزواج الرابحة"),
                    t("Trades", "الصفقات"),
                  ]}
                  rows={study.rows.map((r) => [
                    r.strategy,
                    money(r.mean),
                    money(r.stress),
                    r.positive + "/8",
                    r.trades,
                  ])}
                />
              </section>
            )}
            <section className="box">
              <h2 className="pad">
                {t(
                  "Recent strategy results · last 100 trades",
                  "نتائج آخر ١٠٠ صفقة لكل استراتيجية",
                )}
              </h2>
              <Table
                empty={empty}
                labels={[
                  t("Strategy", "الاستراتيجية"),
                  t("Trades", "الصفقات"),
                  t("P&L", "الربح والخسارة"),
                  t("Win %", "نسبة الفوز"),
                  t("EV", "التوقع"),
                  t("Sharpe", "شارب"),
                  t("Fees", "العمولات"),
                  t("State", "الحالة"),
                ]}
                rows={Object.entries(d.performance).map(([n, p]) => [
                  n,
                  p.trades,
                  money(p.profit),
                  pct(p.win_rate),
                  fmt(p.expectancy),
                  fmt(p.trade_sharpe),
                  fmt(p.fees),
                  p.suspended ? t("Suspended", "معلّق") : t("Active", "نشط"),
                ])}
              />
            </section>
            <div className="between">
              <h2>
                {t(
                  "Walk-forward tests · net USDT per fold",
                  "اختبارات متتابعة · صافي كل فترة",
                )}
              </h2>
              {d.mode === "BACKTEST" && (
                <div className="row">
                  <select value={pair} onChange={(e) => select(e.target.value)}>
                    {[
                      ...new Set([pair, "BTCUSDT", "ETHUSDT", ...d.plan.pairs]),
                    ].map((s) => (
                      <option key={s}>{s}</option>
                    ))}
                  </select>
                  <button
                    disabled={d.job}
                    onClick={() => send("run", { symbol: pair })}
                  >
                    {d.job
                      ? t("Running", "جارٍ التنفيذ")
                      : t("Run backtest", "اختبار تاريخي")}
                  </button>
                </div>
              )}
            </div>
            {!reports.length && (
              <small>
                {t(
                  "Run a replay to see fold results.",
                  "شغّل الاختبار التاريخي لعرض النتائج.",
                )}
              </small>
            )}
            {reports.map((r, i) => (
              <section key={i} className="box">
                <h2 className="pad">
                  {r.symbol} · {r.source.map((x) => x.slice(0, 10)).join(" — ")}
                </h2>
                <Table
                  empty={empty}
                  labels={[
                    t("Strategy", "الاستراتيجية"),
                    ...r.folds.map((f) => f.start.slice(0, 10)),
                  ]}
                  rows={[
                    ...Object.keys(r.folds[0].results).map((n) => [
                      n,
                      ...r.folds.map((f) => money(f.results[n].net_profit)),
                    ]),
                    ...["BTC", "ETH", "cash"].map((n) => [
                      n,
                      ...r.folds.map((f) => money(f.benchmarks[n])),
                    ]),
                  ]}
                />
              </section>
            ))}
          </>
        )}
        {tab === 3 && (
          <>
            <section className="box pad space-y-4">
              <div className="between">
                <h2>{t("Operating mode", "وضع التشغيل")}</h2>
                <select
                  value={d.mode}
                  disabled={d.cloud}
                  onChange={(e) => send("mode", { mode: e.target.value })}
                >
                  {["TESTNET", "PAPER", "BACKTEST"].map((m) => (
                    <option key={m} disabled={m === "LIVE"}>
                      {m}
                    </option>
                  ))}
                </select>
              </div>
              <small>
                {t(
                  "Stop with no open positions to switch. Live trading is disabled.",
                  "أوقف المحرك وأغلق المراكز قبل التبديل. التداول الحقيقي معطل.",
                )}
              </small>
              <p dir="ltr">
                CPU {d.cpu}% · RAM {d.memory}% · {t("Heartbeat", "النبض")}{" "}
                {new Date(d.heartbeat * 1000).toLocaleTimeString()}
              </p>
            </section>
            <section className="box">
              <h2 className="pad">{t("Activity log", "سجل النشاط")}</h2>
              <Table
                empty={empty}
                labels={["UTC", t("Event", "الحدث")]}
                rows={d.logs
                  .slice()
                  .reverse()
                  .map((l) => [
                    new Date(l.time * 1000).toISOString(),
                    l.message,
                  ])}
              />
            </section>
          </>
        )}
        {tab === 4 &&
          (d.cloud ? (
            <section className="box pad space-y-4">
              <h2>
                {t(
                  "Cloud Testnet · strategy",
                  "الشبكة التجريبية السحابية · الاستراتيجية",
                )}
              </h2>
              <p>
                {t(
                  "5m scans · 1,000 virtual USDT after reconciliation · five positions maximum · up to 100 USDT each.",
                  "مسح كل ٥ دقائق · ١٠٠٠ USDT افتراضية بعد المطابقة · حتى خمسة مراكز بحد أقصى ١٠٠ لكل مركز.",
                )}
              </p>
              {d.cloud_profiles && (
                <>
                  <select
                    aria-label={t(
                      "Testnet strategy",
                      "استراتيجية التداول التجريبي",
                    )}
                    value={d.active_model}
                    disabled={
                      d.status !== "paused" ||
                      d.recovering ||
                      positions.length > 0 ||
                      d.orders.length > 0 ||
                      (!d.observer && !d.verified)
                    }
                    onChange={(e) =>
                      send("profile", { profile: e.target.value })
                    }
                  >
                    {Object.entries(d.cloud_profiles).map(([k, v]) => (
                      <option key={k} value={k}>
                        {v}
                      </option>
                    ))}
                  </select>
                  <small>
                    {t(
                      "Switch while paused with no open positions or orders. Wait for a fresh scan before resuming.",
                      "غيّر الاستراتيجية عند التوقف دون مراكز أو أوامر مفتوحة. انتظر فحصاً جديداً قبل الاستئناف.",
                    )}
                  </small>
                </>
              )}
              <p dir="ltr">{d.plan.pairs.join(" · ")}</p>
              <p className="muted">
                {t(
                  "Pause, stop and emergency stop persist across server restarts.",
                  "يستمر الإيقاف المؤقت والإيقاف وإيقاف الطوارئ بعد إعادة تشغيل الخادم.",
                )}
              </p>
            </section>
          ) : (
            <Settings key={d.version} t={t} d={d} send={send} />
          ))}
      </main>
    </>
  );
}
createRoot(document.getElementById("root")).render(<App />);
