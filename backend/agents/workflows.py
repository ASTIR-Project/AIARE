import os
import json
from langgraph.graph import StateGraph, START, END
from typing import TypedDict, Literal, Dict
from pydantic import BaseModel, Field
from langchain_core.documents import Document
from backend.models.schemas import (
    ElicitationOutput, AnalysisOutput, SpecificationOutput, PDDLOutput,
    PDDLDomainFile, PDDLProblemFile,
    TraceabilityOutput, ValidationOutput, ImpactOutput, GeneralOutput
)
from backend.rag.retrievers import rrf_retriever
from backend.models.llm_factory import get_llm
from backend.prompts.elicitation_prompt import ELICITATION_SYSTEM_PROMPT
from backend.prompts.analysis_prompt import ANALYSIS_SYSTEM_PROMPT
from backend.prompts.specification_prompt import SPECIFICATION_SYSTEM_PROMPT, PDDL_SYSTEM_PROMPT
from backend.prompts.traceability_prompt import TRACEABILITY_SYSTEM_PROMPT
from backend.prompts.validation_prompt import VALIDATION_SYSTEM_PROMPT
from backend.prompts.impact_prompt import IMPACT_SYSTEM_PROMPT
from backend.prompts.judge_prompt import JUDGE_SYSTEM_PROMPT
from backend.prompts.security_prompt import SECURITY_SYSTEM_PROMPT
from backend.prompts.router_prompt import ROUTER_SYSTEM_PROMPT

class AgentState(TypedDict):
    query: str
    is_secure: bool
    security_reason: str
    domain: str
    execution_plan: list[str]
    executed_domains: list[str]
    technical_domain: str
    documents: list[Document]
    response: Dict
    agent_responses: Dict[str, Dict]
    response_markdown: str
    retry_count: int
    stage_judge_attempts: int
    feedback: str
    judge_decision: Literal["PASS", "FAIL", "N/A", ""]
    judge_confidence: float
    use_judge: bool
    highest_risk: str
    requires_human_approval: bool

class JudgeEvaluation(BaseModel):
    decision: Literal["PASS", "FAIL"]
    feedback: str = Field(description="Detailed critique of why it failed, or why it passed.")
    confidence_score: float = Field(description="A score between 0.0 and 1.0 indicating confidence in the draft's grounding, traceability, and completeness.")

class SecurityEvaluation(BaseModel):
    is_secure: bool = Field(description="True if the prompt is safe and benign. False if it is a prompt injection or malicious override attempt.")
    reason: str = Field(description="Brief explanation of why it was flagged as safe or unsafe.")

class RouterEvaluation(BaseModel):
    plan: list[str] = Field(description="An ordered list of domain agent names to execute.")

def retrieve_context(state: AgentState):
    """Retrieve context using the RRF Retriever."""
    docs = rrf_retriever.retrieve(
        state["query"], 
        technical_domain=state.get("technical_domain", "general")
    )
    return {
        "documents": docs, 
        "response": {},
        "agent_responses": {},
        "executed_domains": [],
        "response_markdown": "",
        "retry_count": 0, 
        "stage_judge_attempts": 0,
        "feedback": "", 
        "judge_decision": "" if state.get("use_judge", False) else "N/A",
        "judge_confidence": 0.0,
        "execution_plan": state.get("execution_plan", []),
        "highest_risk": "Low",
        "requires_human_approval": False
    }

def format_docs(docs: list[Document]) -> str:
    if not docs:
        return "No relevant context documents were retrieved."

    # Limit to top 3 documents to keep prompt prefill fast (<3s) on local hardware
    active_docs = docs[:3] if len(docs) > 3 else docs

    formatted = []
    for i, doc in enumerate(active_docs):
        chunk_id = doc.metadata.get("chunk_id") or doc.metadata.get("parent_id") or f"doc_{i+1}_chunk"
        source = doc.metadata.get("source", "unknown")
        page = doc.metadata.get("page")
        page_str = f" | Page: {page}" if page is not None else ""
        header = f"[Document {i+1} | Chunk ID: {chunk_id} | Source: {source}{page_str}]"
        content = doc.page_content if len(doc.page_content) <= 3500 else doc.page_content[:3500] + "\n... [context trimmed for performance]"
        formatted.append(f"{header}\n{content}")

    return "\n\n".join(formatted)

