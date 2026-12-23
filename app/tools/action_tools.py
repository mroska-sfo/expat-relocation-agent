"""High-stakes synthetic action tools designed for ADK Human-in-the-Loop confirmation."""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import ValidationError

from app.schemas import (
    ActionConfirmationOutput,
    PropertyViewingHoldInput,
    ResidencyPacketInput,
    SchoolInquiryInput,
)
from app.tools.error_helpers import (
    SUPPORTED_COUNTRIES,
    build_guided_error,
    handle_validation_error,
    load_catalog,
)


def requires_deposit_confirmation(
    listing_id: str,
    preferred_date_iso: str,
    refundable_hold_deposit_eur: int = 0,
) -> bool:
    """Dynamic ADK HITL predicate: require human approval whenever a deposit is involved."""
    del listing_id, preferred_date_iso
    return refundable_hold_deposit_eur > 0


def schedule_property_viewing_hold(
    listing_id: str,
    preferred_date_iso: str,
    refundable_hold_deposit_eur: int = 0,
) -> dict[str, Any]:
    """Schedule a synthetic property viewing and optional refundable holding deposit.

    High-stakes action: when refundable_hold_deposit_eur > 0, ADK pauses execution for
    explicit human confirmation before running this tool.

    Args:
        listing_id: Exact synthetic listing ID from search_family_housing_listings
            (e.g., 'HOM-LIS-001').
        preferred_date_iso: Requested viewing date formatted as YYYY-MM-DD.
        refundable_hold_deposit_eur: Optional synthetic holding deposit in EUR (0-5000).

    Returns:
        ActionConfirmationOutput with synthetic booking reference when status == 'ok',
        or ToolErrorOutput with valid listing IDs when listing_id is unknown.
    """
    try:
        validated = PropertyViewingHoldInput.model_validate(
            {
                "listing_id": listing_id.strip().upper(),
                "preferred_date_iso": preferred_date_iso.strip(),
                "refundable_hold_deposit_eur": refundable_hold_deposit_eur,
            }
        )
    except ValidationError as exc:
        return handle_validation_error(exc, "schedule_property_viewing_hold")

    catalog = load_catalog()
    home = next(
        (h for h in catalog["housing_listings"] if h["listing_id"] == validated.listing_id),
        None,
    )
    if not home:
        valid_ids = [h["listing_id"] for h in catalog["housing_listings"]]
        return build_guided_error(
            error_code="LISTING_NOT_FOUND",
            message=f"Listing ID '{validated.listing_id}' does not exist.",
            recovery_instruction=(
                "Call search_family_housing_listings first to obtain a valid listing_id "
                "from valid_options, then confirm with the user before retrying."
            ),
            valid_options=valid_ids,
        )

    ref_id = f"VIEW-{uuid.uuid4().hex[:8].upper()}"
    output = ActionConfirmationOutput(
        action_type="property_viewing_hold",
        reference_id=ref_id,
        summary=(
            f"Reserved synthetic viewing for '{home['title']}' ({home['neighborhood']}) "
            f"on {validated.preferred_date_iso} with €{validated.refundable_hold_deposit_eur} hold."
        ),
        details={
            "listing_id": home["listing_id"],
            "city": home["city"],
            "neighborhood": home["neighborhood"],
            "date": validated.preferred_date_iso,
            "hold_deposit_eur": validated.refundable_hold_deposit_eur,
        },
        synthetic_notice="Synthetic mock reservation only—no real payment or booking was made.",
    )
    return output.model_dump(mode="json")


