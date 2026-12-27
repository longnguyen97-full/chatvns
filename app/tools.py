from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.config import RAW_DIR
from app.intermarket import build_intermarket_context
from app.market_snapshot import (
    build_market_snapshot_context,
    load_latest_market_snapshot,
)
from app.retriever import hybrid_retrieve
from app.schemas import RetrievedChunk
from app.technical_analysis import build_technical_context, load_ohlcv_rows, rsi, simple_moving_average, macd, bollinger


@dataclass
class ToolResult:
    name: str
    success: bool
    data: dict[str, Any] = field(default_factory=dict)
    summary_text: str = ""
    sources: list[dict[str, Any]] = field(default_factory=list)


class MarketSnapshotTool:
    """Công cụ tất định: Lấy thông tin giá, thanh khoản, trần/sàn/tham chiếu thời gian thực từ snapshot."""
    name = "market_snapshot_tool"

    def run(self, ticker: str) -> ToolResult:
        if not ticker:
            return ToolResult(name=self.name, success=False, summary_text="Chưa cung cấp mã cổ phiếu.")
        snapshot = load_latest_market_snapshot(ticker.upper())
        if not snapshot:
            return ToolResult(name=self.name, success=False, summary_text=f"Không có snapshot dữ liệu giá cho {ticker.upper()}.")

        row = snapshot.row
        price = row.get("price", "N/A")
        change = row.get("change", "0")
        change_pct = row.get("change_percent", "0%")
        volume = row.get("volume", "N/A")
        ref_price = row.get("reference_price", "N/A")
        ceiling = row.get("price_ceiling", "N/A")
        floor = row.get("price_floor", "N/A")
        high = row.get("day_high", "N/A")
        low = row.get("day_low", "N/A")
        f_buy = row.get("foreign_buy_volume", "0")
        f_sell = row.get("foreign_sell_volume", "0")
        updated_at = row.get("crawled_at_utc") or row.get("updated_at", "N/A")

        summary = (
            f"DỮ LIỆU GIÁ XÁC THỰC ({snapshot.ticker}):\n"
            f"- Giá hiện tại: {price} (Biến động: {change} | {change_pct})\n"
            f"- Khối lượng giao dịch: {volume}\n"
            f"- Giá tham chiếu: {ref_price} | Giá trần: {ceiling} | Giá sàn: {floor}\n"
            f"- Cao nhất phiên: {high} | Thấp nhất phiên: {low}\n"
            f"- Nước ngoài mua: {f_buy} CP | Nước ngoài bán: {f_sell} CP\n"
            f"- Thời gian dữ liệu: {updated_at}"
        )
        sources = [
            {
                "score": 1.0,
                "ticker": snapshot.ticker,
                "modality": "table",
                "structure_type": "market_snapshot",
                "source_path": snapshot.path.relative_to(RAW_DIR.parent).as_posix(),
                "url": f"https://24hmoney.vn/stock/{snapshot.ticker}",
                "artifact_path": snapshot.path.relative_to(RAW_DIR.parent).as_posix(),
            }
        ]
        return ToolResult(
            name=self.name,
            success=True,
            data=dict(row),
            summary_text=summary,
            sources=sources,
        )


class TechnicalAnalysisTool:
    """Công cụ tất định: Tính toán chính xác các chỉ báo kỹ thuật (RSI, SMA20, SMA50, MACD, Bollinger Bands) từ chuỗi nến lịch sử."""
    name = "technical_analysis_tool"

    def run(self, ticker: str) -> ToolResult:
        if not ticker:
            return ToolResult(name=self.name, success=False, summary_text="Chưa cung cấp mã cổ phiếu.")
        ticker = ticker.upper()
        summary = build_technical_context(ticker)
        rows = load_ohlcv_rows(ticker)
        data = {}
        if rows:
            closes = [r.close for r in rows]
            latest = rows[-1]
            data["latest_date"] = latest.date
            data["latest_close"] = latest.close
            data["sma20"] = simple_moving_average(closes, 20)
            data["sma50"] = simple_moving_average(closes, 50)
            data["rsi14"] = rsi(closes, 14)
            macd_res = macd(closes)
            if macd_res:
                data["macd_line"] = macd_res[0]
                data["macd_signal"] = macd_res[1]
                data["macd_hist"] = macd_res[2]

        csv_path = RAW_DIR / "csv" / ticker / "stock_overview_timeseries.csv"
        sources = []
        if csv_path.exists():
            sources.append(
                {
                    "score": 1.0,
                    "ticker": ticker,
                    "modality": "table",
                    "structure_type": "technical_analysis",
                    "source_path": csv_path.relative_to(RAW_DIR.parent).as_posix(),
                    "url": f"https://24hmoney.vn/stock/{ticker}",
                }
            )

        return ToolResult(
            name=self.name,
            success=bool(rows),
            data=data,
            summary_text=summary,
            sources=sources,
        )


