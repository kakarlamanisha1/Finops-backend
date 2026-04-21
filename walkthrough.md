# FinOps Intelligence Platform — Architecture Handbook

---

## 1. System Overview

```mermaid
flowchart TD
    subgraph INGEST ["📧 Layer 1 — Email Ingestion"]
        A["Microsoft 365 Mailbox\nassist@forgebyte.ai"] -->|"Graph API\nDelta Query every 5 min"| B["GraphEmailMonitor\ngraph_monitor.py"]
        B -->|"Subject filter:\nreport / invoice / revenue / bu"| C["Attachment Downloaded\ndata/attachments/"]
    end

    subgraph EXTRACT ["🔍 Layer 2 — Multimodal Extraction"]
        C --> D["DocProcessor\ndoc_processor.py"]
        D -->|".xlsx / .csv"| E1["pandas\nTabular read"]
        D -->|".pdf text layer"| E2["pdfplumber\nTable extraction"]
        D -->|".pdf embedded images"| E3["PyMuPDF\nExtract image bytes"]
        D -->|".png / .jpg"| E4["ImageAnalyzer\nOpenCV rules only"]
        E3 --> E4
        E4 -->|"CHART_GRAPH\naxis lines detected"| E5["Gemini 2.0 Flash\nVision extraction"]
        E4 -->|"TEXT_DOCUMENT\ndense contours"| E6["PaddleOCR\nLocal free"]
        E6 -->|"OCR garbage?\n< 15 chars"| E5
    end

    subgraph ETL ["⚙️ Layer 3 — Adaptive ETL"]
        E1 & E2 & E5 & E6 --> F["FinancialPipeline.refine_data()\npipeline.py"]
        F -->|"Column mapping\ninvoice amount → Net_Revenue"| G1["Type coercion\nSAR 5,400 → 5400.0"]
        G1 -->|"Date normalize\n01/05/24 → 2024-05-01"| G2["Deduplication\nDate + BU_ID keep last"]
        G2 --> H["db.upsert_raw()\n{prefix}_raw table"]
    end

    subgraph INTEL ["🧠 Layer 4 — Intelligence Engine"]
        H -->|"pipeline.analyse_business()"| I1["XGBoost Forecaster\n3-month projection"]
        I1 --> I2["KPI Engine\nEBITDA · DSO · DPO\nNet Cash Flow · Working Capital"]
        I2 --> I3["Anomaly Detector\nTravel Spike · Negative WC\nRevenue Miss"]
        I3 --> I4["AI Narrative\nRule-based CFO summary"]
        I4 -->|"Verified actuals"| DB1["{prefix}_insights"]
        I4 -->|"AI projections"| DB2["{prefix}_forecasts"]
    end

    subgraph CHAT ["🤖 Layer 5 — SQLRAG Chatbot"]
        DB1 & DB2 -->|"SELECT only"| J["RagEngine\nrag_engine.py"]
        J --> K["AWS Bedrock\nmeta.llama3-70b-instruct-v1:0\nap-south-1 Mumbai"]
        K --> L["POST /chat\nFastAPI"]
        L --> M["ChatPage.jsx\nChatbotWidget.jsx"]
    end
```

---

## 2. Document Extraction Routing (Rule-Based, No Vision for Classification)

```mermaid
flowchart TD
    IN["Attachment arrives"] --> T{File type?}

    T -->|".xlsx / .csv"| R1["pandas.read_excel / read_csv\n→ raw records"]
    T -->|".docx"| R2["python-docx table reader\n→ raw records"]
    T -->|".pdf"| PDF["pdfplumber\ntext layer extraction"]

    PDF -->|"Tables found"| R3["pdfplumber rows\n→ raw records"]
    PDF -->|"No text layer\nscanned PDF"| IMG_EXT["PyMuPDF\nextract page as image bytes"]
    PDF -->|"Embedded chart images"| IMG_EXT

    T -->|".png / .jpg"| CLASSIFY

    IMG_EXT --> CLASSIFY["ImageAnalyzer.classify_locally()\nOpenCV only — zero API calls"]

    CLASSIFY -->|"width/height < 350px"| OCR["PaddleOCR\nlocal, free"]
    CLASSIFY -->|"Hough lines: H≥1 + V≥1\naxis intersection found"| GEM["Gemini 2.0 Flash\nprocess_image_cognitively()"]
    CLASSIFY -->|"contours > 1500\ndense text"| OCR

    OCR -->|"Quality check\n_is_ocr_garbage()"| QC{Garbage?}
    QC -->|"No — clean text"| R4["OCR text record"]
    QC -->|"Yes — < 15 chars\nor symbol noise"| GEM

    GEM --> R5["Structured financial\nrecords from chart"]
    R1 & R2 & R3 & R4 & R5 --> ETL["ETL Pipeline"]
```

---

## 3. SQLRAG Chatbot — Full Request Lifecycle

```mermaid
sequenceDiagram
    participant U as User (Browser)
    participant FE as ChatPage.jsx
    participant API as FastAPI /chat
    participant RAG as RagEngine
    participant GUARD as Intent Guard
    participant LLM as Llama 3 70B (Bedrock)
    participant DB as finops.db (SQLite)

    U->>FE: Types question + presses Enter
    FE->>API: POST /chat {message, session_id}

    API->>RAG: rag.ask(message, session_id)
    RAG->>GUARD: _has_mutating_intent(question)

    alt Write intent detected (update/delete/modify)
        GUARD-->>API: Clean refusal message
        API-->>FE: {answer: "I'm read-only...", status: "blocked"}
        FE-->>U: Friendly message, no table, no chart
    else Read intent — proceed
        RAG->>RAG: Load session history (last 6 turns)
        RAG->>LLM: Prompt 1: Generate SQL\n+ schema + UNION ALL template + history
        LLM-->>RAG: Raw SQL text (may contain prose)
        RAG->>RAG: _extract_sql() → strips prose, finds SELECT
        RAG->>DB: Execute SELECT (read-only)
        DB-->>RAG: Rows + column names
        RAG->>LLM: Prompt 2: Explain results\n+ prior conversation + data
        LLM-->>RAG: CFO narrative
        RAG->>RAG: _append_history(session_id, Q, A)
        RAG->>RAG: _recommend_viz() → bar/line/pie/table
        RAG-->>API: {answer, sql, data, thought_steps, visualization}
        API-->>FE: Full response JSON
        FE-->>U: AI bubble + Data table/chart toggle + CoT accordion
    end
```

