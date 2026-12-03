import os, time, datetime as dt
import numpy as np
import pandas as pd, requests, yfinance as yf

ST_PERIOD, ST_MULT = 10, 3.0   # Supertrend settings
ADX_LEN, ADX_MIN = 14, 20      # ADX length and threshold
FORCE_TEST = False             # set True once to test Telegram, then set back to False

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
last_seen = None               # last candle already checked


def rma(s, n):
    return s.ewm(alpha=1/n, adjust=False).mean()


def true_range(df):
    h, l, c = df["High"], df["Low"], df["Close"]
    return pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)


def supertrend(df, period=ST_PERIOD, mult=ST_MULT):
    atr = rma(true_range(df), period)
    hl2 = (df["High"] + df["Low"]) / 2
    ub, lb = (hl2 + mult * atr).values, (hl2 - mult * atr).values
    cl = df["Close"].values
    fub, flb, d = ub.copy(), lb.copy(), [1] * len(cl)
    for i in range(1, len(cl)):
        fub[i] = ub[i] if (ub[i] < fub[i-1] or cl[i-1] > fub[i-1]) else fub[i-1]
        flb[i] = lb[i] if (lb[i] > flb[i-1] or cl[i-1] < flb[i-1]) else flb[i-1]
        if d[i-1] == -1 and cl[i] > fub[i-1]:
            d[i] = 1
        elif d[i-1] == 1 and cl[i] < flb[i-1]:
            d[i] = -1
        else:
            d[i] = d[i-1]
    return pd.Series(d, index=df.index)   # 1 = green, -1 = red


def adx(df, n=ADX_LEN):
    up = df["High"].diff().fillna(0)
    down = (-df["Low"].diff()).fillna(0)
    plus_dm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=df.index)
    atr = rma(true_range(df), n)
    plus_di = 100 * rma(plus_dm, n) / atr
    minus_di = 100 * rma(minus_dm, n) / atr
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di)
    return rma(dx.fillna(0), n)


def send(text):
    requests.post(
        f"https://api.telegram.org/bot{os.environ['TG_TOKEN']}/sendMessage",
        data={"chat_id": os.environ["TG_CHAT_ID"], "text": text},
        timeout=20,
    )


def check():
    global last_seen
    df = yf.download("^NSEI", period="5d", interval="5m", progress=False, auto_adjust=False)
    if df.empty:
        print("No data returned")
        return
    df.columns = df.columns.get_level_values(0)
    df.index = df.index.tz_convert("Asia/Kolkata")
    df["dir"] = supertrend(df)
    df["adx"] = adx(df)

    now = dt.datetime.now(IST)
    closed = df[df.index + pd.Timedelta(minutes=5) <= now]   # fully closed candles only
    last = closed.iloc[-1]
    end = closed.index[-1] + pd.Timedelta(minutes=5)
    print(f"Now {now:%H:%M} | Candle ending {end:%H:%M} | Open {last['Open']:.2f} Close {last['Close']:.2f} | Supertrend {'GREEN' if last['dir']==1 else 'RED'} | ADX {last['adx']:.1f}")

    if end == last_seen:        # this candle was already checked
        return
    last_seen = end

    if (now - end) < pd.Timedelta(minutes=10) and last["adx"] > ADX_MIN:
        msg = None
        if last["dir"] == 1 and last["Close"] < last["Open"]:
            msg = "NIFTY 5m: RED candle in GREEN Supertrend"
        elif last["dir"] == -1 and last["Close"] > last["Open"]:
            msg = "NIFTY 5m: GREEN candle in RED Supertrend"
        if msg:
            send(f"{msg}\nADX {last['adx']:.1f}\nCandle ending {end:%H:%M}  Close {last['Close']:.2f}")


if FORCE_TEST:
    send("Test alert from GitHub Actions")
    raise SystemExit

send("NIFTY monitor started")

while True:
    now = dt.datetime.now(IST)
    if now.hour * 60 + now.minute >= 15 * 60 + 30:   # stop at 15:30 IST
        break
    try:
        check()
    except Exception as e:
        print("Error:", e)
    time.sleep(300 - (time.time() % 300) + 20)   # wake 20 sec after each 5-min mark
