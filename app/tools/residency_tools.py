"""Residency and family visa eligibility tools with strict schemas and guided recovery."""

from __future__ import annotations

import math
from typing import Any

from pydantic import ValidationError

from app.schemas import (
    ResidencyQueryInput,
    ResidencyRequirementsOutput,
    VisaEligibilityInput,
    VisaEligibilityOutput,
    VisaTrackSummary,
)
from app.tools.error_helpers import (
    SUPPORTED_COUNTRIES,
    build_guided_error,
    handle_validation_error,
    load_catalog,
)


def get_country_residency_requirements(
    country: str,
    visa_track: str = "any",
) -> dict[str, Any]:
    """Retrieve synthetic family residency visa tracks, thresholds, and document checklists.

    Use this tool whenever an expat family asks about visa types, income/savings thresholds,
    processing timelines, or required residency documents for a destination country.

    Args:
        country: Destination country name (case-insensitive). Supported values:
            'portugal', 'netherlands', 'spain', 'japan'.
        visa_track: Specific visa track to filter by ('skilled_worker', 'digital_nomad',
            'eu_blue_card', 'intra_company_transfer') or 'any' to return all tracks.

    Returns:
        A JSON-serializable dictionary matching ResidencyRequirementsOutput when
        status == 'ok', or ToolErrorOutput with recovery_instruction when status == 'error'.
    """
    normalized_country = country.strip().lower()
    normalized_track = visa_track.strip().lower()

    if normalized_country not in SUPPORTED_COUNTRIES:
        return build_guided_error(
            error_code="UNSUPPORTED_COUNTRY",
            message=f"Country '{country}' is not in the synthetic relocation catalog.",
            recovery_instruction=(
                "Inform the family that this demo covers Portugal, Netherlands, Spain, and "
                "Japan, and ask which of those supported countries they would like to explore."
            ),
            valid_options=SUPPORTED_COUNTRIES,
        )

    try:
        validated = ResidencyQueryInput.model_validate(
            {"country": normalized_country, "visa_track": normalized_track}
        )
    except ValidationError as exc:
        return handle_validation_error(exc, "get_country_residency_requirements")

    catalog = load_catalog()
    country_entry = catalog["residency_rules"][validated.country]
    raw_tracks = country_entry["tracks"]

    if validated.visa_track != "any":
        filtered = [t for t in raw_tracks if t["track_id"] == validated.visa_track]
        if not filtered:
            available = [t["track_id"] for t in raw_tracks]
            return build_guided_error(
                error_code="VISA_TRACK_NOT_AVAILABLE",
                message=(
                    f"Visa track '{validated.visa_track}' is not offered for "
                    f"{validated.country.title()} in this catalog."
                ),
                recovery_instruction=(
                    "Re-call get_country_residency_requirements using one of valid_options "
                    "or pass visa_track='any' to compare available options."
                ),
                valid_options=available,
            )
        raw_tracks = filtered

    output = ResidencyRequirementsOutput(
        country=validated.country,
        city=country_entry["city"],
        disclaimer=catalog["metadata"]["synthetic_disclaimer"],
        tracks=[VisaTrackSummary.model_validate(t) for t in raw_tracks],
    )
    return output.model_dump(mode="json")


def assess_family_visa_eligibility(
    country: str,
    visa_track: str,
    monthly_household_income_eur: int,
    liquid_savings_eur: int,
    num_dependents: int,
) -> dict[str, Any]:
    """Evaluate whether a family meets synthetic income and savings rules for a visa track.

    Use this tool after gathering a family's household income, savings, and number of
    dependents (spouse + children) to check eligibility and identify specific gaps.

    Args:
        country: Destination country ('portugal', 'netherlands', 'spain', 'japan').
        visa_track: Target visa track ('skilled_worker', 'digital_nomad',
            'eu_blue_card', 'intra_company_transfer').
        monthly_household_income_eur: Net/gross monthly household income in EUR (>= 0).
        liquid_savings_eur: Available liquid savings in EUR (>= 0).
        num_dependents: Number of accompanying dependents (spouse/partner + children, 0-12).

    Returns:
        A JSON-serializable dictionary matching VisaEligibilityOutput when status == 'ok',
        or ToolErrorOutput with actionable recovery_instruction when status == 'error'.
    """
    normalized_country = country.strip().lower()
    normalized_track = visa_track.strip().lower()

    if normalized_country not in SUPPORTED_COUNTRIES:
        return build_guided_error(
            error_code="UNSUPPORTED_COUNTRY",
            message=f"Country '{country}' is not supported.",
            recovery_instruction=(
                "Ask the user to pick one of the supported countries in valid_options."
            ),
            valid_options=SUPPORTED_COUNTRIES,
        )

    try:
        validated = VisaEligibilityInput.model_validate(
            {
                "country": normalized_country,
                "visa_track": normalized_track,
                "monthly_household_income_eur": monthly_household_income_eur,
                "liquid_savings_eur": liquid_savings_eur,
                "num_dependents": num_dependents,
            }
        )
    except ValidationError as exc:
        return handle_validation_error(exc, "assess_family_visa_eligibility")

    catalog = load_catalog()
    tracks = catalog["residency_rules"][validated.country]["tracks"]
    matched = next((t for t in tracks if t["track_id"] == validated.visa_track), None)
    if not matched:
        available = [t["track_id"] for t in tracks]
        return build_guided_error(
            error_code="VISA_TRACK_NOT_AVAILABLE",
            message=(
                f"Track '{validated.visa_track}' does not exist for "
                f"{validated.country.title()}."
            ),
            recovery_instruction=(
                "Retry assess_family_visa_eligibility using one of the track IDs in "
                "valid_options."
            ),
            valid_options=available,
        )

    uplift_multiplier = 1.0 + (
        (matched["dependent_income_uplift_pct"] / 100.0) * validated.num_dependents
    )
    required_income = math.ceil(matched["min_monthly_income_eur"] * uplift_multiplier)
    required_savings = matched["min_savings_eur"]

    gaps: list[str] = []
    if validated.monthly_household_income_eur < required_income:
        shortfall = required_income - validated.monthly_household_income_eur
        gaps.append(
            f"Monthly income is €{shortfall} below the estimated €{required_income}/month "
            f"threshold for {validated.num_dependents} dependent(s)."
        )
    if validated.liquid_savings_eur < required_savings:
        shortfall = required_savings - validated.liquid_savings_eur
        gaps.append(
            f"Liquid savings are €{shortfall} below the estimated €{required_savings} reserve."
        )

    eligible = len(gaps) == 0
    next_steps = (
        [
            "Gather apostilled passports, marriage, and birth certificates.",
            "Obtain synthetic family health coverage meeting local rules.",
            "Optionally prepare a mock pre-application packet (requires your explicit confirmation).",
        ]
        if eligible
        else [
            "Compare alternative visa tracks via get_country_residency_requirements(visa_track='any').",
            "Consider building liquid savings or verifying employer sponsorship options.",
        ]
    )

    output = VisaEligibilityOutput(
        country=validated.country,
        visa_track=validated.visa_track,
        eligible=eligible,
        required_monthly_income_eur=required_income,
        required_savings_eur=required_savings,
        gaps=gaps,
        estimated_processing_weeks=matched["estimated_processing_weeks"],
        next_steps=next_steps,
        disclaimer=catalog["metadata"]["synthetic_disclaimer"],
    )
    return output.model_dump(mode="json")
