# ChatVNS

MVP chatbot RAG cho dữ liệu cổ phiếu Việt Nam. Repo này tập trung vào một flow gọn:

`collect raw data -> process/chunk -> embed/index -> retrieve -> answer -> Streamlit UI`

## Demo

🌐 Live Demo: https://huggingface.co/spaces/liamxdev/chatvns

Demo cung cấp:

- Chatbot RAG hỏi đáp về dữ liệu cổ phiếu Việt Nam
- Giao diện Streamlit tiếng Việt

## Tài liệu chính

- Data spec: `documents/DATA.md`
- Nguồn câu hỏi sidebar: `documents/Q&A.md`
- Q&A JSON được sinh ra: `data/processed/q&a.json`

## Cấu trúc project

```text
app
├── agent.py                 # Single-Agent tất định (Deterministic Agent)
├── tools.py                 # Bộ công cụ tất định (Snapshot, TA, Tài chính, Tin tức, Vĩ mô)
├── llm.py                   # Bộ não suy luận & chuốt từ (Local Ollama gemma3:4b + Gemini fallback)
├── pipeline.py
├── vector_store.py
├── retriever.py
├── reranker.py
├── embeddings.py
├── rag.py
├── market_snapshot.py
├── technical_analysis.py
├── streamlit_app.py
├── evaluate.py
├── prune_raw_runs.py
├── processing/
├── prompts/
└── pages/

bot-collect-data
└── crawl_raw_data.py

documents
├── DATAFLOW.md
└── Q&A.md

data
├── raw
├── processed
├── evaluation
└── logs
```

## Setup
dự án sử dụng uv thay cho pip, mang lại tốc độ setup nhanh đáng kể

1. Khởi tạo dự án rỗng: lệnh này sẽ tạo các files được setup sẵn: .gitignore, .python-version, pyproject.toml, main.py, README.md

```bash
uv init --python 3.11
```

2. Cài dependencies:

```bash
uv add -r requirements.txt
```

3. Chạy playwright

```bash
uv run playwright install chromium
```

## Chạy pipeline

Collect raw data:

```bash
uv run python -m app.pipeline collect --tickers HPG FPT VCB --include-news --include-charts
```

Xử lý raw data và index vào Qdrant:

```bash
uv run python -m app.pipeline index
```

Mở Streamlit:

```bash
uv run python -m app.pipeline chat
```

Website Streamlit có 2 page:

- `Chatbot`: hỏi đáp RAG trên dữ liệu cổ phiếu.
- `Dashboard`: giám sát dữ liệu raw/processed, indexed chunks, crawl summary và evaluation report.
- Giao diện dùng bộ mascot trong `assets/mascots`, theme tiếng Việt và `streamlit-extras` cho metric cards.

Chạy end-to-end:

```bash
uv run python -m app.pipeline all --tickers HPG FPT VCB --include-news --include-charts
```

Khi chạy `index` hoặc `all`, pipeline sẽ sync `documents/Q&A.md` sang `data/processed/q&a.json` để Streamlit hiển thị sidebar questions.

## Luồng console

```text
========================================================================
ChatVNS pipeline
Command: all
Flow: collect raw data -> process/chunk -> embed/index Qdrant -> Streamlit
========================================================================

[1/4] Start Qdrant
[2/4] Collect raw data
[3/4] Process and index
[4/4] Open Streamlit
```

## Đánh giá hệ thống

Chạy script đánh giá retrieval, generation và performance:

```bash
.\.venv\Scripts\python.exe -m app.evaluate
```

Tùy chỉnh top-k, số lần đo latency và file cases:

```bash
.\.venv\Scripts\python.exe -m app.evaluate --top-k 5 --repeats 3 --cases data/evaluation/eval_cases.json
```

Bộ evaluation hiện tại đã được rút gọn về một flow duy nhất. Chỉ cần chạy một lệnh để report/Dashboard có đủ: Recall@5, Precision@5, Hit Rate@5, MRR, Faithfulness, Answer Relevancy, Numerical Accuracy và Citation Accuracy:

```bash
.\.venv\Scripts\python.exe -m app.evaluate
```

Khi `.env` có `GEMINI_API_KEY`, DeepEval mặc định dùng `GEMINI_MODEL`. Muốn ép dùng model khác thì truyền `--eval-model`, ví dụ `--eval-model gemini-1.5-flash` hoặc `--eval-model gpt-4o-mini`.
Nếu DeepEval lỗi quota/API hoặc eval case auto-generated thiếu reference cho số liệu/source, report vẫn có score fallback cục bộ và ghi lý do trong `fallback_metrics` của từng case.

Report được sinh ra tại:

- `data/evaluation/reports/*.json`
- `data/evaluation/reports/*.md`

## Dọn raw artifacts cũ

Xem trước những file cũ sẽ bị dọn:

```bash
.\.venv\Scripts\python.exe -m app.prune_raw_runs --keep 2
```

Chỉ dọn cho một scope cụ thể, ví dụ `FPT`:

```bash
.\.venv\Scripts\python.exe -m app.prune_raw_runs --keep 2 --scope FPT
```

Thực sự xóa file:

```bash
.\.venv\Scripts\python.exe -m app.prune_raw_runs --keep 2 --apply
```