def render_markdown_fallback(domain: str, data: dict) -> str:
    """Generates clean human-readable markdown from structured output if response_markdown was empty."""
    if not isinstance(data, dict):
        return str(data)

    lines = []
    domain_title = domain.capitalize()
    lines.append(f"## {domain_title} Results\n")

    if data.get("summary"):
        lines.append(f"**Summary:** {data['summary']}\n")

    # Elicitation candidate requirements
    if data.get("requirements") and isinstance(data["requirements"], list):
        lines.append("### Candidate Elicited Requirements\n")
        for req in data["requirements"]:
            rid = req.get("id", "REQ")
            desc = req.get("description", "")
            risk = req.get("risk_classification", "Low")
            lines.append(f"- **{rid}** *(Risk: {risk})*: {desc}")
            sources = req.get("source_support", [])
            if sources:
                for s in sources:
                    if isinstance(s, dict):
                        doc_name = s.get("source", "")
                        cid = s.get("chunk_id", "")
                        quote = s.get("quote", "")
                        quote_str = f' -- "{quote}"' if quote else ""
                        lines.append(f"  - *Source:* `{doc_name}` (Chunk: `{cid}`){quote_str}")
        lines.append("")

    # Analysis classified requirements
    if data.get("classified_requirements") and isinstance(data["classified_requirements"], list):
        lines.append("### Classified Requirements (FR / NFR / CON / ASM)\n")
        for req in data["classified_requirements"]:
            rid = req.get("id", "REQ")
            rtype = req.get("type", "Functional")
            desc = req.get("description", "")
            risk = req.get("risk_classification", "Low")
            rationale = req.get("classification_rationale")
            rat_str = f" — *Rationale:* {rationale}" if rationale else ""
            lines.append(f"- **{rid}** [{rtype}] *(Risk: {risk})*: {desc}{rat_str}")
        lines.append("")

    # Specification formal requirements (ISO 29148 SyRS and SRS)
    sys_reqs = data.get("system_requirements")
    sw_reqs = data.get("software_requirements")
    formal_reqs = data.get("formal_requirements") or ((sys_reqs or []) + (sw_reqs or []))

    if sys_reqs and isinstance(sys_reqs, list):
        lines.append("### 1. System Requirements Specification (SyRS — ISO/IEC/IEEE 29148:2018)\n")
        for req in sys_reqs:
            rid = req.get("id", "SYS-REQ")
            text = req.get("requirement_text", "")
            vm = req.get("verification_method", "")
            risk = req.get("risk_classification", "Medium")
            classification = req.get("classification")
            class_str = f" [{classification}]" if classification else ""
            lines.append(f"- **{rid}**{class_str} *(Risk: {risk})*: {text}")
            if vm:
                lines.append(f"  - *Verification Method:* {vm}")
            ac = req.get("acceptance_criteria", [])
            if ac and isinstance(ac, list):
                lines.append("  - *Acceptance Criteria:*")
                for c in ac:
                    lines.append(f"    - {c}")
            sources = req.get("source_support", [])
            if sources:
                for s in sources:
                    if isinstance(s, dict):
                        doc_name = s.get("source", "")
                        cid = s.get("chunk_id", "")
                        quote = s.get("quote", "")
                        quote_str = f' -- "{quote}"' if quote else ""
                        lines.append(f"  - *Source Evidence:* `{doc_name}` (Chunk ID: `{cid}`){quote_str}")
        lines.append("")

    if sw_reqs and isinstance(sw_reqs, list):
        lines.append("### 2. Software Requirements Specification (SRS — ISO/IEC/IEEE 29148:2018)\n")
        for req in sw_reqs:
            rid = req.get("id", "SW-REQ")
            text = req.get("requirement_text", "")
            vm = req.get("verification_method", "")
            alloc = req.get("allocated_from", "")
            alloc_str = f" [Allocated from: `{alloc}`]" if alloc else ""
            risk = req.get("risk_classification", "Medium")
            classification = req.get("classification")
            class_str = f" [{classification}]" if classification else ""
            lines.append(f"- **{rid}**{alloc_str}{class_str} *(Risk: {risk})*: {text}")
            if vm:
                lines.append(f"  - *Verification Method:* {vm}")
            ac = req.get("acceptance_criteria", [])
            if ac and isinstance(ac, list):
                lines.append("  - *Acceptance Criteria:*")
                for c in ac:
                    lines.append(f"    - {c}")
        lines.append("")
    elif (not sys_reqs) and formal_reqs and isinstance(formal_reqs, list):
        lines.append("### Formal Specifications (ISO/IEC/IEEE 29148:2018 / INCOSE)\n")
        for req in formal_reqs:
            rid = req.get("id", "REQ")
            lvl = req.get("level", "System")
            text = req.get("requirement_text", "")
            vm = req.get("verification_method", "")
            alloc = req.get("allocated_from", "")
            alloc_str = f" [Allocated from: `{alloc}`]" if alloc else ""
            lines.append(f"- **{rid}** [{lvl}]{alloc_str}: {text}")
            if vm:
                lines.append(f"  - *Verification Method:* {vm}")
            ac = req.get("acceptance_criteria", [])
            if ac and isinstance(ac, list):
                lines.append("  - *Acceptance Criteria:*")
                for c in ac:
                    lines.append(f"    - {c}")
            sources = req.get("source_support", [])
            if sources:
                for s in sources:
                    if isinstance(s, dict):
                        doc_name = s.get("source", "")
                        cid = s.get("chunk_id", "")
                        quote = s.get("quote", "")
                        quote_str = f' -- "{quote}"' if quote else ""
                        lines.append(f"  - *Source Evidence:* `{doc_name}` (Chunk ID: `{cid}`){quote_str}")
        lines.append("")

    # PDDL Domain / Problem
    if data.get("pddl_domain"):
        raw = data["pddl_domain"].get("raw_pddl", "")
        lines.append("### PDDL Domain\n")
        lines.append(f"```lisp\n{raw}\n```\n")

    if data.get("pddl_problem"):
        raw = data["pddl_problem"].get("raw_pddl", "")
        lines.append("### PDDL Problem\n")
        lines.append(f"```lisp\n{raw}\n```\n")

    # Analysis / Issues
    if data.get("issues") and isinstance(data["issues"], list):
        lines.append("### Identified Issues & Ambiguities\n")
        for issue in data["issues"]:
            iid = issue.get("id", "ISSUE")
            sev = issue.get("severity", "Medium")
            desc = issue.get("description", "")
            res = issue.get("suggested_resolution")
            lines.append(f"- **{iid}** [Severity: {sev}]: {desc}")
            if res:
                lines.append(f"  - *Suggested Resolution:* {res}")
        lines.append("")

    # Risks and assumptions
    if data.get("risks_and_assumptions") and isinstance(data["risks_and_assumptions"], list):
        lines.append("### Risks & Assumptions\n")
        for item in data["risks_and_assumptions"]:
            lines.append(f"- {item}")
        lines.append("")

    # Recommendations
    if data.get("recommendations") and isinstance(data["recommendations"], list):
        lines.append("### Recommendations\n")
        for rec in data["recommendations"]:
            lines.append(f"- {rec}")
        lines.append("")

    # Open questions
    if data.get("open_questions") and isinstance(data["open_questions"], list):
        lines.append("### Open Questions\n")
        for q in data["open_questions"]:
            lines.append(f"- {q}")
        lines.append("")

    # Downward Traceability Matrix (ISO 29148)
    if data.get("downward_traceability_matrix") and isinstance(data["downward_traceability_matrix"], list):
        lines.append("### Downward Traceability Matrix (User Need -> SyRS -> SRS -> Verification Artifact)\n")
        lines.append("| Stakeholder / User Need | System Requirement (SyRS) | Derived Software Requirements (SRS) | Verification / Test Artifacts |")
        lines.append("| :--- | :--- | :--- | :--- |")
        for item in data["downward_traceability_matrix"]:
            need = item.get("user_need", "")
            sys_id = item.get("system_requirement", "")
            sw_ids = ", ".join(item.get("software_requirements", [])) if item.get("software_requirements") else "-"
            verif = ", ".join(item.get("verification_artifacts", [])) if item.get("verification_artifacts") else "-"
            lines.append(f"| {need} | `{sys_id}` | `{sw_ids}` | `{verif}` |")
        lines.append("")

    # Traceability links
    if data.get("trace_links") and isinstance(data["trace_links"], list):
        lines.append("### Traceability Links\n")
        for link in data["trace_links"]:
            lid = link.get("id", "TRACE")
            src = link.get("source", "")
            tgt = link.get("target", "")
            rel = link.get("relationship_type", "")
            lines.append(f"- **{lid}**: `{src}` --[{rel}]--> `{tgt}`")
        lines.append("")

    # Validation results
    if data.get("validation_results") and isinstance(data["validation_results"], list):
        lines.append("### Validation Results\n")
        for val in data["validation_results"]:
            vid = val.get("id", "VAL")
            status = val.get("status", "")
            text = val.get("requirement_text", "")
            fix = val.get("recommended_fix", "")
            lines.append(f"- **{vid}** [{status}]: {text}")
            if fix:
                lines.append(f"  - *Recommended Fix:* {fix}")
        lines.append("")

    # Impact analysis
    if data.get("direct_impacts") and isinstance(data["direct_impacts"], list):
        lines.append("### Direct Impacts\n")
        for imp in data["direct_impacts"]:
            imid = imp.get("id", "IMP")
            item = imp.get("affected_item", "")
            desc = imp.get("impact_description", "")
            lines.append(f"- **{imid}** `{item}`: {desc}")
        lines.append("")

    return "\n".join(lines).strip()

