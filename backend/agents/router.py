import os
import re
from typing import Literal
from pydantic import BaseModel, Field
from backend.models.llm_factory import get_llm
from backend.prompts.router_prompt import ROUTER_SYSTEM_PROMPT

class RouterDecision(BaseModel):
    domain: Literal["elicitation", "analysis", "specification", "traceability", "validation", "impact", "general"] = Field(
        description="The target domain agent that should handle the user's query."
    )
    confidence: float = Field(description="Confidence score between 0.0 and 1.0")
    reasoning: str = Field(description="Brief reasoning for why this domain was selected")
    execution_plan: list[str] = Field(
        default_factory=list,
        description="Ordered sequence of domain agents to execute in the pipeline."
    )

def fast_keyword_route(query: str) -> RouterDecision | None:
    """
    Evaluates instant keyword and regex heuristics to route in ~0ms.
    Eliminates LLM roundtrips and timeout risks for unambiguous queries.
    """
    q = query.lower().strip()

    # 1. PDDL or Specification
    if re.search(r"\b(pddl|planning domain|problem file)\b", q):
        return RouterDecision(
            domain="specification",
            confidence=0.95,
            reasoning="Fast-path heuristic: PDDL / planning domain specification detected.",
            execution_plan=["specification"]
        )
    if re.search(r"\b(specif\w*|syrs|srs|iso\s*29148|formaliz\w*)\b", q):
        return RouterDecision(
            domain="specification",
            confidence=0.92,
            reasoning="Fast-path heuristic: Formal specification keywords detected (executing Elicitation -> Analysis -> Specification).",
            execution_plan=["elicitation", "analysis", "specification"]
        )

    # 2. Elicitation / Extraction
    if re.search(r"\b(elicit\w*|extract\w*|candidate requirements?|derive requirements?|gather requirements?)\b", q):
        return RouterDecision(
            domain="elicitation",
            confidence=0.92,
            reasoning="Fast-path heuristic: Requirements elicitation/extraction keywords detected.",
            execution_plan=["elicitation"]
        )

    # 3. Analysis / Classification / Quality
    if re.search(r"\b(analy[sz]\w*|classif\w*|ambiguit\w*|inconsisten\w*|conflict\w*|functional and non-functional|nfr\b|fr\b)\b", q):
        return RouterDecision(
            domain="analysis",
            confidence=0.92,
            reasoning="Fast-path heuristic: Requirements analysis/classification keywords detected.",
            execution_plan=["analysis"]
        )

    # 4. Traceability
    if re.search(r"\b(trace\w*|matrix|downward matrix|link requirements|dependenc\w*)\b", q):
        return RouterDecision(
            domain="traceability",
            confidence=0.92,
            reasoning="Fast-path heuristic: Traceability keywords detected.",
            execution_plan=["traceability"]
        )

    # 5. Validation / Verification / Testing
    if re.search(r"\b(validat\w*|verif\w*|test\w*|acceptance criteria)\b", q):
        return RouterDecision(
            domain="validation",
            confidence=0.92,
            reasoning="Fast-path heuristic: Validation/testing keywords detected.",
            execution_plan=["validation"]
        )

    # 6. Impact Analysis
    if re.search(r"\b(impact\w*|affected items?|change request|consequence)\b", q):
        return RouterDecision(
            domain="impact",
            confidence=0.92,
            reasoning="Fast-path heuristic: Impact analysis keywords detected.",
            execution_plan=["impact"]
        )

    # 7. General requirements creation / use case prompt (default entrypoint is Elicitation)
    if re.search(r"\b(create requirements?|generate requirements?|write requirements?|new requirements?|draft requirements?)\b", q):
        return RouterDecision(
            domain="elicitation",
            confidence=0.90,
            reasoning="Fast-path heuristic: Requirements creation request (entrypoint: elicitation).",
            execution_plan=["elicitation"]
        )

    # 8. Conversational / greetings / general questions
    if re.search(r"^(hi|hello|hey|help|who are you|what can you do|what is|how to|explain|tell me about)\b", q) and not re.search(r"\brequirements?\b", q):
        return RouterDecision(
            domain="general",
            confidence=0.95,
            reasoning="Fast-path heuristic: Conversational or general informational query.",
            execution_plan=["general"]
        )

    return None

def route_query(query: str) -> RouterDecision:
    """
    Routes the query to the target domain agent.
    1. If ENABLE_FAST_ROUTING is enabled (default=false), evaluates fast keyword heuristics (<1ms).
    2. Otherwise, consults the LLM Router Agent directly to determine domain, confidence, and reasoning.
    """
    enable_fast_routing = os.getenv("ENABLE_FAST_ROUTING", "true").strip().lower() in ("true", "1", "yes")

    if enable_fast_routing:
        # 1. Fast Keyword Route (0ms)
        fast_decision = fast_keyword_route(query)
        if fast_decision:
            plan_str = f" | Plan: {' -> '.join(fast_decision.execution_plan)}" if fast_decision.execution_plan else ""
            print(f"[ROUTER] Fast-path selected domain: '{fast_decision.domain}' (Confidence: {fast_decision.confidence:.2f}{plan_str} | Reason: {fast_decision.reasoning})")
            return fast_decision
        print("[ROUTER] Fast-path inconclusive. Invoking LLM Router...")
    else:
        print("[ROUTER] Fast routing is disabled (ENABLE_FAST_ROUTING=false). Consulting LLM Router Agent directly...")

    # 2. Consult LLM Router Agent
    llm = get_llm(domain="router")
    try:
        try:
            structured_llm = llm.with_structured_output(RouterDecision, method="json_mode")
            decision = structured_llm.invoke([
                ("system", ROUTER_SYSTEM_PROMPT),
                ("user", query)
            ])
        except Exception:
            structured_llm = llm.with_structured_output(RouterDecision)
            decision = structured_llm.invoke([
                ("system", ROUTER_SYSTEM_PROMPT),
                ("user", query)
            ])

        # When specification is chosen and no explicit multi-stage plan exists, expand to full pipeline
        if decision.domain == "specification" and not decision.execution_plan:
            decision.execution_plan = ["elicitation", "analysis", "specification"]
        elif not decision.execution_plan:
            decision.execution_plan = [decision.domain]

        plan_str = f" | Plan: {' -> '.join(decision.execution_plan)}" if decision.execution_plan else ""
        print(f"[ROUTER] LLM selected domain: '{decision.domain}' (Confidence: {decision.confidence:.2f}{plan_str})")
        return decision
    except Exception as e:
        # Fallback intelligently if LLM times out or structure parsing fails
        fallback_domain = "elicitation" if ("req" in query.lower() or len(query.split()) > 10) else "general"
        fallback_plan = ["elicitation", "analysis", "specification"] if "specif" in query.lower() else [fallback_domain]
        print(f"[ROUTER] Routing failed ({e}), defaulting to '{fallback_domain}'")
        return RouterDecision(
            domain=fallback_domain,
            confidence=0.5,
            reasoning=f"Fallback due to routing timeout or parse error: {e}",
            execution_plan=fallback_plan
        )

