# AIARE: AI-Assisted Requirements Engineering

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.100%2B-009688.svg)](https://fastapi.tiangolo.com/)
[![LangGraph](https://img.shields.io/badge/Orchestration-LangGraph-orange.svg)](https://github.com/langchain-ai/langgraph)
[![Standard](https://img.shields.io/badge/Standard-ISO%2FIEC%2FIEEE%2029148%3A2018-green.svg)](https://standards.ieee.org/ieee/29148/7297/)
[![License](https://img.shields.io/badge/License-MIT-lightgrey.svg)](LICENSE)

AIARE is an enterprise-grade multi-agent prototype designed to automate, streamline, and govern systems and software requirements engineering in accordance with **ISO/IEC/IEEE 29148:2018** and **INCOSE** guidelines. It also supports formal robotics planning synthesis via **PDDL 2.1**.

Built on **LangGraph**, **FastAPI**, and a **Hybrid Dense/Sparse RAG** architecture, AIARE transforms raw operational concepts, stakeholder documents, and datasheets into verifiable, traced, and mathematically grounded requirements specifications.

---

## Table of Contents

- [Key Features](#key-features)
- [System Architecture](#system-architecture)
- [Agent Catalog](#agent-catalog)
- [Project Structure](#project-structure)
- [Prerequisites & Installation](#prerequisites--installation)
- [Configuration](#configuration)
- [Running the Project](#running-the-project)
  - [1. Backend API](#1-backend-api)
  - [2. Interactive CLI](#2-interactive-cli)
  - [3. Web Dashboard](#3-web-dashboard)
- [API Reference](#api-reference)
- [RAG & Document Ingestion](#rag--document-ingestion)
- [ISO 29148 & Formal Models](#iso-29148--formal-models)
- [Security & Best Practices](#security--best-practices)

---

## Key Features

- **Multi-Agent Lifecycle Pipeline**: Orchestrates specialized agents for elicitation, analysis, two-tier specification, traceability, validation, impact assessment, and self-correcting evaluation.
- **Two-Tier ISO 29148 Specification**: Generates both:
  - **System Requirements Specification (SyRS)**: System-level capabilities, physical bounds, interfaces (`SYS-REQ-xxx`).
  - **Software Requirements Specification (SRS)**: Algorithmic, state-machine, and data-flow requirements directly allocated to parent SyRS (`SW-REQ-xxx`).
- **Verbatim Grounding & Anti-Hallucination**: Extracts exact text quotations and chunk identifiers from source material for strict evidentiary grounding.
- **Requirement Classification Continuity**: Seamlessly propagates classification labels (*Functional*, *Non-Functional*, *Constraint*, *Assumption*) from the Analysis stage into formal specifications.
- **PDDL 2.1 Planning Synthesis**: Generates syntactically validated PDDL domain and problem definitions ready for automated planners (e.g., Fast Downward).
- **Hybrid RAG with Reciprocal Rank Fusion (RRF)**: Combines dense vector retrieval (ChromaDB + Sentence Transformers) and sparse lexical retrieval (Rank-BM25) with domain isolation.
- **High-Throughput Fast Keyword Router**: Sub-millisecond regex dispatch for standard engineering intents with automatic fallback to an LLM router.
- **Reflective Judge Loop**: Automated quality gate scoring draft specifications for completeness, ambiguity, and traceability with autonomous retry capabilities.

---

## System Architecture

```mermaid
flowchart TD
    User([User / Client]) --> Router[Router Agent\nFast Regex + LLM Fallback]
    
    subgraph Ingestion & Knowledge Base
        Docs[Raw Documents\nPDF, Word, Excel, CSV] --> Ingest[Document Ingestion]
        Ingest --> Chroma[(ChromaDB\nDense Vectors)]
        Ingest --> BM25[(Rank-BM25\nSparse Index)]
        Chroma & BM25 --> RRF[RRF Hybrid Retriever]
    end

    Router -->|Execution Plan| StateGraph[LangGraph StateGraph Workflow]
    RRF -->|Retrieved Chunks| StateGraph

    subgraph Agent Pipeline
        Elicit[Elicitation Agent] --> Analysis[Analysis Agent]
        Analysis --> Spec[Specification Agent\nSyRS + SRS or PDDL]
        Spec --> Trace[Traceability Agent]
        Spec --> Valid[Validation Agent]
        Spec --> Impact[Impact Analysis Agent]
    end

    StateGraph --> AgentPipeline
    AgentPipeline --> Judge{Judge Agent\nEvaluation Loop}
    Judge -->|FAIL & Retries < Max| AgentPipeline
    Judge -->|PASS or N/A| FinalOutput[Consolidated Output\nMarkdown + Structured JSON]
    FinalOutput --> User
```

---

## Agent Catalog

| Agent | Responsibility | Output Artifacts |
|---|---|---|
| **Router** | Analyzes input prompt and creates multi-stage execution plan | `RouterDecision`, `execution_plan` |
| **Security** | Evaluates prompt safety and guards against prompt injections *(optional)* | `SecurityEvaluation` |
| **Elicitation** | Extracts user needs, operational scenarios, and candidate requirements | `ElicitationOutput` with verbatim quotes |
| **Analysis** | Classifies types, flags ambiguities, evaluates feasibility and cost | `AnalysisOutput`, requirement classifications |
| **Specification** | Synthesizes ISO 29148 SyRS (`SYS-REQ`) and SRS (`SW-REQ`) or PDDL 2.1 models | `SpecificationOutput`, `PDDLOutput` |
| **Traceability** | Generates downward trace matrix, dependency trees, and identifies coverage gaps | `TraceabilityOutput` |
| **Validation** | Scores compliance against ISO 29148 rules (0–100 scale) and flags defects | `ValidationOutput` |
| **Impact Analysis** | Evaluates blast radius, safety risks, and system ripple effects of changes | `ImpactOutput` |
| **Judge (Reflection)** | Evaluates output grounding, compliance, and scores confidence; triggers retries | `JudgeEvaluation` (PASS / FAIL) |

---

## Project Structure

```text
AIARE_Early_Prototype/
├── .env                       # Environment configuration (LLMs, API URLs, toggles)
├── .env.example               # Sanitized template for environment variables
├── .gitignore                 # Standard Git exclusion file
├── README.md                  # Project documentation
├── cli.py                     # Interactive terminal REPL application
├── data/                      # Domain-specific ingested documents
│   └── <domain_name>/
├── chroma_db/                 # Persistent ChromaDB vector store
├── frontend/
│   └── index.html             # Single-page web dashboard
└── backend/
    ├── main.py                # FastAPI server entry point
    ├── requirements.txt       # Python package dependencies
    ├── agents/
    │   ├── router.py          # Fast keyword & LLM routing engine
    │   └── workflows.py       # LangGraph multi-agent stategraph & execution loop
    ├── models/
    │   ├── core.py            # Core types and enumerations
    │   ├── llm_factory.py     # Multi-provider LLM factory (OpenWebUI, Ollama, Gemini, OpenAI)
    │   └── schemas.py         # Pydantic v2 data models & ISO 29148 schemas
    ├── prompts/               # Specialized system prompts for each agent
    │   ├── elicitation_prompt.py
    │   ├── analysis_prompt.py
    │   ├── specification_prompt.py
    │   ├── traceability_prompt.py
    │   ├── validation_prompt.py
    │   ├── impact_prompt.py
    │   ├── judge_prompt.py
    │   └── router_prompt.py
    └── rag/
        ├── ingestion.py       # Multi-format parsers (Excel tables, PDF, DOCX, CSV)
        └── retrievers.py      # Reciprocal Rank Fusion (Dense ChromaDB + Sparse BM25)
```

---

## Prerequisites & Installation

### 1. Prerequisites
- **Python**: 3.10, 3.11, or 3.12
- **LLM Provider**: One of the following:
  - Local/Remote **Ollama** or **OpenWebUI** instance (recommended: `qwen2.5:14b` or `qwen2.5:7b`)
  - **Google Gemini API** (`gemini-1.5-pro` or `gemini-1.5-flash`)
  - **OpenAI API** (`gpt-4o`, `gpt-4o-mini`)

### 2. Setup Virtual Environment

```bash
# Clone the repository
git clone https://github.com/<your-username>/<your-repo-name>.git
cd AIARE_Early_Prototype

# Create virtual environment
python -m venv .venv

# Activate virtual environment
# Windows (cmd/powershell):
.venv\Scripts\activate
# Linux/macOS:
source .venv/bin/activate

# Install dependencies
pip install -r backend/requirements.txt
```

---

## Configuration

Copy `.env.example` to `.env` and configure your credentials and engine settings:

```ini
# Global Default LLM Settings
LLM_PROVIDER_DEFAULT="openwebui"       # Options: openwebui, ollama, gemini, openai
LLM_MODEL_DEFAULT="qwen2.5:14b"
LLM_URL_DEFAULT="http://localhost:3000"
LLM_API_KEY_DEFAULT="your-api-key"

# OpenWebUI Auto-Auth (Optional)
OPENWEBUI_EMAIL="user@example.com"
OPENWEBUI_PASSWORD="your-password"

# Agent Specific Overrides
LLM_MODEL_JUDGE="qwen2.5:14b"
LLM_MODEL_ROUTER="qwen2.5:14b"

# Feature Toggles
ENABLE_SECURITY_AGENT="false"         # Skip security agent for faster queries
ENABLE_FAST_ROUTING="true"            # Enable <1ms regex keyword router bypass
```

---

## Running the Project

### 1. Backend API

Start the FastAPI application via Uvicorn:

```bash
uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

- API Base: `http://127.0.0.1:8000`
- Interactive OpenAPI Docs: `http://127.0.0.1:8000/docs`
- Health Check: `http://127.0.0.1:8000/api/health`

### 2. Interactive CLI

The AIARE command-line interface provides an interactive, stateful REPL to ingest engineering documents, configure parameters on the fly, and run complex multi-agent ISO 29148 workflows directly from your terminal.

#### Launching the CLI

```bash
python cli.py
```

Upon launch, you are presented with the interactive banner and a dynamic prompt displaying your current technical domain and judge reflection status:

```text
===========================================================================
      AI Requirements Engineering (AIARE) - Interactive Terminal
===========================================================================
Commands:
  /domain <name>       : Change technical domain (current: 'astir')
  /ingest <file_path>  : Ingest document (PDF, Excel, Word, TXT) into RAG
  /judge               : Toggle Judge-LLM self-reflection loop (ON/OFF)
  /clear               : Clear terminal screen
  /exit or /quit       : Exit the terminal session
===========================================================================

AIARE [astir | Judge: OFF] > 
```

---

#### CLI Commands Reference

| Command | Syntax | Description | Example |
|---|---|---|---|
| **Set / View Domain** | `/domain [<name>]` | Switches or displays the active technical domain namespace. All document ingestions and RRF vector searches are scoped to this domain. | `/domain robotics`<br>`/domain automotive`<br>`/domain` *(displays current)* |
| **Ingest Document** | `/ingest <path>`<br>*(alias: `/upload`)* | Ingests and parses technical documents into the active domain's ChromaDB and BM25 hybrid index. Supports `.pdf`, `.docx`, `.xlsx`, `.xls`, `.csv`, `.txt`. Paths with spaces can be wrapped in quotes. | `/ingest data/specs.pdf`<br>`/ingest "data/TIAGo Specs.xlsx"` |
| **Toggle Judge Loop** | `/judge` | Toggles the autonomous Judge-LLM quality evaluation loop (`ON`/`OFF`). When enabled, generated specifications are evaluated against ISO 29148 rules, scored for confidence, and automatically retried if checks fail. | `/judge` |
| **Clear Screen** | `/clear` | Clears the terminal screen and reprints the banner. | `/clear` |
| **Exit Session** | `/exit`, `/quit`, `exit`, `quit`, `q` | Safely terminates the interactive REPL session. | `exit` |

---

#### Step-by-Step CLI Walkthrough

##### Step 1: Set Technical Domain
Organize your project knowledge by switching to a dedicated domain partition:
```text
AIARE [astir | Judge: OFF] > /domain robotics
[CONFIG] Technical domain set to: 'robotics'
```

##### Step 2: Ingest Engineering Context Documents
Feed reference documentation, user stories, or datasheets into the hybrid RAG index:
```text
AIARE [robotics | Judge: OFF] > /ingest data/robotics/TIAGo_Fetch_and_Carry.pdf

[*] Parsing and ingesting 'TIAGo_Fetch_and_Carry.pdf' for domain 'robotics'...
[SUCCESS] Ingested 18 chunks into ChromaDB & BM25 index for domain 'robotics'.
```

##### Step 3: (Optional) Enable the Reflective Judge Loop
Activate automated self-reflection if you require rigorous quality gates and retry checks:
```text
AIARE [robotics | Judge: OFF] > /judge
[CONFIG] Judge reflection loop is now: ENABLED (will score and retry outputs)
```

##### Step 4: Run Engineering Prompts
Type any natural language engineering query directly without a slash prefix. AIARE's router detects intent and triggers the appropriate single or multi-stage pipeline:

- **Two-Tier ISO 29148 Specification (`SyRS` + `SRS`)**:
  ```text
  AIARE [robotics | Judge: ON] > Specify formal system and software requirements for autonomous navigation and object retrieval based on the ingested documents.
  ```
  *Automated execution:*
  1. **Router**: Automatically maps to `["elicitation", "analysis", "specification"]`.
  2. **Elicitation**: Extracts user needs and links source quotes from chunks.
  3. **Analysis**: Classifies into *Functional*, *Non-Functional*, *Constraint*, or *Assumption*.
  4. **Specification**: Generates ISO 29148 System Requirements (`SYS-REQ-xxx`) and derived Software Requirements (`SW-REQ-xxx`) with `allocated_from` links.
  5. **Judge**: Scores draft grounding and completeness; issues `PASS` or triggers correction.
  6. **Output**: Formatted Markdown and structured JSON presented in terminal.

- **Formal PDDL 2.1 Planning Model Synthesis**:
  ```text
  AIARE [robotics | Judge: OFF] > Generate a PDDL 2.1 domain and problem file for room-to-room fetch-and-carry tasks.
  ```

- **Downward Traceability Matrix (ISO 29148)**:
  ```text
  AIARE [robotics | Judge: OFF] > Generate a downward traceability matrix linking user needs to system requirements and software requirements.
  ```

- **Requirements Validation & Defect Scoring**:
  ```text
  AIARE [robotics | Judge: OFF] > Validate the system requirements against ISO 29148 quality rules and provide a compliance score.
  ```

### 3. Web Dashboard

Open `frontend/index.html` directly in any modern browser, or serve it using Python's static file server:

```bash
# Serve frontend on port 3000
python -m http.server 3000 --directory frontend
```
Then navigate to `http://localhost:3000` in your browser.

---

## API Reference

### `POST /api/ask`
Process an engineering query through the multi-agent pipeline.

**Request Body**:
```json
{
  "query": "Specify system and software requirements for autonomous fetch-and-carry tasks.",
  "use_judge": false,
  "technical_domain": "robotics"
}
```

**Response Body**:
```json
{
  "domain": "elicitation, analysis, specification",
  "confidence": 0.95,
  "executed_domains": ["elicitation", "analysis", "specification"],
  "agent_responses": {
    "elicitation": { "...": "..." },
    "analysis": { "...": "..." },
    "specification": {
      "summary": "...",
      "system_requirements": [
        {
          "id": "SYS-REQ-001",
          "level": "System",
          "classification": "Functional",
          "requirement_text": "The TIAGo robot shall...",
          "verification_method": "Demonstration",
          "acceptance_criteria": ["..."],
          "risk_classification": "Medium",
          "source_support": [...]
        }
      ],
      "software_requirements": [
        {
          "id": "SW-REQ-001",
          "level": "Software",
          "allocated_from": "SYS-REQ-001",
          "classification": "Functional",
          "requirement_text": "The navigation subsystem shall...",
          "verification_method": "Test",
          "acceptance_criteria": ["..."],
          "is_derived": true
        }
      ]
    }
  },
  "response_markdown": "# ISO 29148 Specification\n...",
  "retrieved_docs_count": 4,
  "judge_decision": "N/A",
  "retries": 0
}
```

### `POST /api/ingest`
Upload files (`.pdf`, `.docx`, `.xlsx`, `.csv`, `.txt`) to be parsed, chunked, and indexed under a specified domain.

### `GET /api/domains`
Returns a list of all indexed technical domains and their document chunk counts.

### `GET /api/health`
Health check status.

---

## RAG & Document Ingestion

AIARE features advanced document parsing tailored for technical engineering documentation:
- **Tabular Excel & CSV Extraction**: Preserves row/column hierarchies, headers, and coordinate locations rather than flattening them to unstructured text.
- **RRF (Reciprocal Rank Fusion)**: Balances exact lexical matches (e.g. acronyms, error codes, part numbers) with semantic embeddings:
  $$\text{RRF\_Score}(d) = \sum_{m \in M} \frac{1}{k + r_m(d)}$$
- **Technical Domain Namespacing**: Contexts for different projects or systems (e.g. `robotics`, `automotive`, `aerospace`) remain isolated to prevent cross-domain contamination.

---

## ISO 29148 & Formal Models

AIARE enforces strict rules per **ISO/IEC/IEEE 29148:2018**:
1. **Mandatory Modals**: Strict application of *"shall"* for binding requirements.
2. **Singular & Atomic**: Every requirement isolates one testable condition.
3. **Traceability Allocation**: Every Software Requirement (`SW-REQ`) explicitly links back to its parent System Requirement (`allocated_from: SYS-REQ-xxx`).
4. **Classification Preservation**: Classifications (*Functional*, *Non-Functional*, *Constraint*, *Assumption*) derived during Analysis are carried through to final specifications.
5. **Formal PDDL 2.1**: Translates functional requirements into formal AI planning domains with types, predicates, and actions.

---

## Security & Best Practices

- **Credentials**: Never commit `.env` or files containing API keys/passwords to GitHub. Use `.env.example` as a template.
- **Data Privacy**: ChromaDB vector stores and ingested document caches are stored locally (`chroma_db/` and `data/`). Add these paths to your `.gitignore`.
- **Fast Routing**: Keep `ENABLE_FAST_ROUTING="true"` in production for instant response routing.

---

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