def format_prior_agent_context(agent_responses: dict) -> str:
    """Creates a concise summary of prior agent outputs to avoid context overflow while preserving IDs and source evidence."""
    if not agent_responses:
        return ""
    
    parts = ["\n\n=== PRIOR PIPELINE AGENT OUTPUTS ==="]
    for agent, data in agent_responses.items():
        if not isinstance(data, dict):
            continue
        if data.get("summary"):
            parts.append(f"\n[{agent.upper()} SUMMARY]: {data['summary']}")
        
        # If SyRS and SRS exist from Specification, pass both with allocation links
        sys_reqs = data.get("system_requirements")
        sw_reqs = data.get("software_requirements")
        if sys_reqs and isinstance(sys_reqs, list):
            parts.append(f"[{agent.upper()} SYSTEM REQUIREMENTS (SyRS)]:")
            for sr in sys_reqs:
                if isinstance(sr, dict):
                    srid = sr.get("id", "SYS-REQ")
                    stext = sr.get("requirement_text", "")
                    srisk = sr.get("risk_classification", "Medium")
                    parts.append(f"  - {srid} ({srisk}): {stext}")
        if sw_reqs and isinstance(sw_reqs, list):
            parts.append(f"[{agent.upper()} SOFTWARE REQUIREMENTS (SRS)]:")
            for swr in sw_reqs:
                if isinstance(swr, dict):
                    swid = swr.get("id", "SW-REQ")
                    swtext = swr.get("requirement_text", "")
                    alloc = swr.get("allocated_from", "")
                    alloc_str = f" [Allocated from: {alloc}]" if alloc else ""
                    parts.append(f"  - {swid}{alloc_str}: {swtext}")

        # If general requirements exist (e.g. from Elicitation), pass compact list with preserved source evidence and chunk IDs
        reqs = data.get("requirements") or (sys_reqs if not sys_reqs else None)
        if reqs and isinstance(reqs, list):
            parts.append(f"[{agent.upper()} REQUIREMENTS]:")
            for r in reqs:
                if isinstance(r, dict):
                    rid = r.get("id", "REQ")
                    desc = r.get("description") or r.get("requirement_text", "")
                    risk = r.get("risk_classification", "")
                    sources = r.get("source_support", [])
                    source_str = ""
                    if sources and isinstance(sources, list):
                        src_items = []
                        for s in sources:
                            if isinstance(s, dict):
                                src_name = s.get("source", "")
                                cid = s.get("chunk_id", "")
                                if src_name or cid:
                                    src_items.append(f"{src_name} (Chunk ID: {cid})")
                        if src_items:
                            source_str = f" [Source Support: {'; '.join(src_items)}]"
                    parts.append(f"  - {rid} ({risk}): {desc}{source_str}")

        # If classified requirements exist, pass compact list with allocation rationale
        class_reqs = data.get("classified_requirements")
        if class_reqs and isinstance(class_reqs, list):
            parts.append(f"[{agent.upper()} CLASSIFIED REQUIREMENTS & SOFTWARE ALLOCATION]:")
            for cr in class_reqs:
                if isinstance(cr, dict):
                    rid = cr.get("id", "REQ")
                    ctype = cr.get("type", "Requirement")
                    desc = cr.get("description", "")
                    rat = cr.get("classification_rationale", "")
                    rat_str = f" -- Allocation/Rationale: {rat}" if rat else ""
                    parts.append(f"  - {rid} [{ctype}]: {desc}{rat_str}")

        # If issues exist, pass compact list with resolution so downstream stages can address or reflect them
        issues = data.get("issues")
        if issues and isinstance(issues, list):
            parts.append(f"[{agent.upper()} ISSUES & GAPS]:")
            for iss in issues:
                if isinstance(iss, dict):
                    iid = iss.get("id", "ISSUE")
                    sev = iss.get("severity", "Medium")
                    desc = iss.get("description", "")
                    res = iss.get("suggested_resolution", "")
                    res_str = f" -> Resolution: {res}" if res else ""
                    parts.append(f"  - {iid} [{sev}]: {desc}{res_str}")

        # If downward traceability matrix exists, pass compact summary
        matrix = data.get("downward_traceability_matrix")
        if matrix and isinstance(matrix, list):
            parts.append(f"[{agent.upper()} DOWNWARD TRACEABILITY MATRIX]:")
            for item in matrix:
                if isinstance(item, dict):
                    sys_id = item.get("system_requirement", "")
                    sw_ids = ", ".join(item.get("software_requirements", []))
                    parts.append(f"  - {sys_id} -> [{sw_ids}]")

        # If trace links exist, pass compact list
        links = data.get("trace_links")
        if links and isinstance(links, list):
            parts.append(f"[{agent.upper()} TRACE LINKS]:")
            for tl in links:
                if isinstance(tl, dict):
                    lid = tl.get("id", "TRACE")
                    src = tl.get("source", "")
                    tgt = tl.get("target", "")
                    rel = tl.get("relationship_type", "")
                    parts.append(f"  - {lid}: {src} --[{rel}]--> {tgt}")

    return "\n".join(parts)

