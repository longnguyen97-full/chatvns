from __future__ import annotations

import csv
import math
import re
from dataclasses import dataclass

from app.config import RAW_DIR


TECHNICAL_QUERY_PATTERN = re.compile(
    r"\b(ptkt|kỹ thuật|ky thuat|rsi|macd|bollinger|ma\d*|sma|ema|"
    r"đường trung bình|duong trung binh|hỗ trợ|ho tro|kháng cự|khang cu|"
    r"xu hướng|xu huong|chỉ báo|chi bao)\b",
    flags=re.IGNORECASE,
)


@dataclass(frozen=True)
class OHLCVRow:
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: float


def is_technical_query(question: str) -> bool:
    return bool(TECHNICAL_QUERY_PATTERN.search(question))


def parse_number(value: str) -> float | None:
    cleaned = re.sub(r"[^\d,.\-]", "", value or "")
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", "")
    try:
        return float(cleaned)
    except ValueError:
        return None


def normalize_header(header: str) -> str:
    lowered = header.strip().lower()
    mapping = {
        "ngày": "date",
        "date": "date",
        "time": "date",
        "open": "open",
        "mở cửa": "open",
        "reference_price": "open",
        "high": "high",
        "cao nhất": "high",
        "day_high": "high",
        "low": "low",
        "thấp nhất": "low",
        "day_low": "low",
        "close": "close",
        "đóng cửa": "close",
        "giá": "close",
        "price": "close",
        "volume": "volume",
        "kl": "volume",
        "klgd": "volume",
    }
    return mapping.get(lowered, lowered)


def load_ohlcv_rows(ticker: str) -> list[OHLCVRow]:
    rows: list[OHLCVRow] = []
    csv_dir = RAW_DIR / "csv" / ticker.upper()
    if not csv_dir.exists():
        return rows

    for path in csv_dir.glob("*.csv"):
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames:
                continue
            field_map = {field: normalize_header(field) for field in reader.fieldnames}
            normalized_fields = set(field_map.values())
            required = {"date", "open", "high", "low", "close", "volume"}
            if not required.issubset(normalized_fields):
                continue

            for row in reader:
                normalized = {field_map[key]: value for key, value in row.items() if key in field_map}
                parsed = {
                    key: parse_number(normalized.get(key, ""))
                    for key in ["open", "high", "low", "close", "volume"]
                }
                if any(value is None for value in parsed.values()):
                    continue
                rows.append(
                    OHLCVRow(
                        date=str(normalized.get("date", "")),
                        open=float(parsed["open"] or 0),
                        high=float(parsed["high"] or 0),
                        low=float(parsed["low"] or 0),
                        close=float(parsed["close"] or 0),
                        volume=float(parsed["volume"] or 0),
                    )
                )
    rows.sort(key=lambda r: r.date)
    return rows


def simple_moving_average(values: list[float], window: int) -> float | None:
    if len(values) < window:
        return None
    return sum(values[-window:]) / window


def rsi(values: list[float], window: int = 14) -> float | None:
    if len(values) <= window:
        return None
    gains: list[float] = []
    losses: list[float] = []
    for previous, current in zip(values[-window - 1 : -1], values[-window:]):
        delta = current - previous
        gains.append(max(delta, 0))
        losses.append(max(-delta, 0))
    avg_gain = sum(gains) / window
    avg_loss = sum(losses) / window
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def exponential_moving_average(values: list[float], window: int) -> list[float]:
    if not values:
        return []
    alpha = 2 / (window + 1)
    ema_values = [values[0]]
    for value in values[1:]:
        ema_values.append(alpha * value + (1 - alpha) * ema_values[-1])
    return ema_values


def macd(values: list[float]) -> tuple[float, float, float] | None:
    if len(values) < 26:
        return None
    ema12 = exponential_moving_average(values, 12)
    ema26 = exponential_moving_average(values, 26)
    macd_series = [short - long for short, long in zip(ema12, ema26)]
    signal_series = exponential_moving_average(macd_series, 9)
    macd_line = macd_series[-1]
    signal_line = signal_series[-1]
    histogram = macd_line - signal_line
    return macd_line, signal_line, histogram


