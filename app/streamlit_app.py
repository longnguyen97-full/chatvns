from __future__ import annotations

from pathlib import Path
import re
import sys
import time

import pandas as pd
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import APP_TICKERS, DEFAULT_TOP_K, GEMINI_MODEL, GEMINI_MODEL_OPTIONS, RAW_DIR
from app.llm import is_ollama_available, DEFAULT_OLLAMA_MODEL
from app.market_snapshot import load_latest_market_snapshot
from app.multimodal import artifact_label, artifact_url, multimodal_artifacts
from app.observability import append_interaction_log
from app.qa_suggestions import load_suggested_questions
from app.rag import answer_question_stream, format_answer_citations
from app.runtime_auth import set_runtime_api_keys
from app.ui import (
    freshness_label,
    inject_app_css,
    mascot_path,
    render_disclaimer,
    render_hero,
    render_stock_chart,
    render_trust_note,
    render_welcome,
)

try:
    from app.ui import apply_metric_card_style, render_section_header
except ImportError:
    def apply_metric_card_style() -> None:
        pass

    def render_section_header(label: str, description: str = "") -> None:
        st.subheader(label, divider="blue")
        if description:
            st.caption(description)


st.set_page_config(page_title="ChatVNS", page_icon=str(mascot_path("chatvns")), layout="wide")
inject_app_css()
apply_metric_card_style()

TICKER_PATTERN = re.compile(r"\b[A-Z]{2,5}\b")


def ensure_state() -> None:
    if "messages" not in st.session_state:
        st.session_state.messages = []
    if "pending_prompt" not in st.session_state:
        st.session_state.pending_prompt = None
    if "gemini_api_key" not in st.session_state:
        st.session_state.gemini_api_key = ""
    if "hf_api_key" not in st.session_state:
        st.session_state.hf_api_key = ""
    if "gemini_model_preset" not in st.session_state:
        st.session_state.gemini_model_preset = (
            GEMINI_MODEL if GEMINI_MODEL in GEMINI_MODEL_OPTIONS else "Tùy chỉnh..."
        )
    if "gemini_model_custom" not in st.session_state:
        st.session_state.gemini_model_custom = (
            "" if GEMINI_MODEL in GEMINI_MODEL_OPTIONS else GEMINI_MODEL
        )
    if "gemini_model" not in st.session_state:
        st.session_state.gemini_model = GEMINI_MODEL
    if "preferred_backend" not in st.session_state:
        st.session_state.preferred_backend = "auto"


def available_tickers() -> set[str]:
    tickers: set[str] = set(APP_TICKERS)
    for category in ["html", "text", "csv", "pdf", "images", "metadata"]:
        root = RAW_DIR / category
        if not root.exists():
            continue
        for path in root.iterdir():
            if path.is_dir() and path.name.lower() != "market":
                tickers.add(path.name.upper())
    return tickers


def infer_ticker(question: str) -> str | None:
    tickers = infer_tickers(question)
    return tickers[0] if len(tickers) == 1 else None


def infer_tickers(question: str) -> list[str]:
    tickers = available_tickers()
    if not tickers:
        return []

    matches = []
    for match in TICKER_PATTERN.findall(question.upper()):
        if match in tickers:
            matches.append(match)
    return list(dict.fromkeys(matches))


def resolve_active_tickers(question: str, messages: list[dict]) -> tuple[str | None, list[str]]:
    direct = infer_tickers(question)
    if direct:
        return (direct[0] if len(direct) == 1 else None), direct

    # Multi-turn resolution: inherit recent ticker from conversation history
    for msg in reversed(messages):
        if msg.get("ticker"):
            return msg["ticker"], [msg["ticker"]]
        if msg.get("tickers"):
            return msg["tickers"][0], msg["tickers"]

    return None, []


def render_sources(sources: list[dict]) -> None:
    with st.expander("Nguồn tham khảo", expanded=False):
        render_trust_note()
        seen: set[str] = set()
        for source in sources:
            url = source.get("url")
            artifact_path = source.get("artifact_path") or source.get("source_path")
            link_target = url or artifact_path
            if not link_target or link_target in seen:
                continue
            seen.add(link_target)
            label = source_label(source)
            if url:
                st.markdown(f"- [{label}]({url})")
            else:
                st.markdown(f"- `{link_target}`")


