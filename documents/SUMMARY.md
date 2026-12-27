# Tóm tắt Kiến trúc Hệ thống ChatVNS

## 1. Tổng quan & Triết lý kiến trúc

**ChatVNS** là hệ thống chatbot hỏi đáp và phân tích dữ liệu chứng khoán Việt Nam (tập trung vào các mã như `HPG`, `FPT`, `VCB` cùng bối cảnh liên thị trường quốc tế).

Hệ thống được thiết kế theo triết lý **Deterministic Single-Agent + Hybrid RAG**:

- **Tách biệt sự thật khỏi ngôn ngữ:** Toàn bộ dữ liệu giá, chỉ báo kỹ thuật (`SMA20`, `SMA50`, `RSI14`, `MACD`, `Bollinger Bands`), báo cáo tài chính, tin tức và dữ liệu liên thị trường đều được trích xuất hoặc tính toán bằng logic **tất định (deterministic tools)**.
- **LLM chỉ làm bộ não diễn đạt:** LLM không tự suy diễn con số mà chỉ tổng hợp và chuốt lại câu chữ từ tập sự thật đã xác minh (`facts_block`), giúp giảm thiểu ảo giác số liệu (hallucination) trong miền tài chính.
- **Khả năng chịu lỗi (Graceful Fallback):** Hệ thống vẫn hoạt động khi thiếu API key hoặc dịch vụ ngoài lỗi (BM25 fallback khi thiếu HF key, Hybrid RRF fallback khi reranker lỗi, Zero-LLM deterministic report khi không có Ollama/Gemini).

---

## 2. Sơ đồ kiến trúc tổng thể

```mermaid
flowchart TD
    subgraph S1["1. Thu thập & Lập lịch"]
        SRC["Nguồn dữ liệu: 24HMoney, Vietstock, TradingView, World Market"]
        CRAWL["Crawler (bot-collect-data/crawl_raw_data.py)"]
        SCHED["Celery Beat + Redis (hourly ticker / daily news)"]
        RAW["data/raw (html, text, csv, pdf, images, metadata)"]
        SRC --> CRAWL --> RAW
        SCHED --> CRAWL
    end

    subgraph S2["2. Xử lý dữ liệu"]
        PROC["app/processing (PyMuPDF, structure parser, token chunking)"]
        PROCESSED["data/processed (text, chunks.jsonl, manifest, q&a.json)"]
        RAW --> PROC --> PROCESSED
    end

    subgraph S3["3. Indexing & Hybrid Retrieval"]
        EMB["app/embeddings.py (HF API: BAAI/bge-m3, 1024d)"]
        CACHE["app/embedding_cache.py (SQLite cache)"]
        QDRANT["Qdrant Vector DB (Cosine)"]
        BM25["app/keyword_search.py (BM25)"]
        RRF["app/retriever.py (Hybrid RRF: 0.65/0.35, k=60)"]
        RERANK["app/reranker.py (HF Router API: bge-reranker-v2-m3)"]
        PROCESSED --> EMB --> QDRANT
        EMB <--> CACHE
        PROCESSED --> BM25
        QDRANT --> RRF
        BM25 --> RRF --> RERANK
    end

    subgraph S4["4. Deterministic Single-Agent & Tools"]
        AGENT["app/agent.py (Rule-based Intent Router)"]
        T1["MarketSnapshotTool"]
        T2["TechnicalAnalysisTool"]
        T3["FinancialReportTool"]
        T4["NewsAndEventsTool"]
        T5["IntermarketMacroTool"]
        FACTS["Facts Context (Dữ liệu đã xác minh)"]
        AGENT --> T1 & T2 & T3 & T4 & T5
        RAW --> T1 & T2 & T5
        RERANK --> T3 & T4
        T1 & T2 & T3 & T4 & T5 --> FACTS
    end

    subgraph S5["5. AI Brain 3 tầng (app/llm.py)"]
        B1["Ưu tiên 1: Local Ollama (gemma3:4b, temp=0.2)"]
        B2["Ưu tiên 2: Gemini Cloud (google-genai)"]
        B3["Ưu tiên 3: Zero-LLM Deterministic Fallback"]
        FACTS --> B1 --> B2 --> B3
    end

    subgraph S6["6. UI, Observability & Evaluation"]
        UI["Streamlit Chatbot (app/streamlit_app.py)"]
        MM["Multimodal Artifacts (app/multimodal.py)"]
        DASH["Dashboard (app/pages/1_Dashboard.py)"]
        LOG["Interaction Logs (chatbot_interactions.jsonl)"]
        EVAL["Evaluation (app/evaluate.py + DeepEval)"]
        B1 & B2 & B3 --> UI
        RAW --> MM --> UI
        UI --> LOG --> DASH
        EVAL --> DASH
    end
```