---

## 4. Session Memory — How History and Session ID Work

### Concept

```
Each browser surface has its own isolated memory:

  ChatPage.jsx  →  session_id = "chat-page"   ──┐
  ChatbotWidget →  session_id = "widget"       ──┼─→ RagEngine._history dict
  (future tabs) →  session_id = "tab-xyz"     ──┘

No session shares memory with another. Each is independent.
```

### Memory Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Empty: First question in session
    Empty --> Turn1: Q1 answered → saved
    Turn1 --> Turn2: Q2 answered → saved
    Turn2 --> TurnN: ...up to 6 turns
    TurnN --> TurnN: 7th turn → oldest dropped (sliding window)
    TurnN --> Empty: User clicks Clear\nDELETE /chat/session/{id}
```

### What "History" Contains

```
_history["chat-page"] = [
  { "q": "Which BU is underperforming?",      "a": "BU-3 missed target by 18%..." },
  { "q": "Show me their EBITDA trend.",        "a": "BU-3 EBITDA dropped from..." },
  { "q": "What about cash flow?",              "a": "Net Cash Flow for BU-3 is..." },
  ...max 6 pairs...
]
```

### How It Resolves Pronouns

| User says | Llama understands (via history) |
|---|---|
| "What about that BU?" | → the last BU mentioned = BU-3 |
| "Show the same period" | → Date range from previous query |
| "Compare it to target" | → "it" = the metric just discussed |
| "Now show Energy instead" | → Switch to Energy BU's table |

### History in the SQL Prompt

```
CONVERSATION HISTORY:
Turn 1:
  User: Which BU has the worst DSO?
  Assistant: BU-2 has the highest DSO at 48 days...

Turn 2:
  User: Show me their revenue trend.
  ← Llama knows "their" = BU-2 → queries bu_2_insights
```

### Session Clear Flow

```
User clicks "Clear" in UI
  ├─ Frontend: setMessages([WELCOME_MESSAGE])    ← UI reset
  └─ Frontend: DELETE /chat/session/chat-page   ← Server memory wiped
       └─ rag.clear_session("chat-page")
            └─ self._history.pop("chat-page")
```

---

## 5. Security Layers (Read-Only Enforcement)

| Layer | Where | What it blocks |
|---|---|---|
| **Intent Guard** | `RagEngine._has_mutating_intent()` | Question contains "update / delete / modify..." → clean refusal, zero LLM call |
| **SQL Prompt Rule** | Llama system prompt | "Only write SELECT queries. Never write UPDATE/DELETE/INSERT/DROP" |
| **API Keyword Ban** | `chat.py _is_read_only()` | Scans generated SQL for banned keywords before execution |
| **SQL Extractor** | `RagEngine._extract_sql()` | Strips any LLM prose, only executes the SELECT portion |
| **SQLite read mode** | `_execute_query()` | No user/password, WAL mode, no ATTACH permissions |

---

## 6. Environment Configuration

```env
# app/.env or root .env

# Microsoft Graph API (Email ingestion)
CLIENT_ID=...
CLIENT_SECRET=...
TENANT_ID=...
USER_EMAIL=assist@forgebyte.ai

# Gemini Vision (Chart/image extraction only)
GEMINI_API_KEY=...

# AWS Bedrock (Chatbot — Llama 3 70B)
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
AWS_REGION=ap-south-1          ← Mumbai
AWS_BEDROCK_MODEL_ID=meta.llama3-70b-instruct-v1:0
```

> [!NOTE]
> **Gemini ≠ Chatbot.** Gemini is only called when an image is classified as `CHART_GRAPH` by OpenCV rules. The chatbot (Llama 3 70B on Bedrock) never uses Gemini.

---

## 7. File Map

```
fb-finops-backend/
├── app/
│   ├── api/
│   │   ├── chat.py              ← POST /chat, DELETE /chat/session, GET /chat/suggested-prompts
│   │   └── ...
│   ├── core/
│   │   ├── rag_engine.py        ← SQLRAG: session memory, SQL gen, intent guard, CoT
│   │   ├── doc_processor.py     ← Rule-based routing: OCR vs Vision
│   │   ├── image_analyzer.py    ← OpenCV classifier (zero API calls)
│   │   ├── vision_engine.py     ← Gemini Vision (charts only)
│   │   ├── pipeline.py          ← Adaptive ETL: column map, type fix, dedup
│   │   ├── intelligence_engine.py ← XGBoost, KPIs, anomaly detection
│   │   └── graph_monitor.py     ← Microsoft Graph API delta polling
│   └── database/
│       └── db_manager.py        ← finops.db: upsert_raw, upsert_insights, _bu_registry

fb-finops-frontend/
└── src/
    ├── pages/
    │   └── ChatPage.jsx         ← Full chat UI: CoT accordion, table/chart toggle, prompts
    └── components/
        ├── chat/
        │   └── ChatbotWidget.jsx ← Floating FAB widget (shared FinSight branding)
        └── layout/
            └── MainLayout.jsx   ← Mounts widget on all pages except /chat
```