def source_label(source: dict) -> str:
    path = str(source.get("source_path") or source.get("artifact_path") or "")
    ticker = str(source.get("ticker") or source.get("scope") or "Thị trường").upper()
    if source.get("structure_type") == "market_snapshot":
        return f"Bảng giá {ticker}"
    if "analysis_report" in path:
        return f"Báo cáo phân tích {ticker}"
    if "financial_document" in path or "financial_documents" in path:
        return f"Báo cáo tài chính {ticker}"
    if "ticker_news" in path or "news_events" in path:
        return f"Tin tức {ticker}"
    if "stock_overview" in path:
        return f"Tổng quan {ticker}"
    if "world_market" in path:
        return "Thị trường thế giới"
    return f"Tài liệu {ticker}"


def render_multimodal(ticker: str, key_prefix: str = "") -> None:
    artifacts = multimodal_artifacts(ticker)
    if not any(artifacts.values()):
        return

    with st.expander(f"📁 Dữ liệu trực quan & đính kèm: {ticker}", expanded=False):
        tab_labels = ["Biểu đồ kỹ thuật", "Báo cáo PDF", "Bảng dữ liệu"]
        chart_tab, pdf_tab, table_tab = st.tabs(tab_labels)

        with chart_tab:
            chart = artifacts.get("chart")
            if chart and isinstance(chart, Path) and chart.exists():
                st.image(str(chart), caption=artifact_label(chart), use_container_width=True)
            else:
                st.info("Chưa có ảnh biểu đồ kỹ thuật.")

        with pdf_tab:
            pdfs = artifacts.get("pdfs", [])
            if pdfs:
                for pdf_index, item in enumerate(pdfs):
                    path = item if isinstance(item, Path) else Path(str(item))
                    if not path.exists():
                        continue
                    col1, col2 = st.columns([3, 1])
                    url = artifact_url(path)
                    with col1:
                        st.write(f"📄 **{artifact_label(path)}**")
                        if url:
                            st.caption(f"[Liên kết nguồn gốc]({url})")
                        else:
                            st.caption(f"Tệp: `{path.name}`")
                    with col2:
                        try:
                            pdf_bytes = path.read_bytes()
                            st.download_button(
                                "Tải PDF",
                                data=pdf_bytes,
                                file_name=path.name,
                                mime="application/pdf",
                                key=f"{key_prefix}_pdf_{pdf_index}",
                            )
                        except Exception:
                            st.write("Không đọc được file PDF.")
            else:
                st.info("Chưa có file PDF nào.")

        with table_tab:
            tables = artifacts.get("tables", [])
            if tables:
                for table_index, item in enumerate(tables):
                    path = item if isinstance(item, Path) else Path(str(item))
                    if not path.exists():
                        continue
                    st.write(f"📊 **{artifact_label(path)}** (`{path.name}`)")
                    try:
                        df = pd.read_csv(path)
                        st.dataframe(df, use_container_width=True, height=220)
                    except Exception:
                        st.write("Không đọc được bảng CSV.")
            else:
                st.info("Chưa có bảng dữ liệu CSV nào.")


ensure_state()