---

## 3. Chi tiết các tầng kiến trúc & Module chính

### 3.1. Thu thập & Lập lịch (`bot-collect-data/`)

- **`crawl_raw_data.py`**: Thu thập dữ liệu đa định dạng (HTML, text dump, CSV bảng/timeseries, PDF báo cáo phân tích/tài chính, ảnh chụp chart TradingView qua Playwright, metadata JSON) lưu vào `data/raw/`.
- **`celery_app.py` & `tasks.py`**: Lập lịch crawl và index tự động qua **Celery + Redis** (`Asia/Ho_Chi_Minh`):
  - `crawl_default_tickers_and_index`: chạy mỗi **1 giờ**.
  - `crawl_market_news_and_index`: chạy mỗi **1 ngày**.
- **`app/prune_raw_runs.py`**: Công cụ dọn dẹp các phiên bản artifact raw cũ, giữ lại `N` bản mới nhất cho từng loại tài liệu.

### 3.2. Xử lý dữ liệu (`app/processing/`)

- **`documents.py`**: Quét `data/raw`, chuẩn hóa thành `RawDocument` và gắn metadata (`url`, `artifact_path`, `source`). Bỏ qua `.html` nếu đã có `.txt` dump tương ứng.
- **`readers.py`**: Đọc nội dung theo định dạng — CSV thành bảng text, PDF có text layer bằng **PyMuPDF (`fitz`)**, ảnh rời tạo placeholder text.
- **`structures.py`**: Phân tích cấu trúc văn bản thành các block (`heading`, `table`, `widget`, `paragraph`).
- **`chunking.py`**: Cắt block theo token budget (`CHUNK_SIZE=1200`, `CHUNK_OVERLAP=180`), bảo toàn `structure_type`, `heading_path` và metadata nguồn.
- **`outputs.py` & `app/qa_suggestions.py`**: Ghi `data/processed/text`, `chunks/{ticker}/chunks.jsonl`, `metadata/manifest.json` và đồng bộ `documents/Q&A.md` sang `data/processed/q&a.json`.

### 3.3. Indexing & Hybrid Retrieval

- **`app/embeddings.py`**: Chỉ sử dụng API qua `huggingface_hub.InferenceClient` (provider `hf_api`, đã tắt local embedding), mặc định `BAAI/bge-m3` (**1024 chiều**), có retry/backoff, mean pooling và L2-normalize.
- **`app/embedding_cache.py`**: Cache embedding cục bộ bằng **SQLite** (`data/processed/embedding_cache.sqlite3`) theo khóa SHA-256 `(provider, model, dim, api_url, text)` để giảm chi phí gọi API khi re-index.
- **`app/vector_store.py`**: Quản lý Qdrant collection (`stockqa_chunks`, `Distance.COSINE`), upsert theo batch, hỗ trợ filter theo `ticker` và chuẩn hóa scope `market`.
- **`app/keyword_search.py`**: Truy xuất từ khóa bằng BM25 từ processed chunks.
- **`app/retriever.py`**: **Hybrid Retrieval** kết hợp Dense (Qdrant) và BM25 bằng **Reciprocal Rank Fusion (RRF)** với trọng số `dense=0.65`, `keyword=0.35`, `rrf_k=60`. Tự động fallback sang BM25 khi thiếu `HF_API_KEY` hoặc Qdrant lỗi.
- **`app/reranker.py`**: Gọi **Hugging Face Router API** (`BAAI/bge-reranker-v2-m3`), chuẩn hóa điểm bằng `sigmoid`, có retry/backoff và auto-fallback về thứ hạng Hybrid RRF khi thiếu key hoặc API không khả dụng.
- **`app/context_compression.py`**: Nén ngữ cảnh dạng extractive theo độ liên quan câu/số liệu (được dùng trong helper RAG `app/rag.py`).

### 3.4. Deterministic Single-Agent & Tools