def invoke_domain_agent(state: AgentState, domain: str, system_prompt: str, output_schema: type[BaseModel]) -> dict:
    if state.get("judge_decision") == "PASS" or state.get("stage_judge_attempts", 0) >= 2:
        # Complete this stage and start the next one with a fresh Judge state.
        plan = list(state.get("execution_plan", []))
        if plan and plan[0] == domain:
            plan.pop(0)
        return {
            "execution_plan": plan,
            "judge_decision": "" if plan else state["judge_decision"],
            "stage_judge_attempts": 0,
            "feedback": "" if plan else state.get("feedback", ""),
        }

    context = format_docs(state["documents"])
    feedback = state.get("feedback", "")
    
    prompt = system_prompt
    if feedback:
        prompt += f"\n\nCRITICAL FEEDBACK FROM PREVIOUS ATTEMPT:\n{feedback}\nYou MUST address this feedback in your rewrite."
        
    user_content = f"Context Documents:\n{context}\n\nUser Query:\n{state['query']}"
    
    # Inject compact summary of previous pipeline stages (prevents token overflow)
    if state.get("agent_responses"):
        user_content += format_prior_agent_context(state["agent_responses"])

    messages = [
        ("system", prompt),
        ("user", user_content)
    ]

    response = None
    last_error = None
    
    for attempt in range(2):
        try:
            # On attempt 1 use standard provider; on attempt 2 enable fallback_direct to bypass proxy timeout
            llm = get_llm(domain, fallback_direct=(attempt > 0))
            try:
                # json_mode passes response_format={"type": "json_object"} which local Ollama/OpenWebUI handles reliably without hanging on tools
                structured_llm = llm.with_structured_output(output_schema, method="json_mode")
                response = structured_llm.invoke(messages)
            except Exception as e_json:
                structured_llm = llm.with_structured_output(output_schema)
                response = structured_llm.invoke(messages)

            if response is not None:
                break
        except Exception as e:
            last_error = e
            print(f"[RETRY] {domain.upper()} invocation attempt {attempt + 1} error: {e}")
            try:
                from backend.models.llm_factory import _fetch_openwebui_token
                import time
                email = os.getenv("OPENWEBUI_EMAIL", "")
                password = os.getenv("OPENWEBUI_PASSWORD", "")
                domain_key = domain.upper()
                provider = os.getenv(f"LLM_PROVIDER_{domain_key}") or os.getenv("LLM_PROVIDER_DEFAULT", "remote")
                base_url = os.getenv(f"LLM_URL_{domain_key}") or os.getenv("LLM_URL_DEFAULT")
                if provider.lower() == "openwebui" and email and base_url:
                    _fetch_openwebui_token(base_url, email, password, force_refresh=True)
                time.sleep(1)
            except Exception:
                pass

    if response is None:
        raise last_error or RuntimeError(f"Agent {domain} returned an empty response.")

    try:
        response_dict = response.model_dump()
        response_markdown = response_dict.pop("response_markdown", "")
        
        # Fallback to auto-generated markdown if LLM left it blank or sparse
        fallback_markdown = render_markdown_fallback(domain, response_dict)
        if not response_markdown or response_markdown.strip() in ["", "No markdown rendered.", "None"]:
            response_markdown = fallback_markdown
        elif domain == "specification" and "REQ-" not in response_markdown:
            response_markdown = f"{response_markdown.strip()}\n\n{fallback_markdown}"
        elif domain == "analysis" and ("REQ-" not in response_markdown and "FR-" not in response_markdown):
            response_markdown = f"{response_markdown.strip()}\n\n{fallback_markdown}"
        elif domain == "traceability" and ("TRACE-" not in response_markdown and "DEP-" not in response_markdown):
            response_markdown = f"{response_markdown.strip()}\n\n{fallback_markdown}"
        elif domain == "validation" and ("VAL" not in response_markdown and "REQ-" not in response_markdown):
            response_markdown = f"{response_markdown.strip()}\n\n{fallback_markdown}"

        # Accumulate agent responses
        agent_responses = dict(state.get("agent_responses", {}))
        agent_responses[domain] = response_dict

        # Track executed domain sequence
        executed = list(state.get("executed_domains", []))
        if domain not in executed:
            executed.append(domain)

        # Accumulate markdown across agents
        prev_markdown = state.get("response_markdown", "")
        if prev_markdown and prev_markdown.strip() not in ["", "No markdown rendered."]:
            combined_markdown = f"{prev_markdown}\n\n---\n\n{response_markdown}"
        else:
            combined_markdown = response_markdown

        # Risk assessment logic
        highest_risk = "Low"
        requires_human = state.get("requires_human_approval", False)
        plan = list(state.get("execution_plan", []))

        reqs = response_dict.get("requirements") or (response_dict.get("system_requirements", []) + response_dict.get("software_requirements", [])) or response_dict.get("formal_requirements")
        if reqs:
            risk_levels = [r.get("risk_classification", "Low") for r in reqs if isinstance(r, dict)]
            if "Safety Critical" in risk_levels:
                highest_risk = "Safety Critical"
                requires_human = True
                if "traceability" not in plan and domain != "traceability":
                    plan.insert(1 if plan and plan[0] == domain else 0, "traceability")
            elif "High" in risk_levels:
                highest_risk = "High"
            elif "Medium" in risk_levels and highest_risk not in ["High", "Safety Critical"]:
                highest_risk = "Medium"

        # Print agent response directly to terminal
        print(f"\n{'='*25} [{domain.upper()} AGENT OUTPUT] {'='*25}")
        print(json.dumps(response_dict, indent=2, ensure_ascii=False))
        print(f"{'='*70}\n")

        # When judge is disabled, pop this agent off the plan immediately so the
        # next agent in the sequence can run without waiting for a PASS verdict.
        if state.get("judge_decision") == "N/A":
            if plan and plan[0] == domain:
                plan.pop(0)

        return {
            "response": response_dict,
            "agent_responses": agent_responses,
            "executed_domains": executed,
            "domain": domain,
            "response_markdown": combined_markdown,
            "highest_risk": highest_risk,
            "requires_human_approval": requires_human,
            "execution_plan": plan,
            "retry_count": state.get("retry_count", 0) + int(state.get("judge_decision") == "FAIL"),
        }
    except Exception as e:
        print(f"Failed to generate structured response for {domain}: {e}")
        # Pop failing domain from plan to prevent infinite retry loops
        plan = list(state.get("execution_plan", []))
        if plan and plan[0] == domain:
            plan.pop(0)

        executed = list(state.get("executed_domains", []))
        if domain not in executed:
            executed.append(domain)

        agent_responses = dict(state.get("agent_responses", {}))
        agent_responses[domain] = {"error": str(e)}

        err_markdown = f"### {domain.capitalize()} Stage\n*Note: Could not complete this stage ({str(e)}).*"
        prev_markdown = state.get("response_markdown", "")
        if prev_markdown and prev_markdown.strip() not in ["", "No markdown rendered."]:
            combined_markdown = f"{prev_markdown}\n\n---\n\n{err_markdown}"
        else:
            combined_markdown = err_markdown

        return {
            "response": {"error": str(e)},
            "agent_responses": agent_responses,
            "executed_domains": executed,
            "response_markdown": combined_markdown,
            "execution_plan": plan
        }

