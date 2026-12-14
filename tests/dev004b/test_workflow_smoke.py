"""INFRA-SMOKE-001 exercises the compiled graph once per verified process."""
import json
from pathlib import Path


def test_infra_smoke_001():
    from backend.agents import workflows as w
    import doubles
    import recorder
    import workflow_runner

    case = json.loads(Path("fixtures/smoke.json").read_text())
    initial, source = case["initial"], case["document"]
    query, domain = initial["query"], initial["technical_domain"]
    doubles.configure(query, domain, [source], [
        ("elicitation", w.ElicitationOutput, case["candidate"]),
        ("judge", w.JudgeEvaluation, case["assessment"]),
    ])
    trace = workflow_runner.observe(initial)
    assert trace["retrievals"] == [[query, domain]]
    engineering, judge = trace["calls"]
    assert [engineering["domain"], judge["domain"]] == ["elicitation", "judge"]
    assert engineering["output"] == case["candidate"]
    assert judge["output"] == case["assessment"]
    candidate = case["candidate"].copy()
    markdown = candidate.pop("response_markdown")
    system, user = judge["messages"]
    assert system == ("system", w.JUDGE_SYSTEM_PROMPT)
    assert user[0] == "user"
    assert "Original Query: " + query in user[1]
    assert "Source Context: [Document 1 | Chunk ID: display | Source: catalogue.txt]\n" + source["page_content"] in user[1]
    assert "Draft Structured Output:\n" + str(candidate) + "\n\nDraft Markdown Response:\n" + markdown in user[1]
    assert trace["scheduled"] == trace["completion_only"] == ["elicitation"]
    assert trace["plan_changes"] == [dict(node="elicitation", before=["elicitation"], after=[])]
    assert trace["terminated"] and trace["revisions"] == []
    final = trace["final"]
    assert final["execution_plan"] == [] and final["retry_count"] == 0
    assert final["highest_risk"] == "Low" and final["stage_judge_attempts"] == 0
    assert final["judge_decision"] == "PASS" and final["feedback"] == case["assessment"]["feedback"]
    assert final["judge_confidence"] == case["assessment"]["confidence_score"]
    assert final["response"] == candidate and trace["records"] == {"elicitation": candidate}
    assert final["response_markdown"] == markdown
    doubles.consumed()
    recorder.validate()
    workflow_runner.verify_import()
