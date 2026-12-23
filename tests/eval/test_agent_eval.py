"""Automated evaluation suite: offline golden trajectory checks + live ADK AgentEvaluator."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from google.adk.evaluation.agent_evaluator import AgentEvaluator
from google.adk.tools import FunctionTool

from app.agent import root_agent
from app.tools import (
    assess_family_visa_eligibility,
    get_country_residency_requirements,
    match_housing_and_school_commute,
    search_family_housing_listings,
    search_international_and_local_schools,
)

EVAL_DIR = Path(__file__).resolve().parent
GOLDEN_EVALSET_PATH = EVAL_DIR / "relocation_golden.evalset.json"
EVAL_CONFIG_PATH = EVAL_DIR / "test_config.json"

TOOL_REGISTRY: dict[str, Any] = {
    "get_country_residency_requirements": get_country_residency_requirements,
    "assess_family_visa_eligibility": assess_family_visa_eligibility,
    "search_family_housing_listings": search_family_housing_listings,
    "search_international_and_local_schools": search_international_and_local_schools,
    "match_housing_and_school_commute": match_housing_and_school_commute,
}


def _collect_registered_tool_names(agent: Any) -> set[str]:
    names: set[str] = set()
    for tool in getattr(agent, "tools", []) or []:
        if isinstance(tool, FunctionTool):
            names.add(tool.name)
        elif hasattr(tool, "__name__"):
            names.add(tool.__name__)
    for child in getattr(agent, "sub_agents", []) or []:
        names |= _collect_registered_tool_names(child)
    return names


def test_golden_evalset_schema_and_static_regression_replay():
    """Statically validate golden dataset cases and replay expected tool trajectories."""
    evalset = json.loads(GOLDEN_EVALSET_PATH.read_text(encoding="utf-8"))
    config = json.loads(EVAL_CONFIG_PATH.read_text(encoding="utf-8"))

    assert evalset["eval_set_id"] == "expat_relocation_golden_v1"
    assert len(evalset["eval_cases"]) >= 5
    assert config["criteria"]["tool_trajectory_avg_score"] >= 0.8

    registered_tools = _collect_registered_tool_names(root_agent)

    for case in evalset["eval_cases"]:
        eval_id = case["eval_id"]
        for turn in case["conversation"]:
            tool_uses = turn["intermediate_data"]["tool_uses"]
            assert len(tool_uses) >= 1
            for call in tool_uses:
                tool_name = call["name"]
                assert tool_name in registered_tools, (
                    f"{eval_id}: tool '{tool_name}' missing from agent hierarchy"
                )
                result = TOOL_REGISTRY[tool_name](**call["args"])
                if eval_id == "unsupported_country_guided_recovery":
                    assert result["status"] == "error"
                    assert result["error_code"] == "UNSUPPORTED_COUNTRY"
                    assert result["recovery_instruction"]
                else:
                    assert result["status"] == "ok", f"{eval_id} failed: {result}"


@pytest.mark.asyncio
@pytest.mark.skipif(
    os.getenv("RUN_LIVE_EVALS", "false").lower() != "true",
    reason="Set RUN_LIVE_EVALS=true with Argolis Vertex AI credentials to run live LLM evals.",
)
async def test_live_adk_agent_evaluator():
    """Run live end-to-end ADK trajectory and response evaluation against golden evalset."""
    await AgentEvaluator.evaluate(
        agent_module="app.agent",
        eval_dataset_file_path_or_dir=str(GOLDEN_EVALSET_PATH),
    )