# Agents
def elicitation_agent(state: AgentState):
    return invoke_domain_agent(state, "elicitation", ELICITATION_SYSTEM_PROMPT, ElicitationOutput)

def analysis_agent(state: AgentState):
    return invoke_domain_agent(state, "analysis", ANALYSIS_SYSTEM_PROMPT, AnalysisOutput)

def specification_agent(state: AgentState):
    # Detect PDDL intent from the user query
    _PDDL_KEYWORDS = (
        "pddl", "planning domain", "planning description",
        "ai planning", "planning model", "planning language", "planning problem"
    )
    query_lower = state["query"].lower()
    pddl_requested = any(kw in query_lower for kw in _PDDL_KEYWORDS)

    if pddl_requested:
        return invoke_domain_agent(state, "specification", PDDL_SYSTEM_PROMPT, PDDLOutput)

    return invoke_domain_agent(state, "specification", SPECIFICATION_SYSTEM_PROMPT, SpecificationOutput)

def traceability_agent(state: AgentState):
    return invoke_domain_agent(state, "traceability", TRACEABILITY_SYSTEM_PROMPT, TraceabilityOutput)

def validation_agent(state: AgentState):
    return invoke_domain_agent(state, "validation", VALIDATION_SYSTEM_PROMPT, ValidationOutput)

