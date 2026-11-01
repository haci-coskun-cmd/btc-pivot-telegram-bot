
import os
import json
import requests
from datetime import datetime, timezone, timedelta

BASE_URL = "https://api.exchange.coinbase.com"
PRODUCT = "BTC-USD"
GRANULARITY = 900
CANDLE_LIMIT = 300
STATE_FILE = "bot_state.json"
TIMEOUT = 20

HEADERS = {
    "User-Agent": "BTC-Pivot-Telegram-Bot/3.0"
}


def get_candles():
    end = datetime.now(timezone.utc)
    start = end - timedelta(seconds=GRANULARITY * CANDLE_LIMIT)

    response = requests.get(
        f"{BASE_URL}/products/{PRODUCT}/candles",
        params={
            "granularity": GRANULARITY,
            "start": start.isoformat(),
            "end": end.isoformat()
        },
        headers=HEADERS,
        timeout=TIMEOUT
    )

    response.raise_for_status()

    rows = sorted(response.json(), key=lambda x: x[0])

    now_ts = int(datetime.now(timezone.utc).timestamp())

    closed = [
        row for row in rows
        if row[0] + GRANULARITY <= now_ts
    ]

    if len(closed) < 2:
        raise RuntimeError("Onvoldoende gesloten candles.")

    return closed


def get_daily_pivots():
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=7)

    response = requests.get(
        f"{BASE_URL}/products/{PRODUCT}/candles",
        params={
            "granularity": 86400,
            "start": start.isoformat(),
            "end": end.isoformat()
        },
        headers=HEADERS,
        timeout=TIMEOUT
    )

    response.raise_for_status()

    rows = sorted(response.json(), key=lambda x: x[0])

    today = end.date()
    pivots = {}

    for row in rows:
        day = datetime.fromtimestamp(
            row[0], timezone.utc
        ).date()

        if day >= today:
            continue

        low = float(row[1])
        high = float(row[2])
        close = float(row[4])

        pivots[day] = (high + low + close) / 3

    if not pivots:
        raise RuntimeError("Geen dagelijkse Pivot gevonden.")

    return pivots


def load_state():
    if not os.path.exists(STATE_FILE):
        return None

    try:
        with open(STATE_FILE, "r") as file:
            return json.load(file)
    except (json.JSONDecodeError, OSError):
        return None


def save_state(timestamp):
    with open(STATE_FILE, "w") as file:
        json.dump({
            "last_processed_candle": int(timestamp)
        }, file)


def send_telegram(message):
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")

    if not token or not chat_id:
        raise RuntimeError("Telegram Secrets ontbreken.")

    response = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={
            "chat_id": chat_id,
            "text": message
        },
        timeout=TIMEOUT
    )

    response.raise_for_status()

    result = response.json()

    if not result.get("ok"):
        raise RuntimeError("Telegram heeft bericht niet bevestigd.")


def check_signal(previous_close, current_close, pivot):

    # LONG: opwaartse Pivot-kruising
    if previous_close <= pivot and current_close > pivot:
        return "LONG"

    # SHORT: neerwaartse Pivot-kruising
    if previous_close >= pivot and current_close < pivot:
        return "SHORT"

    return None


def main():
    print("BTC PIVOT BOT 3.0")
    print("Coinbase BTC-USD")
    print("15 minuten")
    print("Strategie: ALLEEN PIVOT")

    candles = get_candles()
    pivots = get_daily_pivots()

    state = load_state()

    latest_timestamp = candles[-1][0]

    # Eerste start: alleen beginpositie opslaan.
    if state is None:
        save_state(latest_timestamp)
        print("Beginpositie opgeslagen.")
        print("Wachten op nieuwe candles.")
        return

    last_processed = int(
        state.get("last_processed_candle", 0)
    )

    new_indices = [
        i for i, candle in enumerate(candles)
        if candle[0] > last_processed
    ]

    print("Nieuwe candles:", len(new_indices))

    if not new_indices:
        print("Geen nieuwe candles.")
        return

    processed_timestamp = last_processed

    for i in new_indices:

        candle_timestamp = candles[i][0]

        candle_time = datetime.fromtimestamp(
            candle_timestamp,
            timezone.utc
        )

        # Zonder vorige candle geen kruising vaststellen.
        if i == 0:
            processed_timestamp = candle_timestamp
            print("Vorige candle niet beschikbaar.")
            continue

        previous_close = float(candles[i - 1][4])
        current_close = float(candles[i][4])

        candle_day = candle_time.date()
        previous_day = candle_day - timedelta(days=1)

        if previous_day not in pivots:
            raise RuntimeError(
                f"Pivot ontbreekt voor {candle_day}"
            )

        pivot = pivots[previous_day]

        signal = check_signal(
            previous_close,
            current_close,
            pivot
        )

        formatted_time = candle_time.strftime(
            "%Y-%m-%d %H:%M UTC"
        )

        print(
            f"{formatted_time} | "
            f"BTC: ${current_close:,.2f} | "
            f"Pivot: ${pivot:,.2f} | "
            f"Signaal: {signal or 'Geen'}"
        )

        if signal:

            emoji = "🟢" if signal == "LONG" else "🔴"

            message = (
                f"{emoji} BTC {signal}-SIGNAAL\n\n"
                f"Markt: BTC/USD Coinbase\n"
                f"Tijdframe: 15 minuten\n"
                f"Candle: {formatted_time}\n\n"
                f"Sluitprijs: ${current_close:,.2f}\n"
                f"Dagelijkse Pivot: ${pivot:,.2f}\n\n"
                f"Voorwaarde: Pivot-kruising.\n"
                f"Geen SMA200-filter.\n\n"
                f"Dit is een signaal, geen financieel advies."
            )

            send_telegram(message)

            print("Telegram verstuurd:", signal)

        processed_timestamp = candle_timestamp

    save_state(processed_timestamp)

    print("Bot succesvol uitgevoerd.")
    print("Laatste verwerkte candle:", processed_timestamp)


if __name__ == "__main__":
    main()
