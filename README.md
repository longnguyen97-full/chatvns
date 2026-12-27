# ChatVNS

Chatbot **Deterministic Single-Agent + Hybrid RAG** cho dữ liệu cổ phiếu Việt Nam, tập trung vào một luồng gọn:

`collect raw data -> process/chunk -> embed/index Qdrant -> deterministic tools + hybrid retrieve -> LLM brain -> Streamlit UI`

## Demo

🌐 Live Demo: https://huggingface.co/spaces/liamxdev/chatvns

Demo cung cấp:

- Chatbot hỏi đáp & phân tích dữ liệu cổ phiếu Việt Nam
- Giao diện Streamlit tiếng Việt (kèm Dashboard giám sát & đánh giá)

## Tài liệu chính

- Tóm tắt kiến trúc hệ thống: `documents/SUMMARY.md`
- Luồng dữ liệu chi tiết: `documents/DATAFLOW.md`
- Đánh giá hệ thống: `documents/EVALUATE.md`
- Tính năng: `documents/FEATURES.md`
- Nguồn câu hỏi gợi ý sidebar: `documents/Q&A.md` (sync sang `data/processed/q&a.json`)

## Kiến trúc Single-Agent Tất Định & Local LLM Brain

Hệ thống tách biệt việc trích xuất/tính toán sự thật khỏi khâu diễn đạt của LLM để triệt tiêu ảo giác số liệu (hallucination) trong lĩnh vực tài chính chứng khoán:

```text
[Người dùng hỏi]
       │
       ▼
[Deterministic Agent] ── Phân loại Intent & bóc tách mã CK (Rule-based + multi-turn)
       │
       ├──► [MarketSnapshotTool]    ── Giá hiện tại, biến động, khối lượng, trần/sàn, NN mua/bán
       ├──► [TechnicalAnalysisTool] ── Tính toán toán học: SMA20, SMA50, RSI14, MACD, Bollinger Bands
       ├──► [FinancialReportTool]   ── Báo cáo tài chính & phân tích (Hybrid RRF + HF Reranker)
       ├──► [NewsAndEventsTool]     ── Tin tức doanh nghiệp, sự kiện & cổ tức (Hybrid RRF + HF Reranker)
       └──► [IntermarketMacroTool]  ── Chỉ số liên thị trường (Dow Jones, S&P 500, Dầu, Vàng, DXY)
       │
       ▼
[Facts Context (Dữ liệu xác thực 100%)]
       │
       ▼
[AI Brain - Chuốt từ & Tổng hợp (app/llm.py)]
       ├── [Ưu tiên 1] 🤖 Local LLM: gemma3:4b qua Ollama (Offline, Miễn phí, Bảo mật)
       ├── [Ưu tiên 2] ☁️ Cloud LLM: Gemini (mặc định gemini-3.5-flash-lite, chọn model trên UI)
       └── [Ưu tiên 3] ⚡ Thuần tất định: Xuất trực tiếp báo cáo số liệu (Zero-LLM)
       │
       ▼
[Streamlit UI - Phản hồi Streaming kèm Biểu đồ, CSV/PDF đính kèm & Trích dẫn nguồn]
```

## Cấu trúc project

```text
app/
├── agent.py                 # DeterministicAgent (rule-based intent router)
├── tools.py                 # 5 deterministic tools (Snapshot, TA, Financial, News, Macro)
├── llm.py                   # LLMBrain 3 tầng (Ollama gemma3:4b -> Gemini -> Deterministic)
├── runtime_auth.py          # BYOK / Runtime API keys theo session (ContextVar)
├── config.py                # Cấu hình biến môi trường & mặc định hệ thống
├── pipeline.py              # CLI điều phối collect / index / chat / all
├── embeddings.py            # HF Inference API embeddings (BAAI/bge-m3, 1024d)
├── embedding_cache.py       # SQLite cache cho embeddings
├── vector_store.py          # Qdrant vector store (Cosine)
├── keyword_search.py        # BM25 keyword retrieval
├── retriever.py             # Hybrid RRF (dense + BM25, tự fallback BM25)
├── reranker.py              # HF Router API reranker (bge-reranker-v2-m3, sigmoid + fallback)
├── context_compression.py   # Extractive context compression
├── rag.py                   # Citation formatting & entrypoint streaming sang agent
├── market_snapshot.py       # Đọc snapshot giá mới nhất
├── technical_analysis.py    # Tính chỉ báo kỹ thuật từ chuỗi nến OHLCV
├── intermarket.py           # Bối cảnh liên thị trường / vĩ mô
├── multimodal.py            # Tìm biểu đồ TradingView, bảng CSV và PDF theo mã
├── observability.py         # Ghi log tương tác vào chatbot_interactions.jsonl
├── qa_suggestions.py        # Sync documents/Q&A.md sang data/processed/q&a.json
├── streamlit_app.py         # Giao diện chatbot (multi-turn ticker resolution, streaming)
├── ui.py                    # CSS, hero, chart & mascot components
├── evaluate.py              # Đánh giá 8 metrics + DeepEval LLM-as-a-Judge
├── prune_raw_runs.py        # Dọn dẹp raw artifacts cũ
├── processing/              # Readers (PyMuPDF), structure parser, token chunker, outputs
├── prompts/                 # System prompt templates
└── pages/                   # 1_Dashboard.py (inventory, logs, evaluation)

bot-collect-data/
├── crawl_raw_data.py        # Crawler 24HMoney, Vietstock, TradingView
├── celery_app.py            # Cấu hình Celery Beat (hourly tickers / daily market news)
├── tasks.py                 # Celery tasks crawl & index
├── start_scheduler.ps1      # Bật scheduler định kỳ (Windows)
└── stop_scheduler.ps1       # Tắt scheduler

documents/                   # SUMMARY.md, DATAFLOW.md, EVALUATE.md, FEATURES.md, Q&A.md
data/                        # raw, processed, evaluation, logs
```