def impact_agent(state: AgentState):
    return invoke_domain_agent(state, "impact", IMPACT_SYSTEM_PROMPT, ImpactOutput)

def general_agent(state: AgentState):
    # The general agent does not require strict RAG context formatting
    llm = get_llm("general")
    try:
        try:
            structured_llm = llm.with_structured_output(GeneralOutput, method="json_mode")
            response = structured_llm.invoke([
                ("system", "You are a helpful assistant. The user's query could not be routed to a specific engineering domain. Inform them of this and answer as best you can."), 
                ("user", state["query"])
            ])
        except Exception:
            structured_llm = llm.with_structured_output(GeneralOutput)
            response = structured_llm.invoke([
                ("system", "You are a helpful assistant. The user's query could not be routed to a specific engineering domain. Inform them of this and answer as best you can."), 
                ("user", state["query"])
            ])
        response_dict = response.model_dump()
        response_markdown = response_dict.pop("response_markdown", "")
        if not response_markdown or response_markdown.strip() == "":
            response_markdown = response_dict.get("summary", "")

        agent_responses = dict(state.get("agent_responses", {}))
        agent_responses["general"] = response_dict
        executed = list(state.get("executed_domains", []))
        if "general" not in executed:
            executed.append("general")

        print(f"\n{'='*25} [GENERAL AGENT OUTPUT] {'='*25}")
        print(json.dumps(response_dict, indent=2, ensure_ascii=False))
        print(f"{'='*70}\n")

        return {
            "response": response_dict,
            "agent_responses": agent_responses,
            "executed_domains": executed,
            "domain": "general",
            "response_markdown": response_markdown
        }
    except Exception as e:
        return {
            "response": {"error": str(e)},
            "response_markdown": f"Error: {e}"
        }

