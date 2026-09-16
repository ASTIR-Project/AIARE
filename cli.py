import os
import sys
import json
from pathlib import Path
from dotenv import load_dotenv

# Ensure backend modules can be imported
sys.path.insert(0, str(Path(__file__).parent))
load_dotenv(dotenv_path=Path(__file__).parent / "backend" / ".env", override=True)
load_dotenv(dotenv_path=Path(__file__).parent / ".env", override=True)

from backend.agents.router import route_query
from backend.agents.workflows import app_workflow
from backend.rag.ingestion import ingest_document
from backend.rag.retrievers import rrf_retriever

def print_banner():
    print("\n" + "=" * 75)
    print("      AI Requirements Engineering (AIARE) - Interactive Terminal")
    print("=" * 75)
    print("Commands:")
    print("  /domain <name>       : Change technical domain (current: 'astir')")
    print("  /ingest <file_path>  : Ingest document (PDF, Excel, Word, TXT) into RAG")
    print("  /judge               : Toggle Judge-LLM self-reflection loop (ON/OFF)")
    print("  /clear               : Clear terminal screen")
    print("  /exit or /quit       : Exit the terminal session")
    print("=" * 75 + "\n")

def main():
    print_banner()
    
    technical_domain = "astir"
    use_judge = False
    
    while True:
        try:
            status_judge = "ON" if use_judge else "OFF"
            prompt_header = f"AIARE [{technical_domain} | Judge: {status_judge}] > "
            user_input = input(prompt_header).strip()
            
            if not user_input:
                continue
                
            if user_input.lower() in ["/exit", "/quit", "exit", "quit", "q"]:
                print("\nExiting AIARE Terminal. Goodbye!")
                break
                
            if user_input.startswith("/domain"):
                parts = user_input.split(maxsplit=1)
                if len(parts) > 1 and parts[1].strip():
                    technical_domain = parts[1].strip()
                    print(f"[CONFIG] Technical domain set to: '{technical_domain}'\n")
                else:
                    print(f"[CONFIG] Current technical domain: '{technical_domain}'\n")
                continue

            if user_input.startswith(("/ingest", "/upload")):
                parts = user_input.split(maxsplit=1)
                if len(parts) < 2 or not parts[1].strip():
                    print("[ERROR] Please provide a file path. Usage: /ingest <path/to/file.pdf>\n")
                    continue
                
                raw_path = parts[1].strip().strip('"').strip("'")
                target_path = Path(raw_path)
                if not target_path.exists():
                    print(f"[ERROR] File not found at: {raw_path}\n")
                    continue

                print(f"\n[*] Parsing and ingesting '{target_path.name}' for domain '{technical_domain}'...")
                try:
                    docs = ingest_document(str(target_path), original_filename=target_path.name)
                    if not docs:
                        print(f"[ERROR] No chunks extracted from {target_path.name}.\n")
                        continue

                    for d in docs:
                        d.metadata["technical_domain"] = technical_domain

                    rrf_retriever.add_documents(docs)
                    print(f"[SUCCESS] Ingested {len(docs)} chunks into ChromaDB & BM25 index for domain '{technical_domain}'.\n")
                except Exception as e:
                    print(f"[ERROR] Ingestion failed: {e}\n")
                continue
                
            if user_input.lower() == "/judge":
                use_judge = not use_judge
                state_str = "ENABLED (will score and retry outputs)" if use_judge else "DISABLED"
                print(f"[CONFIG] Judge reflection loop is now: {state_str}\n")
                continue
                
            if user_input.lower() == "/clear":
                os.system('cls' if os.name == 'nt' else 'clear')
                print_banner()
                continue
                
            # Process prompt with AIARE multi-agent engine
            print("\n" + "-" * 75)
            print(f"[*] Processing Query: \"{user_input}\"")
            print(f"[*] Technical Domain: {technical_domain} | Judge Loop: {use_judge}")
            print("-" * 75)
            
            # 1. Routing
            decision = route_query(user_input)
            plan = list(decision.execution_plan) if decision.execution_plan else [decision.domain]
            plan_str = f" | Execution Plan: {' -> '.join(plan)}" if len(plan) > 1 else ""
            print(f"[ROUTER] Target Domain: {decision.domain} (Confidence: {decision.confidence:.2f}{plan_str})")
            
            # 2. Invoke Graph
            initial_state = {
                "query": user_input,
                "domain": decision.domain,
                "technical_domain": technical_domain,
                "documents": [],
                "response": {},
                "agent_responses": {},
                "executed_domains": [],
                "execution_plan": plan,
                "use_judge": use_judge,
            }
            
            result_state = app_workflow.invoke(initial_state)
            
            executed = result_state.get("executed_domains", [])
            primary_domain = ", ".join(executed) if executed else decision.domain
            
            print("\n" + "#" * 75)
            print("                       FINAL PIPELINE RESULT")
            print("#" * 75)
            print(f"Executed Agents: {executed}")
            print(f"Retrieved Chunks: {len(result_state.get('documents', []))}")
            if use_judge:
                print(f"Judge Verdict: {result_state.get('judge_decision', 'N/A')} (Retries: {result_state.get('retry_count', 0)})")
            print("\n--- Final Rendered Output ---\n")
            print(result_state.get("response_markdown", "No markdown rendered."))
            print("#" * 75 + "\n")
            
        except KeyboardInterrupt:
            print("\n\nSession interrupted. Type 'exit' to quit or enter a new prompt.\n")
        except Exception as e:
            print(f"\n[ERROR] Failed to execute pipeline: {e}\n")

if __name__ == "__main__":
    main()
