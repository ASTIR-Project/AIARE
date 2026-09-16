from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import shutil
import os
from pathlib import Path
import uuid
import json
import re
from datetime import datetime, timezone
from dotenv import load_dotenv

# Load environment variables from .env file BEFORE any internal imports
load_dotenv(dotenv_path=Path(__file__).parent / ".env", override=True)
load_dotenv(dotenv_path=Path(__file__).parent.parent / ".env", override=True)

# Internal Imports
from backend.agents.router import route_query
from backend.agents.workflows import app_workflow
from backend.rag.ingestion import ingest_document
from backend.rag.retrievers import rrf_retriever
from backend.plugins.plugin_manager import plugin_manager

app = FastAPI(title="AI Requirements Engineering", version="0.1.0")

# CORS setup
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Startup Hook
@app.on_event("startup")
def startup_event():
    plugin_manager.load_plugins()
    print("AI Requirements Engine started with RAG and Plugins.")

@app.get("/")
@app.get("/ui")
def serve_ui():
    index_path = Path(__file__).parent.parent / "frontend" / "index.html"
    if index_path.exists():
        return FileResponse(index_path)
    return {"message": "AI Requirements Engineering Agent API is running"}

@app.get("/api/domains")
def get_technical_domains():
    """Returns list of existing technical domains and document counts."""
    domain_map = {"general": 0}
    data_path = Path("data")
    if data_path.exists():
        for d in data_path.iterdir():
            if d.is_dir():
                doc_count = sum(1 for f in d.iterdir() if f.is_file() and not f.name.endswith(".json"))
                domain_map[d.name.lower()] = doc_count

    if hasattr(rrf_retriever, "parent_documents"):
        for doc in rrf_retriever.parent_documents.values():
            td = doc.metadata.get("technical_domain")
            if td and td.lower() not in domain_map:
                domain_map[td.lower()] = 0

    return {
        "domains": [
            {"name": name, "doc_count": count}
            for name, count in sorted(domain_map.items())
        ]
    }

class QueryRequest(BaseModel):
    query: str
    use_judge: bool = False
    technical_domain: str = "general"

@app.post("/api/ask")
def ask_agent(request: QueryRequest):
    """
    Main endpoint for the Multi-Agent framework.
    1. Pre-process via LLM routing map.
    2. Execute LangGraph workflow (RAG + Agent logic).
    """
    if not request.query.strip():
        raise HTTPException(status_code=400, detail="Query cannot be empty.")

    try:
        # 1. Routing Decision
        decision = route_query(request.query)
        plan = list(decision.execution_plan) if decision.execution_plan else [decision.domain]

        # 2. Invoke Graph
        initial_state = {
            "query": request.query,
            "domain": decision.domain,
            "technical_domain": request.technical_domain,
            "documents": [],
            "response": {},
            "agent_responses": {},
            "executed_domains": [],
            "execution_plan": plan,
            "use_judge": request.use_judge,
        }

        result_state = app_workflow.invoke(initial_state)

        executed = result_state.get("executed_domains", [])
        primary_domain = ", ".join(executed) if executed else decision.domain

        output = {
            "domain": primary_domain,
            "confidence": decision.confidence,
            "executed_domains": executed,
            "agent_responses": result_state.get("agent_responses", {}),
            "response_markdown": result_state.get("response_markdown", ""),
            "retrieved_docs_count": len(result_state.get("documents", [])),
            "judge_decision": result_state.get("judge_decision"),
            "retries": result_state.get("retry_count", 0),
        }
        
        if output["judge_decision"] == "FAIL":
            output["judge_feedback"] = result_state.get("feedback", "")

        # Print full pipeline execution summary to the terminal
        print(f"\n{'#'*30} [PIPELINE EXECUTION COMPLETE] {'#'*30}")
        print(f"Query: {request.query}")
        print(f"Domain: {output['domain']} (Confidence: {output['confidence']}) | Retrieved Context Chunks: {output['retrieved_docs_count']}")
        print(f"Executed Agent Sequence: {output['executed_domains']}")
        if output.get("judge_decision"):
            print(f"Judge Decision: {output['judge_decision']} (Retries: {output['retries']})")
        print("\n--- Aggregated Agent Responses JSON ---")
        print(json.dumps(output["agent_responses"], indent=2, ensure_ascii=False))
        print(f"{'#'*86}\n")
            
        return output

    except Exception as e:
        print(f"\n[ERROR] Request failed: {e}\n")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/ingest")
def upload_document(
    file: UploadFile = File(...),
    technical_domain: str = Form(...)
):
    """
    Endpoint for Google RAG style document ingestion focusing heavily on Excel tables.
    """
    # Sanitize technical_domain to prevent path traversal
    technical_domain = re.sub(r'[^a-zA-Z0-9_-]', '', technical_domain)
    if not technical_domain:
        technical_domain = "default"
        
    data_dir = os.path.join("data", technical_domain)
    os.makedirs(data_dir, exist_ok=True)
    
    safe_name = Path(file.filename).name
    ext = Path(safe_name).suffix.lower()

    allowed_exts = {".pdf", ".docx", ".txt", ".xlsx", ".xls", ".csv"}
    if ext not in allowed_exts:
        raise HTTPException(status_code=400, detail="Unsupported file type.")

    # Prefix with UUID to prevent naming collisions while keeping the file identifiable
    file_path = os.path.join(data_dir, f"{uuid.uuid4()}_{safe_name}")
    
    try:
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
            
        documents = ingest_document(file_path, original_filename=safe_name)
        
        if not documents:
            raise HTTPException(status_code=400, detail="Failed to parse document.")
            
        stored_filename = Path(file_path).name
        for doc in documents:
            doc.metadata["technical_domain"] = technical_domain
            doc.metadata["stored_filename"] = stored_filename
            
        rrf_retriever.add_documents(documents)
        metadata = {
            "stored_filename": stored_filename,
            "original_filename": safe_name,
            "upload_time": datetime.now(timezone.utc).isoformat(),
            "chunk_count": len(documents),
            "file_type": ext,
            "technical_domain": technical_domain,
            "ingestion_status": "success"
        }
        
        meta_path = os.path.join(data_dir, f"{stored_filename}.json")
        with open(meta_path, "w") as meta_file:
            json.dump(metadata, meta_file, indent=4)
        
        return {
            "status": "success", 
            "chunks_added": len(documents), 
            "file": safe_name
        }
        
    except Exception as e:
        # Only delete the physical file if ingestion completely fails
        if os.path.exists(file_path):
            os.remove(file_path)
        raise e

@app.get("/api/health")
def api_health():
    return {"status": "ok", "message": "AI Requirements Engineering Agent API is running"}