## Quick Start & Setup

### 1. Cấu hình biến môi trường

Sao chép `.env.example` thành `.env` và điền các khóa cần thiết:

```bash
cp .env.example .env
```

Các biến quan trọng:

- `HF_API_KEY`: Hugging Face token (dùng cho embedding `BAAI/bge-m3` và reranker `BAAI/bge-reranker-v2-m3`).
- `GEMINI_API_KEY`: Google Gemini API key (tùy chọn khi đã chạy Ollama).
- `GEMINI_MODEL`: Mặc định `gemini-3.5-flash-lite` (có thể đổi trực tiếp trên UI).
- `QDRANT_URL` / `QDRANT_COLLECTION`: Mặc định `http://localhost:6333` và `stockqa_chunks`.
- `REQUIRE_USER_API_KEYS`: Đặt `true` nếu muốn bật chế độ BYOK (người dùng tự nhập key trên UI).

### 2. Khởi chạy hạ tầng bằng Docker Compose

`docker-compose.yml` gồm 3 dịch vụ: `qdrant`, `redis`, và `app`.

```bash
# Chạy Qdrant + Redis cho phát triển local
docker compose up -d qdrant redis

# Hoặc chạy toàn bộ stack (bao gồm container Streamlit)
docker compose up -d
```

### 3. Cài dependencies & Playwright

Dự án sử dụng `uv` với Python 3.11:

```bash
uv sync
uv run playwright install chromium
```

*(Tùy chọn)* Cài đặt từ `requirements.txt` nếu cần bổ sung gói: `uv add -r requirements.txt`.

### 4. Chạy Local LLM với Ollama (Tùy chọn)

```bash
ollama run gemma3:4b
```

Agent sẽ tự động nhận diện Ollama tại `http://localhost:11434`.

## Chạy Pipeline & Lệnh thường dùng

### Chạy end-to-end

```bash
# Chạy mặc định danh sách mã cấu hình trong main.py
uv run python -m main

# Hoặc tùy chỉnh danh sách mã
uv run python -m app.pipeline all --tickers HPG FPT VCB --include-news --include-charts
```

### Chạy từng bước

```bash
# 1. Thu thập dữ liệu thô
uv run python -m app.pipeline collect --tickers HPG FPT VCB --include-news --include-charts

# 2. Xử lý dữ liệu, sync Q&A.md và index vào Qdrant
uv run python -m app.pipeline index

# 3. Mở giao diện Streamlit (Chatbot & Dashboard)
uv run python -m app.pipeline chat
```

### Lập lịch cào dữ liệu tự động (Windows)

```powershell
.\bot-collect-data\start_scheduler.ps1
.\bot-collect-data\start_scheduler.ps1 -SkipInitialCrawl
.\bot-collect-data\stop_scheduler.ps1
```

### Dọn raw artifacts cũ

Script chỉ tác động tới `data/raw` và giữ lại `N` phiên bản mới nhất cho từng artifact logic:

```bash
# Xem trước
uv run python -m app.prune_raw_runs --keep 2

# Lọc theo mã
uv run python -m app.prune_raw_runs --keep 2 --scope FPT

# Thực thi xóa
uv run python -m app.prune_raw_runs --keep 2 --apply
```

## Đánh giá & Observability

- **Interaction logs:** Mỗi câu hỏi được ghi vào `data/logs/chatbot_interactions.jsonl`.
- **Dashboard:** Theo dõi số lượt hỏi, độ trễ (latency), số nguồn tham khảo, inventory raw/processed và báo cáo đánh giá.
- **Offline evaluation (8 metrics):** `Recall@5`, `Precision@5`, `Hit Rate@5`, `MRR`, `Faithfulness`, `Answer Relevancy`, `Numerical Accuracy`, `Citation Accuracy`.

```bash
# Chạy đánh giá mặc định
uv run python -m app.evaluate

# Tùy chỉnh tham số
uv run python -m app.evaluate --top-k 5 --repeats 3 --cases data/evaluation/eval_cases.json --eval-model gemini-2.5-flash
```

Báo cáo được xuất ra tại `data/evaluation/reports/*.json` và `data/evaluation/reports/*.md`. Nếu DeepEval gặp lỗi quota/API hoặc thiếu ground-truth số liệu/nguồn, báo cáo vẫn ghi fallback cục bộ kèm lý do trong `fallback_metrics`.

## Ghi chú kỹ thuật & Triển khai

- **Agent tất định:** Mọi chỉ báo kỹ thuật (`RSI`, `SMA`, `MACD`, `Bollinger Bands`) được tính bằng toán học từ chuỗi nến lịch sử; LLM chỉ đảm nhận vai trò tổng hợp và diễn đạt.
- **Embedding:** `BAAI/bge-m3` (**1024 chiều**) qua Hugging Face Inference API, kết hợp SQLite cache (`data/processed/embedding_cache.sqlite3`) để giảm chi phí re-index.
- **Reranker:** `BAAI/bge-reranker-v2-m3` qua Hugging Face Router API, chuẩn hóa điểm bằng `sigmoid`, có retry/backoff và auto-fallback về Hybrid RRF.
- **CI/CD Hugging Face Space:** Workflow `.github/workflows/deploy-hf-space.yml` tự động đóng gói `app/`, `assets/`, `documents/` cùng `hf-space/` và triển khai lên Space khi push vào nhánh `main`.

## Kiến trúc tổng thể

![Kiến trúc tổng thể ChatVNS](documents/kien-truc-tong-the.png)
