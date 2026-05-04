# FinSight Intelligence: Technical Blueprint & Architecture

## 1. System Architecture
The platform is built on a **Modular Microservices Architecture** to ensure sub-second response times and enterprise-grade security.

```mermaid
graph TD
    subgraph Frontend
        UI[React Dashboard/Chat]
    end

    subgraph Gateway_Layer
        GW[Nginx API Gateway: Port 8000]
        SC[Semantic Cache: Redis]
    end

    subgraph Microservices
        CORE[Core API: Port 8000 Internal]
        ING[Ingestion Service: Port 8001]
        INT[Intelligence RAG: Port 8002]
    end

    subgraph Data_Store
        DB[(PostgreSQL: 15-Alpine)]
    end

    UI -->|Unified Request| GW
    GW -->|Check Cache| SC
    GW -->|Route: /modules| CORE
    GW -->|Route: /upload| ING
    GW -->|Route: /chat| INT
    
    CORE & ING & INT -->|Persist/Query| DB
    ING -->|Sync Status| CORE
```

---

## 2. The Financial Intelligence Pipeline (End-to-End)

1.  **Ingestion**: The `GraphMonitor` scans Microsoft 365 for new financial attachments.
2.  **Parsing**: Documents (CSV/XLSX/PDF) are parsed. PII (Business Unit names) is immediately tokenized by the `PrivacyShield`.
3.  **Analytics**: Data is pushed to the `group_insights` table where KPIs are calculated.
4.  **Reasoning**: When a user asks a question, the `RagEngine` orchestrates:
    - **Intent Agent**: Detects if the user wants a Metric, a Risk, or a Forecast.
    - **Data Agent**: Generates secure SQL to fetch relevant context.
    - **Reasoning Agent**: Uses Llama 3 70B (via AWS Bedrock) to synthesize the answer.

---

## 3. Financial KPI Formula Library
The system uses standardized enterprise finance logic located in `db_manager.py` and `MetricAgent`.

| KPI | Formula | Purpose |
| :--- | :--- | :--- |
| **EBITDA** | `Net_Revenue - COGS - OpEx` | Measures core operational profitability. |
| **Revenue vs Target %** | `(Net_Revenue / Target_Revenue) * 100` | Tracks performance against AOP (Annual Operating Plan). |
| **DSO (Days Sales Out.)** | `(Average AR / Total Credit Sales) * Period Days` | Measures efficiency in collecting payments. |
| **CCC (Cash Conv. Cycle)** | `DIO + DSO - DPO` | Measures the time it takes to turn investment into cash. |
| **Margin Bridge** | `(Current Margin - Previous Margin) / Previous Margin` | Explains why profitability shifted between periods. |

---

## 4. AI & Machine Learning Integration

### A. Generative AI (LLM)
- **Engine**: Meta Llama 3 70B via **AWS Bedrock**.
- **Usage**:
    - **Text-to-SQL**: Translating natural language into secure database queries.
    - **Narrative Synthesis**: Converting raw numbers into "CFO Speak" (e.g., "Revenue is up, but DSO is lagging by 5 days").
    - **Conversational Memory**: Maintaining context over multiple chat turns.

### B. Statistical ML & Anomaly Detection
- **Method**: Z-Score and Standard Deviation analysis.
- **Logic**: The system flags any data point that is `> 2 Standard Deviations` from the rolling 12-month mean.
- **Usage**: Identifying "Leakage" in OpEx or sudden spikes in Travel Expenses.

### C. Semantic Caching
- **Engine**: Redis.
- **Logic**: Uses MD5 hashing of normalized query strings.
- **Benefit**: Reduces Bedrock API costs by ~60% and reduces latency from 3 seconds to <50ms for repeat questions.

---

## 5. Security & Masking Architecture
To protect sensitive Zamil Group data, the system implements a **Privacy Shield**:

1.  **Tokenization**: `Zamil_Management` becomes `ENTITY_A1B2` before reaching the LLM.
2.  **Unmasking**: The translation happens locally in the backend *after* the LLM has generated the logic, ensuring raw names never leave your VPC.
3.  **Read-Only Guard**: The AI is restricted to `SELECT` queries only. It cannot `DROP` or `DELETE` financial data.

---

## 6. Deployment Specs
- **Orchestrator**: Docker Compose (Multi-container).
- **Isolation**: Each microservice has its own resource limits and environment secrets.
- **Gateway**: Nginx handles SSL termination and internal load balancing.