Script này chỉ tác động tới `data/raw` và giữ lại `N` phiên bản mới nhất cho từng artifact logic như `stock_overview`, `ticker_news`, `analysis_report_detail_01`...

## Kiến trúc Single-Agent Tất Định & Local LLM Brain

Hệ thống được thiết kế theo triết lý **Deterministic Single-Agent** nhằm triệt tiêu hoàn toàn rủi ro bịa đặt số liệu (hallucination) trong lĩnh vực tài chính chứng khoán:

```text
[Người dùng hỏi] 
       │
       ▼
[Deterministic Agent] ── Bóc tách Intent & Mã CK (Deterministic Rule-based)
       │
       ├──► [MarketSnapshotTool]    ── Trích xuất giá hiện tại, biến động, khối lượng, NN mua/bán
       ├──► [TechnicalAnalysisTool] ── Tính toán toán học: SMA20, SMA50, RSI14, MACD, Bollinger Bands
       ├──► [FinancialReportTool]   ── Doanh thu, LNST, P/E, P/B, EPS từ BCTC kiểm toán
       ├──► [NewsAndEventsTool]     ── Tin tức mới nhất, sự kiện chi trả cổ tức
       └──► [IntermarketMacroTool]  ── Chỉ số liên thị trường (Dow Jones, Dầu, Vàng, DXY)
       │
       ▼
[Facts Context (Dữ liệu xác thực 100%)]
       │
       ▼
[AI Brain - Chuốt từ & Tổng hợp]
       ├── [Ưu tiên 1] 🤖 Local LLM: `gemma3:4b` qua Ollama (Offline, Miễn phí, Bảo mật)
       ├── [Ưu tiên 2] ☁️ Cloud LLM: Gemini 2.5 Flash (Khi có API key)
       └── [Ưu tiên 3] ⚡ Thuần tất định: Xuất trực tiếp bảng số liệu (Zero-LLM)
       │
       ▼
[Streamlit UI - Phản hồi Streaming kèm Biểu đồ kỹ thuật & File đính kèm]
```

### Chạy Local LLM với Ollama

Để sử dụng mô hình nội bộ siêu tốc, không tốn chi phí và bảo mật tuyệt đối:
```bash
# 1. Tải và chạy mô hình gemma3:4b trên Ollama
ollama run gemma3:4b

# 2. Khởi động ChatVNS (Agent sẽ tự động nhận diện Ollama tại localhost:11434)
uv run python -m app.pipeline chat
```

## Ghi chú

- **Agent tất định:** Các phép tính kỹ thuật (RSI, SMA, MACD, Bollinger Bands) được tính bằng thuật toán toán học chính xác từ chuỗi nến lịch sử, LLM hoàn toàn không tham gia vào việc suy diễn con số.
- **Local LLM `gemma3:4b`:** Đảm nhận vai trò "bộ não văn phong" để liên kết các dữ kiện, tổng hợp và chuốt câu từ mạch lạc cho nhà đầu tư.
- **Qdrant:** Chạy qua `docker compose up -d qdrant`
- **Embedding model mặc định:** `BAAI/bge-m3` với vector dimension 1024.
- **Reranker:** `BAAI/bge-reranker-v2-m3` qua Hugging Face API với cơ chế retry và auto-fallback.

## Lộ trình gọn cho đánh giá và logs

1. **Local interaction logs:** Mỗi câu hỏi gửi tới chatbot đều được ghi vào `data/logs/chatbot_interactions.jsonl`.
2. **Dashboard:** Theo dõi số lượt hỏi, độ trễ (latency), số lượng nguồn (source count), inventory thô/đã xử lý và báo cáo đánh giá.
3. **Offline evaluation:** Chạy `app.evaluate` để tạo báo cáo về retrieval, generation và hiệu năng.
4. **Metrics:** Bộ metrics đã rút gọn gồm `Recall@5`, `Precision@5`, `Hit Rate@5`, `MRR`, `Faithfulness`, `Answer Relevancy`, `Numerical Accuracy`, `Citation Accuracy`.
5. **Evaluate:** `python -m app.evaluate` tạo một report chung, trong đó DeepEval bổ sung `Faithfulness` và `Answer Relevancy` bằng LLM-as-a-Judge.

## Quick start
Bật Docker, extract source code rồi chạy các bash sau:

1. Cài dependencies
```bash
uv add -r requirements.txt
```

2. Chạy playwright
```bash
uv run playwright install chromium
```

3. Chạy project
3.1. Chạy toàn bộ pipeline end-to-end: crawl data -> mở Streamlit
```bash
uv run python -m main
```

3.2. Chỉ mở Streamlit
```bash
uv run python -m app.pipeline chat
```

4. Chạy evaluate
```bash
uv run python -m app.evaluate
``` 

5. Lập lịch cào dữ liệu định kỳ (optional)
```bash
.\bot-collect-data\start_scheduler.ps1
.\bot-collect-data\start_scheduler.ps1 -SkipInitialCrawl
.\bot-collect-data\stop_scheduler.ps1
```

## Kiến trúc tổng thể
![Mô tả ảnh](documents/kien-truc-tong-the.png)