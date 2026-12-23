"""Expat Family Relocation Concierge — ADK Multi-Agent Orchestration Entrypoint."""

from __future__ import annotations

from typing import Any

from google.adk.agents import LlmAgent, LoopAgent, ParallelAgent, SequentialAgent
from google.adk.apps.app import App, EventsCompactionConfig
from google.adk.apps.llm_event_summarizer import LlmEventSummarizer
from google.adk.models import Gemini
from google.adk.tools import FunctionTool
from google.adk.tools.tool_context import ToolContext

from app.config import AgentRuntimeConfig, load_runtime_config
from app.memory import (
    after_agent_memory_callback,
    memory_consolidator,
    retrieve_family_memory_and_guides,
)
from app.observability import configure_structured_logging, configure_tracing
from app.plugins import ObservabilityPlugin, SafetyAndPolicyPlugin
from app.prompts import (
    COORDINATOR_INSTRUCTION,
    HOUSING_RESEARCHER_INSTRUCTION,
    HOUSING_SPECIALIST_INSTRUCTION,
    PLAN_CRITIC_INSTRUCTION,
    RELOCATION_PLANNER_INSTRUCTION,
    RESIDENCY_RESEARCHER_INSTRUCTION,
    RESIDENCY_SPECIALIST_INSTRUCTION,
    SCHOOL_RESEARCHER_INSTRUCTION,
    SCHOOL_SPECIALIST_INSTRUCTION,
)
from app.schemas import RelocationPlanOutput
from app.security import get_pii_redactor
from app.tools import (
    assess_family_visa_eligibility,
    get_country_residency_requirements,
    match_housing_and_school_commute,
    requires_deposit_confirmation,
    schedule_property_viewing_hold,
    search_family_housing_listings,
    search_international_and_local_schools,
    submit_residency_preapplication_packet,
    submit_school_admission_inquiry,
)


def approve_relocation_plan(
    review_summary: str,
    tool_context: ToolContext,
) -> dict[str, Any]:
    """Approve the draft relocation plan and exit the critic refinement loop.

    Called exclusively by `plan_critic_agent` once all budget, age, commute, safety,
    and disclaimer quality checks pass.

    Args:
        review_summary: Brief verification summary listing the passed quality checks.
        tool_context: ADK runtime context used to escalate and exit the LoopAgent.

    Returns:
        Dictionary confirming plan approval and loop exit.
    """
    tool_context.actions.escalate = True
    return {
        "status": "approved",
        "review_summary": review_summary,
    }


def _build_residency_agent(
    *,
    name: str,
    instruction: str,
    config: AgentRuntimeConfig,
    include_action_tools: bool,
    output_key: str | None = None,
) -> LlmAgent:
    """Factory for residency specialist/researcher using the Reasoning model tier."""
    tools: list[Any] = [
        FunctionTool(get_country_residency_requirements),
        FunctionTool(assess_family_visa_eligibility),
    ]
    if include_action_tools:
        tools.append(
            FunctionTool(
                submit_residency_preapplication_packet,
                require_confirmation=True,
            )
        )
    kwargs: dict[str, Any] = {}
    if output_key:
        kwargs["output_key"] = output_key

    return LlmAgent(
        name=name,
        model=config.select_model("reasoning"),
        description=(
            "Evaluates country residency tracks, family visa eligibility, document "
            "checklists, and gated mock pre-application packets."
        ),
        instruction=instruction,
        tools=tools,
        **kwargs,
    )


def _build_housing_agent(
    *,
    name: str,
    instruction: str,
    config: AgentRuntimeConfig,
    include_action_tools: bool,
    output_key: str | None = None,
) -> LlmAgent:
    """Factory for housing specialist/researcher using the Fast model tier."""
    tools: list[Any] = [FunctionTool(search_family_housing_listings)]
    if include_action_tools:
        tools.append(
            FunctionTool(
                schedule_property_viewing_hold,
                require_confirmation=requires_deposit_confirmation,
            )
        )
    kwargs: dict[str, Any] = {}
    if output_key:
        kwargs["output_key"] = output_key

    return LlmAgent(
        name=name,
        model=config.select_model("fast"),
        description=(
            "Searches synthetic family housing listings by budget, bedrooms, pets, and "
            "neighborhood, and schedules confirmation-gated viewing holds."
        ),
        instruction=instruction,
        tools=tools,
        **kwargs,
    )


def _build_school_agent(
    *,
    name: str,
    instruction: str,
    config: AgentRuntimeConfig,
    include_action_tools: bool,
    output_key: str | None = None,
) -> LlmAgent:
    """Factory for school specialist/researcher using the Fast model tier."""
    tools: list[Any] = [
        FunctionTool(search_international_and_local_schools),
        FunctionTool(match_housing_and_school_commute),
    ]
    if include_action_tools:
        tools.append(
            FunctionTool(
                submit_school_admission_inquiry,
                require_confirmation=True,
            )
        )
    kwargs: dict[str, Any] = {}
    if output_key:
        kwargs["output_key"] = output_key

    return LlmAgent(
        name=name,
        model=config.select_model("fast"),
        description=(
            "Finds synthetic international/bilingual schools matching child ages and "
            "curricula, matches school commutes, and submits gated admissions inquiries."
        ),
        instruction=instruction,
        tools=tools,
        **kwargs,
    )