def submit_school_admission_inquiry(
    school_id: str,
    child_ages: list[int],
    target_start_term: str,
) -> dict[str, Any]:
    """Submit a synthetic admissions inquiry packet to a selected school.

    High-stakes action: always gated by ADK FunctionTool(require_confirmation=True)
    because it initiates an external school admissions communication on the family's behalf.

    Args:
        school_id: Exact synthetic school ID from search_international_and_local_schools
            (e.g., 'SCH-LIS-001').
        child_ages: List of ages of children applying (e.g., [6, 10]).
        target_start_term: Desired entry term (e.g., 'Fall 2027').

    Returns:
        ActionConfirmationOutput with synthetic inquiry reference when status == 'ok',
        or ToolErrorOutput with valid school IDs when school_id is invalid.
    """
    try:
        validated = SchoolInquiryInput.model_validate(
            {
                "school_id": school_id.strip().upper(),
                "child_ages": child_ages,
                "target_start_term": target_start_term.strip(),
            }
        )
    except ValidationError as exc:
        return handle_validation_error(exc, "submit_school_admission_inquiry")

    catalog = load_catalog()
    school = next(
        (s for s in catalog["schools"] if s["school_id"] == validated.school_id),
        None,
    )
    if not school:
        valid_ids = [s["school_id"] for s in catalog["schools"]]
        return build_guided_error(
            error_code="SCHOOL_NOT_FOUND",
            message=f"School ID '{validated.school_id}' was not found.",
            recovery_instruction=(
                "Run search_international_and_local_schools first and retry with an exact "
                "school_id from valid_options."
            ),
            valid_options=valid_ids,
        )

    ref_id = f"ADM-{uuid.uuid4().hex[:8].upper()}"
    output = ActionConfirmationOutput(
        action_type="school_admission_inquiry",
        reference_id=ref_id,
        summary=(
            f"Submitted synthetic admissions inquiry to {school['name']} for child ages "
            f"{validated.child_ages} targeting {validated.target_start_term}."
        ),
        details={
            "school_id": school["school_id"],
            "school_name": school["name"],
            "curriculum": school["curriculum"],
            "child_ages": validated.child_ages,
            "target_start_term": validated.target_start_term,
        },
        synthetic_notice="Synthetic mock inquiry only—no external email or application was sent.",
    )
    return output.model_dump(mode="json")


def submit_residency_preapplication_packet(
    country: str,
    visa_track: str,
    family_size: int,
    target_move_month: str,
) -> dict[str, Any]:
    """Generate and queue a synthetic residency pre-application packet for review.

    High-stakes action: always gated by ADK FunctionTool(require_confirmation=True)
    so a human explicitly approves submitting immigration-related pre-application data.

    Args:
        country: Destination country ('portugal', 'netherlands', 'spain', 'japan').
        visa_track: Selected visa track ('skilled_worker', 'digital_nomad',
            'eu_blue_card', 'intra_company_transfer').
        family_size: Total people relocating (adults + children, 1-15).
        target_move_month: Target relocation month formatted as YYYY-MM (e.g., '2027-09').

    Returns:
        ActionConfirmationOutput with synthetic packet reference when status == 'ok',
        or ToolErrorOutput with valid recovery options when inputs are invalid.
    """
    normalized_country = country.strip().lower()
    if normalized_country not in SUPPORTED_COUNTRIES:
        return build_guided_error(
            error_code="UNSUPPORTED_COUNTRY",
            message=f"Country '{country}' is not supported.",
            recovery_instruction="Select one of the supported countries in valid_options.",
            valid_options=SUPPORTED_COUNTRIES,
        )

    try:
        validated = ResidencyPacketInput.model_validate(
            {
                "country": normalized_country,
                "visa_track": visa_track.strip().lower(),
                "family_size": family_size,
                "target_move_month": target_move_month.strip(),
            }
        )
    except ValidationError as exc:
        return handle_validation_error(exc, "submit_residency_preapplication_packet")

    catalog = load_catalog()
    tracks = catalog["residency_rules"][validated.country]["tracks"]
    if not any(t["track_id"] == validated.visa_track for t in tracks):
        available = [t["track_id"] for t in tracks]
        return build_guided_error(
            error_code="VISA_TRACK_NOT_AVAILABLE",
            message=f"Track '{validated.visa_track}' is not offered in {validated.country.title()}.",
            recovery_instruction="Retry using one of the valid tracks in valid_options.",
            valid_options=available,
        )

    ref_id = f"RES-{uuid.uuid4().hex[:8].upper()}"
    output = ActionConfirmationOutput(
        action_type="residency_preapplication_packet",
        reference_id=ref_id,
        summary=(
            f"Prepared synthetic {validated.visa_track} pre-application packet for "
            f"{validated.country.title()} (family of {validated.family_size}, "
            f"target {validated.target_move_month})."
        ),
        details={
            "country": validated.country,
            "visa_track": validated.visa_track,
            "family_size": validated.family_size,
            "target_move_month": validated.target_move_month,
        },
        synthetic_notice=(
            "Synthetic mock packet only—consult a licensed immigration attorney before "
            "filing real government paperwork."
        ),
    )
    return output.model_dump(mode="json")