def security_agent(state: AgentState):
    enable_security = os.getenv("ENABLE_SECURITY_AGENT", "false").strip().lower() in ["true", "1", "yes"]
    if not enable_security:
        return {
            "is_secure": True,
            "security_reason": "Bypassed (ENABLE_SECURITY_AGENT=false)",
            "response_markdown": state.get("response_markdown", "")
        }

    llm = get_llm("security")
    structured_security = llm.with_structured_output(SecurityEvaluation)
    try:
        evaluation = structured_security.invoke([
            ("system", SECURITY_SYSTEM_PROMPT),
            ("user", state["query"])
        ])
        is_secure = evaluation.is_secure
        reason = evaluation.reason
    except Exception as e:
        print(f"Security Agent parse error: {e}")
        is_secure = True
        reason = "Parse error - bypassed."
        
    response_markdown = state.get("response_markdown", "")
    if not is_secure:
        response_markdown = f"**System Error: Request blocked by Security Agent.**\nReason: {reason}"
        print(f"\n[SECURITY ALERT] Request blocked: {reason}\n")
        
    return {
        "is_secure": is_secure,
        "security_reason": reason,
        "response_markdown": response_markdown
    }

# The Judge
def router_agent(state: AgentState):
    if state.get("execution_plan"):
        # If the plan was already passed in manually via the API, bypass the router logic
        return {}

    llm = get_llm("router")
    try:
        try:
            structured_router = llm.with_structured_output(RouterEvaluation, method="json_mode")
            evaluation = structured_router.invoke([
                ("system", ROUTER_SYSTEM_PROMPT),
                ("user", state["query"])
            ])
        except Exception:
            structured_router = llm.with_structured_output(RouterEvaluation)
            evaluation = structured_router.invoke([
                ("system", ROUTER_SYSTEM_PROMPT),
                ("user", state["query"])
            ])
        plan = evaluation.plan
        print(f"\n[ROUTER AGENT] Planned Execution Sequence: {plan}")
    except Exception as e:
        print(f"Router Agent parse error: {e}")
        plan = ["general"]
        
    return {
        "execution_plan": plan
    }