def build_root_agent(config: AgentRuntimeConfig | None = None) -> LlmAgent:
    """Construct the complete multi-agent hierarchy with distinct agent instances."""
    cfg = config or load_runtime_config()

    residency_specialist = _build_residency_agent(
        name="residency_specialist",
        instruction=RESIDENCY_SPECIALIST_INSTRUCTION,
        config=cfg,
        include_action_tools=True,
    )
    housing_specialist = _build_housing_agent(
        name="housing_specialist",
        instruction=HOUSING_SPECIALIST_INSTRUCTION,
        config=cfg,
        include_action_tools=True,
    )
    school_specialist = _build_school_agent(
        name="school_specialist",
        instruction=SCHOOL_SPECIALIST_INSTRUCTION,
        config=cfg,
        include_action_tools=True,
    )

    family_research_fanout = ParallelAgent(
        name="family_research_fanout",
        description=(
            "Concurrently gathers residency rules, family housing listings, and matching "
            "schools/commutes into shared session state."
        ),
        sub_agents=[
            _build_residency_agent(
                name="residency_researcher",
                instruction=RESIDENCY_RESEARCHER_INSTRUCTION,
                config=cfg,
                include_action_tools=False,
                output_key="residency_findings",
            ),
            _build_housing_agent(
                name="housing_researcher",
                instruction=HOUSING_RESEARCHER_INSTRUCTION,
                config=cfg,
                include_action_tools=False,
                output_key="housing_findings",
            ),
            _build_school_agent(
                name="school_researcher",
                instruction=SCHOOL_RESEARCHER_INSTRUCTION,
                config=cfg,
                include_action_tools=False,
                output_key="school_findings",
            ),
        ],
    )

    relocation_planner = LlmAgent(
        name="relocation_planner",
        model=cfg.select_model("reasoning"),
        description="Synthesizes parallel research into a strict RelocationPlanOutput JSON plan.",
        instruction=RELOCATION_PLANNER_INSTRUCTION,
        output_schema=RelocationPlanOutput,
        output_key="draft_relocation_plan",
    )
    plan_critic_agent = LlmAgent(
        name="plan_critic_agent",
        model=cfg.select_model("fast"),
        description="Self-evaluates the draft relocation plan against safety and family rules.",
        instruction=PLAN_CRITIC_INSTRUCTION,
        tools=[FunctionTool(approve_relocation_plan)],
        output_key="critic_feedback",
    )
    plan_refinement_loop = LoopAgent(
        name="plan_refinement_loop",
        description="Iteratively drafts and self-evaluates the family relocation plan.",
        sub_agents=[relocation_planner, plan_critic_agent],
        max_iterations=cfg.max_plan_refinement_iterations,
    )

    full_relocation_plan_pipeline = SequentialAgent(
        name="full_relocation_plan_pipeline",
        description=(
            "Full end-to-end family relocation workflow: parallel residency/housing/school "
            "research followed by structured plan synthesis and self-eval critique."
        ),
        sub_agents=[family_research_fanout, plan_refinement_loop],
    )

    return LlmAgent(
        name="relocation_coordinator",
        model=cfg.select_model("fast"),
        description="Root Expat Family Relocation Concierge coordinating specialist agents.",
        instruction=COORDINATOR_INSTRUCTION,
        tools=[FunctionTool(retrieve_family_memory_and_guides)],
        after_agent_callback=after_agent_memory_callback,
        sub_agents=[
            residency_specialist,
            housing_specialist,
            school_specialist,
            full_relocation_plan_pipeline,
        ],
    )


def build_adk_app(config: AgentRuntimeConfig | None = None) -> App:
    """Wrap root_agent in an ADK App with compaction, guardrails, and observability."""
    cfg = config or load_runtime_config()
    configure_tracing()
    configure_structured_logging()
    memory_consolidator.set_pii_scrubber(get_pii_redactor().redact_text)

    agent = build_root_agent(cfg)
    compaction_config = EventsCompactionConfig(
        compaction_interval=cfg.compaction_interval_turns,
        overlap_size=cfg.compaction_overlap_turns,
        summarizer=LlmEventSummarizer(llm=Gemini(model=cfg.select_model("fast"))),
    )
    return App(
        name=cfg.app_name,
        root_agent=agent,
        events_compaction_config=compaction_config,
        plugins=[SafetyAndPolicyPlugin(), ObservabilityPlugin()],
    )


runtime_config = load_runtime_config()
app = build_adk_app(runtime_config)
root_agent = app.root_agent