- **`app/agent.py` (`DeterministicAgent`)**: Điểm điều phối chính khi trả lời câu hỏi (gọi từ `answer_question_stream` trong `app/rag.py`). Phân loại intent bằng rule tất định thành 6 nhóm: `technical`, `macro`, `financial`, `news`, `snapshot`, `summary`.
- **`app/tools.py`**: 5 công cụ tất định thu thập sự thật và nguồn trích dẫn:
  1. `MarketSnapshotTool` (`app/market_snapshot.py`): Giá hiện tại, biến động, trần/sàn/tham chiếu, khối lượng, giao dịch khối ngoại từ CSV snapshot mới nhất.
  2. `TechnicalAnalysisTool` (`app/technical_analysis.py`): Tính toán toán học từ chuỗi nến OHLCV (`SMA20`, `SMA50`, `RSI14`, `MACD`, `Bollinger Bands`).
  3. `FinancialReportTool`: Truy xuất chunk báo cáo tài chính/phân tích qua `hybrid_retrieve`.
  4. `NewsAndEventsTool`: Truy xuất tin tức doanh nghiệp, sự kiện và cổ tức qua `hybrid_retrieve`.
  5. `IntermarketMacroTool` (`app/intermarket.py`): Tra cứu bối cảnh liên thị trường/vĩ mô (Dow Jones, S&P 500, Dầu, Vàng, DXY).
- **`app/rag.py`**: Giữ các hàm chuẩn hóa citation (`format_answer_citations`, `friendly_source_label`), helper RAG context và ủy quyền luồng streaming sang `DeterministicAgent`.

### 3.5. AI Brain 3 tầng & Runtime Auth

- **`app/llm.py` (`LLMBrain`)**: Hỗ trợ chế độ `auto`, `ollama`, `gemini`, `deterministic`:
  1. **Ưu tiên 1 — Local Ollama:** Gọi `gemma3:4b` tại `http://localhost:11434` (`temperature=0.2`, streaming).
  2. **Ưu tiên 2 — Gemini Cloud:** Gọi qua `google-genai` (mặc định `GEMINI_MODEL=gemini-3.5-flash-lite`, hỗ trợ đổi model từ UI).
  3. **Ưu tiên 3 — Deterministic Fallback:** Xuất báo cáo có cấu trúc trực tiếp từ `ToolResult` khi không có LLM khả dụng.
- **`app/runtime_auth.py`**: Quản lý BYOK (Bring Your Own Key) bằng `ContextVar` cho từng session (`GEMINI_API_KEY`, `HF_API_KEY`, `GEMINI_MODEL`), hỗ trợ khóa `REQUIRE_USER_API_KEYS=true` khi triển khai công khai.

### 3.6. Giao diện, Observability & Evaluation

- **`app/streamlit_app.py`**: Giao diện chatbot streaming, hỗ trợ **multi-turn ticker resolution** (kế thừa mã cổ phiếu từ lịch sử hội thoại), sidebar câu hỏi gợi ý và chọn backend AI / nhập API key.
- **`app/multimodal.py` & `app/ui.py`**: Hiển thị trực tiếp biểu đồ TradingView, bảng CSV và tệp PDF liên quan kèm liên kết nguồn gốc và cảnh báo miễn trừ trách nhiệm.
- **`app/pages/1_Dashboard.py` & `app/observability.py`**: Ghi log mọi tương tác vào `data/logs/chatbot_interactions.jsonl`; hiển thị inventory dữ liệu raw/processed, latency, source count và kết quả đánh giá.
- **`app/evaluate.py`**: Chạy đánh giá end-to-end 8 metrics (Retrieval, Generation, Finance, Performance) và xuất báo cáo JSON/Markdown vào `data/evaluation/reports/`.
- **`app/pipeline.py`**: CLI điều phối `collect`, `index`, `chat` và `all`.

---

## 4. Luồng xử lý chính

### Luồng Offline (Indexing Pipeline)

```text
python -m app.pipeline all
  -> Start Qdrant (Docker Compose)
  -> Crawl raw data (24HMoney / Vietstock / TradingView) -> data/raw/
  -> Sync documents/Q&A.md -> data/processed/q&a.json
  -> Parse (PyMuPDF + structure parser) & token chunking -> data/processed/chunks/
  -> Embed qua HF API (BAAI/bge-m3, SQLite cache) -> Upsert Qdrant
```

### Luồng Online (Query Flow)

```text
User Question (Streamlit)
  -> Resolve ticker (trực tiếp hoặc từ lịch sử hội thoại)
  -> DeterministicAgent.classify_intent()
  -> Chạy các Tools tất định (Snapshot / TA / Financial / News / Macro)
     └─ Financial & News gọi hybrid_retrieve (Qdrant + BM25 -> RRF -> HF Reranker)
  -> Gom facts_block + unique_sources
  -> LLMBrain.stream_polish() (Ollama gemma3:4b -> Gemini Cloud -> Deterministic Fallback)
  -> Stream câu trả lời + format citations + hiển thị biểu đồ/CSV/PDF + ghi interaction log
```