with st.sidebar:
    st.image(str(mascot_path("chatvns")), width=96)
    st.subheader("Trợ lý ChatVNS")
    st.caption("Kiến trúc Single-Agent tất định kết hợp Local LLM.")
    st.link_button("📊 Bảng điều khiển", "/1_Dashboard", use_container_width=True)
    st.divider()

    ollama_online = is_ollama_available()
    st.markdown("##### 🧠 Bộ não suy luận (AI Brain)")
    backend_labels = [
        f"🤖 Local LLM: {DEFAULT_OLLAMA_MODEL} ({'🟢 Online' if ollama_online else '🔴 Offline'})",
        "☁️ Cloud LLM: Gemini",
        "⚡ Thuần tất định (Zero-LLM)",
    ]
    backend_keys = ["local_ollama", "gemini", "deterministic"]

    default_idx = 0 if ollama_online else (1 if st.session_state.gemini_api_key else 0)
    selected_backend_label = st.radio(
        "Lựa chọn mô hình chuốt từ:",
        options=backend_labels,
        index=default_idx,
        help="Agent tất định đảm bảo trích xuất số liệu chuẩn xác 100%. LLM đảm nhiệm vai trò tổng hợp & chuốt từ tự nhiên.",
    )
    selected_idx = backend_labels.index(selected_backend_label)
    preferred_backend = backend_keys[selected_idx]
    st.session_state.preferred_backend = preferred_backend

    if preferred_backend == "local_ollama":
        if ollama_online:
            st.success("🟢 Local Ollama sẵn sàng: phản hồi siêu tốc, bảo mật dữ liệu tuyệt đối.")
        else:
            st.warning("⚠️ Chưa kết nối Ollama tại `localhost:11434`. Chạy lệnh `ollama run gemma3:4b` để bật.")
    elif preferred_backend == "deterministic":
        st.info("⚡ Chế độ thuần tất định: xuất dữ liệu trực tiếp từ các công cụ phân tích không qua LLM.")

    with st.expander("🔑 Cấu hình API Cloud", expanded=(preferred_backend == "gemini" and not st.session_state.gemini_api_key)):
        st.caption("Key chỉ được giữ trong bộ nhớ phiên hiện tại, không ghi vào file.")
        st.text_input(
            "Gemini API key",
            type="password",
            key="gemini_api_key",
            placeholder="Nhập key nếu dùng Cloud Gemini",
        )
        st.selectbox(
            "Gemini model",
            options=[*GEMINI_MODEL_OPTIONS, "Tùy chỉnh..."],
            key="gemini_model_preset",
        )
        if st.session_state.gemini_model_preset == "Tùy chỉnh...":
            st.text_input(
                "Tên Gemini model tùy chỉnh",
                key="gemini_model_custom",
                placeholder="VD: gemini-3.5-flash-lite",
            )
            active_gemini_model = st.session_state.gemini_model_custom.strip() or GEMINI_MODEL
        else:
            active_gemini_model = st.session_state.gemini_model_preset
        st.session_state.gemini_model = active_gemini_model
        st.text_input(
            "Hugging Face token (tùy chọn)",
            type="password",
            key="hf_api_key",
            placeholder="Dùng cho reranking nâng cao",
        )
        st.markdown(
            "[Tạo Gemini API key](https://aistudio.google.com/app/apikey) · "
            "[Tạo HF token](https://huggingface.co/settings/tokens)"
        )

    if st.button("Xóa hội thoại", use_container_width=True, icon="🧹"):
        st.session_state.messages = []
        st.rerun()

    suggestions = load_suggested_questions()
    if suggestions:
        st.divider()
        st.write("Gợi ý câu hỏi")
        for group_index, group in enumerate(suggestions):
            with st.expander(group["category"], expanded=group_index == 0):
                for question_index, question in enumerate(group["questions"]):
                    if st.button(
                        question,
                        key=f"suggested_question_{group_index}_{question_index}",
                        use_container_width=True,
                    ):
                        st.session_state.pending_prompt = question
                        st.rerun()

set_runtime_api_keys(
    gemini_api_key=st.session_state.gemini_api_key,
    hf_api_key=st.session_state.hf_api_key,
    gemini_model=st.session_state.gemini_model,
)


ticker_options = sorted(available_tickers())
render_hero(len(ticker_options), DEFAULT_TOP_K)

if not st.session_state.messages:
    render_welcome()
    starter_questions = [
        "Tóm tắt nhanh cổ phiếu HPG hiện tại",
        "FPT có những động lực tăng trưởng nào?",
        "Phân tích kỹ thuật VCB với dữ liệu hiện có",
    ]
    starter_cols = st.columns(3)
    for starter_index, (column, question) in enumerate(zip(starter_cols, starter_questions)):
        if column.button(question, key=f"starter_{starter_index}", use_container_width=True):
            st.session_state.pending_prompt = question
            st.rerun()