def bollinger(values: list[float], window: int = 20) -> tuple[float, float, float] | None:
    if len(values) < window:
        return None
    recent = values[-window:]
    middle = sum(recent) / window
    variance = sum((value - middle) ** 2 for value in recent) / window
    std = math.sqrt(variance)
    return middle - 2 * std, middle, middle + 2 * std


def latest_snapshot_context(ticker: str) -> str:
    path = RAW_DIR / "csv" / ticker.upper() / "stock_overview_timeseries.csv"
    if not path.exists():
        return ""
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        return ""
    row = rows[-1]
    fields = [
        "date",
        "price",
        "change",
        "change_percent",
        "volume",
        "day_high",
        "day_low",
        "reference_price",
        "foreign_buy_volume",
        "foreign_sell_volume",
        "bid_1_price",
        "offer_1_price",
    ]
    lines = [f"{field}: {row.get(field, '')}" for field in fields if row.get(field)]
    return "\n".join(lines)


def build_technical_context(ticker: str | None) -> str:
    if not ticker:
        return ""

    ticker = ticker.upper()
    rows = load_ohlcv_rows(ticker)
    snapshot = latest_snapshot_context(ticker)
    lines = [f"Dữ liệu phân tích kỹ thuật cho {ticker}:"]

    if snapshot:
        lines.append("Snapshot phiên gần nhất:")
        lines.append(snapshot)

    if not rows:
        lines.append(
            "Không tìm thấy chuỗi nến lịch sử đầy đủ để tính chỉ báo kỹ thuật."
        )
        return "\n".join(lines)

    closes = [row.close for row in rows]
    latest = rows[-1]
    lines.append(f"Phiên gần nhất ({latest.date}): Mở={latest.open}, Cao={latest.high}, Thấp={latest.low}, Đóng={latest.close}, KL={latest.volume:,.0f}")

    for window in [20, 50, 200]:
        value = simple_moving_average(closes, window)
        if value is not None:
            lines.append(f"Đường trung bình SMA({window}): {value:.2f}")

    rsi14 = rsi(closes)
    if rsi14 is not None:
        status = "Quá mua (>70)" if rsi14 >= 70 else "Quá bán (<30)" if rsi14 <= 30 else "Trung tính (30-70)"
        lines.append(f"Chỉ số RSI(14): {rsi14:.2f} ({status})")

    macd_values = macd(closes)
    if macd_values is not None:
        macd_line, signal_line, histogram = macd_values
        macd_status = "Cắt lên tín hiệu (Tích cực)" if histogram > 0 else "Cắt xuống tín hiệu (Tiêu cực)"
        lines.append(
            f"Chỉ báo MACD: Đường MACD={macd_line:.2f}, Tín hiệu={signal_line:.2f}, Histogram={histogram:.2f} ({macd_status})"
        )

    bands = bollinger(closes)
    if bands is not None:
        lower, middle, upper = bands
        lines.append(f"Dải Bollinger Bands(20,2): Dưới={lower:.2f}, Giữa={middle:.2f}, Trên={upper:.2f}")

    # Trend calculation
    sma20 = simple_moving_average(closes, 20)
    sma50 = simple_moving_average(closes, 50)
    if sma20 and sma50:
        if latest.close > sma20 > sma50:
            lines.append("Xu hướng kỹ thuật: Xu hướng TĂNG ngắn và trung hạn (Giá > SMA20 > SMA50).")
        elif latest.close < sma20 < sma50:
            lines.append("Xu hướng kỹ thuật: Xu hướng GIẢM ngắn và trung hạn (Giá < SMA20 < SMA50).")
        else:
            lines.append("Xu hướng kỹ thuật: Đi ngang hoặc đang có sự giằng co giữa các đường trung bình.")

    return "\n".join(lines)