class FinancialReportTool:
    """Công cụ tất định: Truy xuất báo cáo tài chính, tài liệu phân tích doanh nghiệp và kết quả kinh doanh đã lập chỉ mục."""
    name = "financial_report_tool"

    def run(self, ticker: str, query: str = "kết quả kinh doanh lợi nhuận doanh thu báo cáo tài chính", top_k: int = 4) -> ToolResult:
        ticker = ticker.upper() if ticker else None
        chunks = hybrid_retrieve(query, top_k=top_k, ticker=ticker)
        financial_chunks = [
            c for c in chunks
            if "financial" in c.source_path.lower() or "analysis" in c.source_path.lower() or "báo cáo" in c.text.lower()
        ]
        if not financial_chunks:
            financial_chunks = chunks[:top_k]

        lines = [f"DỮ LIỆU TÀI CHÍNH & PHÂN TÍCH ({ticker or 'Thị trường'}):"]
        sources = []
        for index, c in enumerate(financial_chunks, start=1):
            heading = " > ".join(c.heading_path) if c.heading_path else "Mục chung"
            lines.append(f"[{index}] Nguồn: {c.source_path} ({heading})")
            lines.append(f"    Nội dung: {c.text[:400].strip()}...")
            sources.append(
                {
                    "score": c.score,
                    "ticker": c.ticker,
                    "modality": c.modality,
                    "structure_type": c.structure_type,
                    "source_path": c.source_path,
                    "url": c.metadata.get("url"),
                    "artifact_path": c.metadata.get("artifact_path"),
                }
            )

        return ToolResult(
            name=self.name,
            success=bool(financial_chunks),
            data={"chunk_count": len(financial_chunks)},
            summary_text="\n".join(lines),
            sources=sources,
        )


class NewsAndEventsTool:
    """Công cụ tất định: Tìm kiếm tin tức doanh nghiệp, sự kiện kinh doanh và cổ tức mới nhất."""
    name = "news_and_events_tool"

    def run(self, ticker: str, query: str = "tin tức sự kiện cổ đông dự án", top_k: int = 3) -> ToolResult:
        ticker = ticker.upper() if ticker else None
        chunks = hybrid_retrieve(f"tin tức {query}", top_k=top_k, ticker=ticker)
        news_chunks = [
            c for c in chunks
            if "news" in c.source_path.lower() or "event" in c.source_path.lower()
        ]
        if not news_chunks:
            news_chunks = chunks[:top_k]

        lines = [f"TIN TỨC & SỰ KIỆN LIÊN QUAN ({ticker or 'Thị trường'}):"]
        sources = []
        for index, c in enumerate(news_chunks, start=1):
            lines.append(f"[{index}] {c.text[:350].strip()}...")
            sources.append(
                {
                    "score": c.score,
                    "ticker": c.ticker,
                    "modality": c.modality,
                    "structure_type": "news",
                    "source_path": c.source_path,
                    "url": c.metadata.get("url"),
                }
            )

        return ToolResult(
            name=self.name,
            success=bool(news_chunks),
            data={"count": len(news_chunks)},
            summary_text="\n".join(lines),
            sources=sources,
        )


class IntermarketMacroTool:
    """Công cụ tất định: Tra cứu thị trường thế giới, chỉ số liên thị trường (Dow Jones, S&P 500, Dầu thô, Vàng, DXY)."""
    name = "intermarket_macro_tool"

    def run(self, query: str) -> ToolResult:
        context, source = build_intermarket_context(query)
        sources = [source] if source else []
        return ToolResult(
            name=self.name,
            success=bool(context),
            summary_text=context or "Chưa có thông tin liên thị trường phù hợp.",
            sources=sources,
        )