for message_index, message in enumerate(st.session_state.messages):
    avatar = str(mascot_path("chat")) if message["role"] == "assistant" else "👤"
    with st.chat_message(message["role"], avatar=avatar):
        st.markdown(message["content"])
        if message.get("ticker"):
            render_stock_chart(message["ticker"])
        if message.get("sources"):
            render_sources(message["sources"])
        if message.get("ticker"):
            render_multimodal(message["ticker"], key_prefix=f"history_{message_index}")
        elif message.get("tickers"):
            for ticker in message["tickers"]:
                render_multimodal(ticker, key_prefix=f"history_{message_index}_{ticker}")

typed_prompt = st.chat_input(
    "Hỏi về một mã cổ phiếu, báo cáo hoặc chỉ báo kỹ thuật...",
    key="chat_question",
)
prompt = st.session_state.pending_prompt or typed_prompt
st.session_state.pending_prompt = None

if prompt:
    detected_ticker, detected_tickers = resolve_active_tickers(prompt, st.session_state.messages)
    st.session_state.messages.append({"role": "user", "content": prompt})

    with st.chat_message("user", avatar="👤"):
        st.markdown(prompt)

    with st.chat_message("assistant", avatar=str(mascot_path("chat"))):
        with st.status("Đang tìm dữ liệu và phân tích...", expanded=True) as status:
            progress_col, mascot_col = st.columns([4, 1])
            ticker_hint = f" (Mã: {detected_ticker})" if detected_ticker else ""
            active_backend = st.session_state.get("preferred_backend", "auto")
            backend_title = (
                f"Local LLM {DEFAULT_OLLAMA_MODEL}"
                if active_backend == "local_ollama"
                else (f"Cloud Gemini ({st.session_state.gemini_model})" if active_backend == "gemini" else "Thuần tất định")
            )
            progress_col.write(f"Agent tất định kích hoạt công cụ{ticker_hint} → {backend_title} chuốt từ")
            mascot_col.image(str(mascot_path("processing")), width=72)
            started_at = time.perf_counter()
            stream, sources, ctx = answer_question_stream(
                prompt,
                ticker=detected_ticker,
                top_k=DEFAULT_TOP_K,
                preferred_backend=active_backend,
            )
            latency_ms = round((time.perf_counter() - started_at) * 1000, 2)
            status.update(label=f"Đã hoàn tất xử lý ({latency_ms / 1000:.1f}s)", state="complete", expanded=False)

        raw_answer = st.write_stream(stream)
        answer = format_answer_citations(raw_answer or "", sources)

        if detected_ticker:
            snapshot = ctx.get("snapshot") or load_latest_market_snapshot(detected_ticker)
            if snapshot:
                updated_at = snapshot.row.get("crawled_at_utc") or snapshot.row.get("updated_at")
                label, css_class = freshness_label(updated_at)
                st.markdown(f'<span class="{css_class}">&#9679; {label}</span>', unsafe_allow_html=True)
            render_stock_chart(detected_ticker)

        if sources:
            render_sources(sources)
        for ticker in detected_tickers:
            render_multimodal(ticker, key_prefix=f"current_{len(st.session_state.messages)}_{ticker}")

    st.session_state.messages.append(
        {
            "role": "assistant",
            "content": answer,
            "sources": sources,
            "ticker": detected_ticker,
            "tickers": detected_tickers,
            "latency_ms": latency_ms,
        }
    )

    append_interaction_log(
        {
            "question": prompt,
            "ticker": detected_ticker,
            "tickers": detected_tickers,
            "top_k": DEFAULT_TOP_K,
            "latency_ms": latency_ms,
            "source_count": len(sources),
            "answer_chars": len(answer),
            "source_paths": [
                source.get("artifact_path") or source.get("source_path")
                for source in sources[:5]
                if source.get("artifact_path") or source.get("source_path")
            ],
        }
    )
    st.rerun()


render_disclaimer()