---

## 5. Tech Stack & Hạ tầng triển khai

| Lớp | Công nghệ chính |
| --- | --- |
| Ngôn ngữ & Runtime | Python 3.11, `uv` |
| UI & Dashboard | Streamlit, `streamlit-extras` |
| Thu thập & Lập lịch | Playwright (Chromium), Celery, Redis 7 |
| Xử lý dữ liệu | PyMuPDF (`fitz`), custom structure parser & token chunker |
| Vector DB & Search | Qdrant (`v1.12.1`, Cosine), `rank-bm25` |
| Embedding & Reranker | HF Inference API (`BAAI/bge-m3` 1024d), SQLite cache, HF Router API (`BAAI/bge-reranker-v2-m3`) |
| LLM & Agent | Deterministic Single-Agent, Ollama (`gemma3:4b`), Google Gemini (`google-genai`) |
| Đánh giá | `app/evaluate.py`, DeepEval (LLM-as-a-Judge) |
| Triển khai | Docker Compose (`qdrant`, `redis`, `app`), GitHub Actions -> Hugging Face Spaces |

- **Triển khai cục bộ (`docker-compose.yml`):** Gồm 3 dịch vụ `qdrant` (6333/6334), `redis` (6379) và `app` (8501), mount `./data:/workspace/data`.
- **CI/CD (`.github/workflows/deploy-hf-space.yml`):** Tự động đóng gói `app/`, `assets/`, `documents/` cùng `hf-space/` và đẩy lên Hugging Face Space khi push vào nhánh `main`.

---

## 6. Đánh giá hệ thống & Hạn chế hiện tại

### Kết quả đánh giá gần nhất

Nguồn: `data/evaluation/reports/evaluation_report_20260619T134817Z.md` (`top_k=5`, `9` strict cases, DeepEval model `gemini-2.5-flash`).

| Nhóm | Metric | Giá trị | Ghi chú |
| --- | --- | --- | --- |
| Retrieval | MRR | `1.0` | Thứ hạng chunk đúng đầu tiên |
| Retrieval | Recall@5 | `0.611` | Tỷ lệ evidence kỳ vọng trong top-5 |
| Retrieval | Precision@5 | `0.667` | Tỷ lệ chunk liên quan trong top-5 |
| Retrieval | Hit Rate@5 | `0.778` | Tỷ lệ câu hỏi có ít nhất 1 hit đúng |
| Generation | Faithfulness | `0.774` | Mức độ bám sát context (DeepEval) |
| Generation | Answer Relevancy | `0.674` | Mức độ đúng trọng tâm (DeepEval) |
| Finance | Citation Accuracy | `0.889` | Trên 9 cases |
| Finance | Numerical Accuracy | `0.5` | Mới đo trên 1 case có reference số liệu |
| Performance | Retrieval P95 / Answer P95 | `50.77s` / `82.45s` | `0` failures; artifact lookup P95 `38.75ms` |

### Hạn chế hiện tại & Hướng cải thiện

1. **Chưa OCR PDF scan và chưa có image embedding:** PyMuPDF chỉ trích xuất được text layer có sẵn; ảnh chart TradingView hiện dùng để hiển thị trực quan trên UI và lưu placeholder text trong index.
2. **Độ trễ phụ thuộc API bên ngoài:** Embedding và reranker đều gọi Hugging Face API; độ trễ P95 ở lần chạy eval gần nhất còn cao (`~50.8s` retrieval, `~82.5s` answer). Cần tối ưu timeout/batch hoặc cache thêm ở tầng truy vấn.
3. **Bộ eval ground-truth còn nhỏ:** Mới có `9` strict cases và chỉ `1` case có kiểm tra `expected_numbers`. Cần mở rộng bộ test cho đủ 3 mã và các câu hỏi vĩ mô/so sánh.
4. **Chưa có runtime numerical verifier sau bước LLM polish:** Dù dữ liệu đầu vào đã được xác thực 100% bởi deterministic tools, hệ thống chưa có bộ kiểm tra đối chiếu tự động từng con số trong output của LLM trước khi trả về người dùng.
5. **Trùng lặp nguồn khi crawl nhiều mốc thời gian:** Nhiều bản PDF giống nhau ở các timestamp khác nhau cùng xuất hiện trong top-k retrieval (thấy rõ ở báo cáo eval `2026-06-19`), cần dedup theo nội dung hoặc ưu tiên bản mới nhất khi index.
