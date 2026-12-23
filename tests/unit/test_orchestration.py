"""Unit tests for Milestone 2: multi-agent topology, model routing, prompts, and HITL."""

from __future__ import annotations

from types import SimpleNamespace

from google.adk.agents import LoopAgent, ParallelAgent, SequentialAgent
from google.adk.tools import FunctionTool

from app.agent import approve_relocation_plan, build_root_agent
from app.config import AgentRuntimeConfig
from app.prompts import COORDINATOR_INSTRUCTION, RESIDENCY_SPECIALIST_INSTRUCTION
from app.schemas import RelocationPlanOutput
from app.tools import requires_deposit_confirmation


def _find_agent(root, name: str):
    if root.name == name:
        return root
    for child in getattr(root, "sub_agents", []) or []:
        found = _find_agent(child, name)
        if found is not None:
            return found
    return None


def test_multi_agent_topology_and_unique_parents():
    root = build_root_agent()
    assert root.name == "relocation_coordinator"

    pipeline = _find_agent(root, "full_relocation_plan_pipeline")
    assert isinstance(pipeline, SequentialAgent)

    fanout = _find_agent(root, "family_research_fanout")
    assert isinstance(fanout, ParallelAgent)
    assert {a.name for a in fanout.sub_agents} == {
        "residency_researcher",
        "housing_researcher",
        "school_researcher",
    }

    loop = _find_agent(root, "plan_refinement_loop")
    assert isinstance(loop, LoopAgent)
    assert [a.name for a in loop.sub_agents] == [
        "relocation_planner",
        "plan_critic_agent",
    ]


def test_strategic_model_routing():
    cfg = AgentRuntimeConfig(
        fast_model="gemini-2.5-flash",
        reasoning_model="gemini-2.5-pro",
    )
    root = build_root_agent(cfg)

    # Fast tier for coordinator, housing, school, and critic
    for fast_name in (
        "relocation_coordinator",
        "housing_specialist",
        "school_specialist",
        "housing_researcher",
        "school_researcher",
        "plan_critic_agent",
    ):
        assert _find_agent(root, fast_name).model == "gemini-2.5-flash"

    # Reasoning tier for residency eligibility and master relocation planner
    for pro_name in (
        "residency_specialist",
        "residency_researcher",
        "relocation_planner",
    ):
        assert _find_agent(root, pro_name).model == "gemini-2.5-pro"


def test_planner_output_schema_and_critic_loop_escalation():
    root = build_root_agent()
    planner = _find_agent(root, "relocation_planner")
    assert planner.output_schema is RelocationPlanOutput
    assert not planner.tools

    fake_ctx = SimpleNamespace(actions=SimpleNamespace(escalate=False))
    res = approve_relocation_plan("All 5 relocation checks passed.", fake_ctx)
    assert res["status"] == "approved"
    assert fake_ctx.actions.escalate is True


def test_hitl_confirmation_hooks_configured():
    root = build_root_agent()

    residency = _find_agent(root, "residency_specialist")
    res_tools = {t.name: t for t in residency.tools if isinstance(t, FunctionTool)}
    assert res_tools["submit_residency_preapplication_packet"]._require_confirmation is True

    school = _find_agent(root, "school_specialist")
    sch_tools = {t.name: t for t in school.tools if isinstance(t, FunctionTool)}
    assert sch_tools["submit_school_admission_inquiry"]._require_confirmation is True

    housing = _find_agent(root, "housing_specialist")
    hou_tools = {t.name: t for t in housing.tools if isinstance(t, FunctionTool)}
    assert (
        hou_tools["schedule_property_viewing_hold"]._require_confirmation
        is requires_deposit_confirmation
    )


def test_constitutions_include_safety_and_legal_disclaimers():
    assert "not formal legal or immigration advice" in COORDINATOR_INSTRUCTION
    assert "synthetic" in RESIDENCY_SPECIALIST_INSTRUCTION.lower()
    assert "PII" in COORDINATOR_INSTRUCTION
