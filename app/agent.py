from __future__ import annotations

import re
from typing import Any, Iterator

from app.llm import LLMBrain
from app.rag import format_answer_citations
from app.tools import (
    FinancialReportTool,
    IntermarketMacroTool,
    MarketSnapshotTool,
    NewsAndEventsTool,
    TechnicalAnalysisTool,
    ToolResult,
)


class DeterministicAgent:
    """Agent Đơn Tất Định (Deterministic Single-Agent):
    1. Phân loại ý định & bóc tách thực thể theo quy tắc tất định.
    2. Gọi các công cụ tất định để trích xuất 100% dữ liệu sự thật (giá, kỹ thuật, tài chính, tin tức).
    3. Sử dụng Local LLM (gemma3:4b) làm bộ não suy luận & chuốt từ, loại bỏ hoàn toàn ảo giác số liệu.
    """

    def __init__(self, preferred_backend: str = "auto") -> None:
        self.brain = LLMBrain(preferred_backend=preferred_backend)
        self.snapshot_tool = MarketSnapshotTool()
        self.technical_tool = TechnicalAnalysisTool()
        self.financial_tool = FinancialReportTool()
        self.news_tool = NewsAndEventsTool()
        self.macro_tool = IntermarketMacroTool()

    def classify_intent(self, query: str, ticker: str | None) -> str:
        q = query.lower()
        if any(term in q for term in ["kỹ thuật", "ky thuat", "ptkt", "rsi", "macd", "bollinger", "ma20", "ma50", "sma", "ema"]):
            return "technical"
        if any(term in q for term in ["thế giới", "the gioi", "vĩ mô", "vi mo", "dow jones", "s&p", "dầu", "vang", "fed"]):
            return "macro"
        if any(term in q for term in ["báo cáo tài chính", "bctc", "doanh thu", "lợi nhuận", "loi nhuan", "kết quả kinh doanh", "cổ tức", "pe", "pb"]):
            return "financial"
        if any(term in q for term in ["tin tức", "tin tuc", "sự kiện", "su kien", "dự án", "họp cổ đông"]):
            return "news"
        if any(term in q for term in ["giá", "gia", "khối lượng", "khoi luong", "trần", "sàn", "tham chiếu", "thanh khoản"]):
            return "snapshot"
        return "summary"

    def run_tools(self, query: str, ticker: str | None) -> tuple[list[ToolResult], list[dict[str, Any]]]:
        intent = self.classify_intent(query, ticker)
        results: list[ToolResult] = []
        sources: list[dict[str, Any]] = []

        if ticker:
            # 1. Luôn lấy dữ liệu giá thị trường mới nhất nếu có mã
            snapshot_res = self.snapshot_tool.run(ticker)
            if snapshot_res.success:
                results.append(snapshot_res)
                sources.extend(snapshot_res.sources)

            # 2. Chạy công cụ theo phân loại tất định
            if intent == "technical":
                tech_res = self.technical_tool.run(ticker)
                results.append(tech_res)
                sources.extend(tech_res.sources)

            elif intent == "financial":
                fin_res = self.financial_tool.run(ticker, query=query)
                results.append(fin_res)
                sources.extend(fin_res.sources)

            elif intent == "news":
                news_res = self.news_tool.run(ticker, query=query)
                results.append(news_res)
                sources.extend(news_res.sources)

            elif intent == "summary":
                # Tóm tắt toàn diện: phối hợp dữ liệu kỹ thuật, tài chính và tin tức
                tech_res = self.technical_tool.run(ticker)
                if tech_res.success:
                    results.append(tech_res)
                    sources.extend(tech_res.sources)

                fin_res = self.financial_tool.run(ticker, query="lợi nhuận doanh thu triển vọng khuyến nghị")
                if fin_res.success:
                    results.append(fin_res)
                    sources.extend(fin_res.sources)

                news_res = self.news_tool.run(ticker, query="tin tức hoạt động kinh doanh")
                if news_res.success:
                    results.append(news_res)
                    sources.extend(news_res.sources)

        if intent == "macro" or not ticker:
            macro_res = self.macro_tool.run(query)
            if macro_res.success:
                results.append(macro_res)
                sources.extend(macro_res.sources)

        # Lọc bỏ trùng lặp sources
        unique_sources: list[dict[str, Any]] = []
        seen = set()
        for s in sources:
            key = s.get("url") or s.get("source_path") or s.get("artifact_path")
            if key and key not in seen:
                seen.add(key)
                unique_sources.append(s)

        return results, unique_sources

    def build_deterministic_fallback(self, query: str, ticker: str | None, tool_results: list[ToolResult], sources: list[dict[str, Any]]) -> str:
        lines = []
        resolved_ticker = ticker.upper() if ticker else "THỊ TRƯỜNG"
        lines.append(f"## {resolved_ticker} - Báo cáo tổng hợp tất định\n")
        for res in tool_results:
            if res.summary_text:
                lines.append(res.summary_text)
                lines.append("")

        if sources:
            lines.append("- **Nguồn dữ liệu xác thực:**")
            for s in sources[:5]:
                label = s.get("structure_type") or s.get("ticker") or "Tài liệu"
                url = s.get("url")
                if url:
                    lines.append(f"  - [{label.title()}]({url})")
                else:
                    lines.append(f"  - **{label.title()}**")
        return "\n".join(lines)

    def execute_stream(
        self,
        query: str,
        ticker: str | None = None,
        preferred_backend: str = "auto",
    ) -> tuple[Iterator[str], list[dict[str, Any]], dict[str, Any]]:
        self.brain.preferred_backend = preferred_backend
        tool_results, sources = self.run_tools(query, ticker)

        # Gom toàn bộ facts từ các công cụ tất định
        facts_block = "\n\n---\n\n".join(
            f"[{res.name.upper()}]:\n{res.summary_text}"
            for res in tool_results
            if res.summary_text
        )

        system_instruction = (
            "Bạn là trợ lý phân tích dữ liệu chứng khoán Việt Nam ChatVNS.\n"
            "Vai trò của bạn: BỘ NÃO SUY LUẬN & CHUỐT TỪ (Polishing & Reasoning Brain).\n\n"
            "CÁC NGUYÊN TẮC CỐT LÕI:\n"
            "1. CHỈ sử dụng và chuốt lại câu chữ từ các 'SỰ THẬT ĐÃ XÁC MINH' do các công cụ cung cấp bên dưới.\n"
            "2. TUYỆT ĐỐI KHÔNG BỊA ĐẶT SỐ LIỆU (giá, phần trăm, chỉ số kỹ thuật, doanh thu) ngoài dữ liệu được cung cấp.\n"
            "3. Trình bày rành mạch, chuyên nghiệp bằng tiếng Việt, ưu tiên cấu trúc Markdown rõ ràng (gạch đầu dòng, in đậm các số liệu quan trọng).\n"
            "4. Cuối câu trả lời, không cần lặp lại đường dẫn tệp thô, hệ thống sẽ tự động hiển thị trích dẫn."
        )

        user_prompt = (
            f"Câu hỏi của người dùng: {query}\n"
            f"Mã cổ phiếu mục tiêu: {ticker or 'Toàn thị trường'}\n\n"
            f"=== CÁC SỰ THẬT ĐÃ ĐƯỢC CÔNG CỤ XÁC MINH ===\n"
            f"{facts_block}\n\n"
            "Hãy chuốt từ và trả lời câu hỏi của người dùng một cách mạch lạc, chính xác nhất:"
        )

        # Nếu không có tool nào lấy được dữ liệu
        if not facts_block:
            def _empty_stream() -> Iterator[str]:
                yield f"Chưa tìm thấy dữ liệu phù hợp cho yêu cầu '{query}'. Hãy đảm bảo đã thu thập dữ liệu cho mã này."
            return _empty_stream(), sources, {"intent": "empty"}

        # Stream từ LLMBrain (gemma3:4b hoặc fallback)
        raw_stream = self.brain.stream_polish(user_prompt, system_instruction=system_instruction)

        # Kiểm tra xem stream có sinh ra token không; nếu backend không khả dụng, dùng deterministic fallback
        def _guarded_stream() -> Iterator[str]:
            yielded_any = False
            for chunk in raw_stream:
                if chunk:
                    yielded_any = True
                    yield chunk
            if not yielded_any:
                # Fallback tất định 100% nếu không có LLM
                fallback_text = self.build_deterministic_fallback(query, ticker, tool_results, sources)
                yield fallback_text

        ctx = {
            "intent": self.classify_intent(query, ticker),
            "tool_count": len(tool_results),
            "ticker": ticker,
        }
        return _guarded_stream(), sources, ctx
