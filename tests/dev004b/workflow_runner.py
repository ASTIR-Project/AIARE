"""Observe the single active branch of the pinned graph through public streams."""
from copy import deepcopy
from pathlib import Path
import sys

import doubles
import guards
import recorder

observation = {}


def verify_import():
    recorder.phase = "workflow import"
    from backend.agents import workflows as w
    recorder.phase = "import verification"
    from backend.models import schemas, llm_factory
    from backend.rag import retrievers
    from langgraph.graph.state import CompiledStateGraph
    from pydantic import BaseModel

    assert isinstance(w.app_workflow, CompiledStateGraph)
    assert w.ElicitationOutput is schemas.ElicitationOutput
    assert all(issubclass(cls, BaseModel) for cls in (w.ElicitationOutput, w.JudgeEvaluation))
    assert w.get_llm is llm_factory.get_llm is doubles.get_llm
    assert w.rrf_retriever is retrievers.rrf_retriever is doubles.retriever
    assert llm_factory._fetch_openwebui_token is doubles.token
    for module in (llm_factory, retrievers):
        assert module is sys.modules[module.__name__] and not hasattr(module, "__file__")
    assert not any(guards.matches(name, guards.BLOCKED) for name in sys.modules)
    modules = [w, schemas]
    for path in sorted(Path("backend/prompts").glob("*_prompt.py")):
        modules.append(sys.modules["backend.prompts." + path.stem])
    assert len(modules) == 11
    for module in modules:
        assert Path(module.__file__) == Path.cwd() / (module.__name__.replace(".", "/") + ".py")
    for func in (w.retrieve_context, w.invoke_domain_agent, w.elicitation_agent, w.judge_agent,
                 w.route_to_agent, w.route_after_agent, w.judge_routing):
        assert func.__code__.co_filename == w.__file__
    recorder.validate()
    return [module.__name__ for module in modules]


def snapshot(value):
    from langchain_core.documents import Document
    if isinstance(value, Document):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {key: snapshot(item) for key, item in value.items()}
    if isinstance(value, list):
        return [snapshot(item) for item in value]
    return deepcopy(value)


def observe(initial):
    from backend.agents.workflows import app_workflow
    events, states, stages, completions, revisions, changes = [], [], [], [], [], []
    for kind, data in app_workflow.stream(deepcopy(initial), stream_mode=["updates", "values"]):
        recorder.validate()
        if kind == "values":
            states.append(snapshot(data))
            continue
        assert kind == "updates" and len(data) == 1
        (node, update), = data.items()
        update = snapshot(update or {})
        events.append(dict(node=node, update=update))
        prior = states[-1]
        plan = prior.get("execution_plan", [])
        after = update.get("execution_plan", plan)
        if after != plan:
            changes.append(dict(node=node, before=plan, after=after))
        if plan and plan[0] == node:
            if "response" in update:
                if update.get("retry_count", 0) > prior.get("retry_count", 0):
                    revisions.append(node)
                else:
                    stages.append(node)
            elif after == plan[1:]:
                completions.append(node)
        assert "error" not in update.get("response", {})
        assert all("error" not in item for item in update.get("agent_responses", {}).values())
        assert "Judge encountered an error parsing JSON schema" not in update.get("feedback", "")
    doubles.consumed()
    recorder.validate()
    final = states[-1]
    observation.update(events=events, states=states, terminated=True,
                       scheduled=stages, completion_only=completions, revisions=revisions,
                       plan_changes=changes, retrievals=deepcopy(doubles.retrievals),
                       calls=deepcopy(doubles.calls), final=final,
                       records=final["agent_responses"])
    return observation