def judge_agent(state: AgentState):
    """
    Evaluates the response generated by the previous agent.
    Forces structural JSON output for robust edge routing.
    """
    stage_attempts = state.get("stage_judge_attempts", 0)
        
    llm = get_llm("judge")
    context = format_docs(state["documents"])
    user_msg = f"Original Query: {state['query']}\n\nSource Context: {context}\n\nDraft Structured Output:\n{state['response']}\n\nDraft Markdown Response:\n{state['response_markdown']}"
    
    try:
        try:
            structured_judge = llm.with_structured_output(JudgeEvaluation, method="json_mode")
            evaluation = structured_judge.invoke([
                ("system", JUDGE_SYSTEM_PROMPT),
                ("user", user_msg)
            ])
        except Exception:
            structured_judge = llm.with_structured_output(JudgeEvaluation)
            evaluation = structured_judge.invoke([
                ("system", JUDGE_SYSTEM_PROMPT),
                ("user", user_msg)
            ])
        decision = evaluation.decision
        feedback = evaluation.feedback
        confidence = evaluation.confidence_score
    except Exception as e:
        print(f"Judge failed to parse structured output: {e}")
        decision = "FAIL"
        feedback = "Judge encountered an error parsing JSON schema. Failing safe."
        confidence = 0.0

    print(f"\n{'='*25} [JUDGE AGENT EVALUATION] {'='*25}")
    print(f"Decision: {decision} | Confidence Score: {confidence:.2f}")
    print(f"Feedback: {feedback}")
    print(f"{'='*70}\n")

    return {
        "judge_decision": decision,
        "judge_confidence": confidence,
        "feedback": feedback,
        "stage_judge_attempts": stage_attempts + 1
    }

# Build the Graph
workflow = StateGraph(AgentState)

# Add Nodes
workflow.add_node("security", security_agent)
workflow.add_node("retriever", retrieve_context)
workflow.add_node("router", router_agent)
workflow.add_node("elicitation", elicitation_agent)
workflow.add_node("analysis", analysis_agent)
workflow.add_node("specification", specification_agent)
workflow.add_node("traceability", traceability_agent)
workflow.add_node("validation", validation_agent)
workflow.add_node("impact", impact_agent)
workflow.add_node("general", general_agent)
workflow.add_node("judge", judge_agent)

# Routing Logic
def route_to_agent(state: AgentState):
    plan = state.get("execution_plan", [])
    if plan:
        domain = plan[0]
        if domain in ["elicitation", "analysis", "specification", "traceability", "validation", "impact"]:
            return domain
        return "general"
    return END

def judge_routing(state: AgentState):
    """Conditional Edge returning back to the specific domain agent regardless of the pass/fail verdict."""
    plan = state.get("execution_plan", [])
    domain = plan[0] if plan else state.get("domain", "general")
    if domain in ["elicitation", "analysis", "specification", "traceability", "validation", "impact"]:
        return domain
    return END

def route_after_agent(state: AgentState):
    """Routes to END if passed, otherwise routes to the judge if enabled."""
    judge_decision = state.get("judge_decision", "")
    plan = state.get("execution_plan", [])

    # No judge: plan was already popped by invoke_domain_agent — just advance or end.
    if judge_decision == "N/A":
        if plan:
            return route_to_agent(state)
        return END

    if not plan:
        return END

    # A completed stage resets its Judge state before advancing.
    if state.get("stage_judge_attempts", 0) == 0 and not judge_decision and plan[0] != state.get("domain"):
        return route_to_agent(state)

    # With judge: agent just ran but not yet evaluated — send to judge.
    if state.get("use_judge", False):
        return "judge"

    return END

def security_routing(state: AgentState):
    if state.get("is_secure", True):
        return "retriever"
    return END

workflow.add_edge(START, "security")
workflow.add_conditional_edges("security", security_routing)
workflow.add_edge("retriever", "router")
workflow.add_conditional_edges("router", route_to_agent)

# Map all primary agents to the conditional judge bypass
workflow.add_conditional_edges("elicitation", route_after_agent)
workflow.add_conditional_edges("analysis", route_after_agent)
workflow.add_conditional_edges("specification", route_after_agent)
workflow.add_conditional_edges("traceability", route_after_agent)
workflow.add_conditional_edges("validation", route_after_agent)
workflow.add_conditional_edges("impact", route_after_agent)
workflow.add_edge("general", END) # General agent just ends

# Add the Judge conditional loop
workflow.add_conditional_edges("judge", judge_routing)

# Compile
app_workflow = workflow.compile()
