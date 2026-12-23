"""Strict Pydantic v2 JSON schemas for tool inputs, tool outputs, and plans."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SupportedCountry = Literal["portugal", "netherlands", "spain", "japan"]
CurriculumChoice = Literal["IB", "British", "American", "Bilingual", "Local", "any"]
VisaTrackChoice = Literal[
    "skilled_worker",
    "digital_nomad",
    "eu_blue_card",
    "intra_company_transfer",
    "any",
]


class ToolErrorOutput(BaseModel):
    """Structured error response giving the LLM clear recovery instructions."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["error"] = "error"
    error_code: str = Field(..., description="Machine-readable error category.")
    message: str = Field(..., description="Human-readable explanation of what failed.")
    recovery_instruction: str = Field(
        ...,
        description="Explicit next step instructing the LLM how to recover or re-query.",
    )
    valid_options: list[str] = Field(
        default_factory=list,
        description="Optional list of valid parameter values the LLM can choose from.",
    )


# ---------------------------------------------------------------------------
# Tool Input Schemas (validated strictly inside every tool)
# ---------------------------------------------------------------------------


class ResidencyQueryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    country: SupportedCountry = Field(
        ..., description="Destination country (portugal, netherlands, spain, japan)."
    )
    visa_track: VisaTrackChoice = Field(
        default="any",
        description="Optional visa category filter or 'any' for all tracks.",
    )


class VisaEligibilityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    country: SupportedCountry
    visa_track: Literal[
        "skilled_worker",
        "digital_nomad",
        "eu_blue_card",
        "intra_company_transfer",
    ]
    monthly_household_income_eur: int = Field(..., ge=0, le=500_000)
    liquid_savings_eur: int = Field(..., ge=0, le=50_000_000)
    num_dependents: int = Field(..., ge=0, le=12)


class HousingSearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    country: SupportedCountry
    max_monthly_rent_eur: int = Field(..., ge=500, le=50_000)
    min_bedrooms: int = Field(default=2, ge=1, le=10)
    pets_required: bool = Field(default=False)
    neighborhood: str = Field(default="any")


class SchoolSearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    country: SupportedCountry
    child_ages: list[int] = Field(..., min_length=1, max_length=8)
    max_annual_tuition_eur: int = Field(default=25_000, ge=0, le=100_000)
    curriculum: CurriculumChoice = Field(default="any")


class CommuteMatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    country: SupportedCountry
    max_monthly_rent_eur: int = Field(..., ge=500, le=50_000)
    min_bedrooms: int = Field(default=2, ge=1, le=10)
    child_ages: list[int] = Field(..., min_length=1, max_length=8)
    max_commute_minutes: int = Field(default=30, ge=5, le=90)
    curriculum: CurriculumChoice = Field(default="any")
    pets_required: bool = Field(default=False)


class PropertyViewingHoldInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    listing_id: str = Field(..., min_length=5, max_length=32)
    preferred_date_iso: str = Field(
        ...,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="ISO date YYYY-MM-DD for the property viewing.",
    )
    refundable_hold_deposit_eur: int = Field(default=0, ge=0, le=5_000)


class SchoolInquiryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    school_id: str = Field(..., min_length=5, max_length=32)
    child_ages: list[int] = Field(..., min_length=1, max_length=8)
    target_start_term: str = Field(..., min_length=3, max_length=40)


class ResidencyPacketInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    country: SupportedCountry
    visa_track: Literal[
        "skilled_worker",
        "digital_nomad",
        "eu_blue_card",
        "intra_company_transfer",
    ]
    family_size: int = Field(..., ge=1, le=15)
    target_move_month: str = Field(
        ...,
        pattern=r"^\d{4}-\d{2}$",
        description="Target relocation month formatted as YYYY-MM.",
    )


# ---------------------------------------------------------------------------
# Tool & Planner Output Schemas
# ---------------------------------------------------------------------------


class VisaTrackSummary(BaseModel):
    track_id: str
    name: str
    min_monthly_income_eur: int
    min_savings_eur: int
    allows_dependents: bool
    dependent_income_uplift_pct: int
    estimated_processing_weeks: int
    required_documents: list[str]


class ResidencyRequirementsOutput(BaseModel):
    status: Literal["ok"] = "ok"
    country: str
    city: str
    disclaimer: str
    tracks: list[VisaTrackSummary]


class VisaEligibilityOutput(BaseModel):
    status: Literal["ok"] = "ok"
    country: str
    visa_track: str
    eligible: bool
    required_monthly_income_eur: int
    required_savings_eur: int
    gaps: list[str]
    estimated_processing_weeks: int
    next_steps: list[str]
    disclaimer: str


class HousingListing(BaseModel):
    listing_id: str
    country: str
    city: str
    neighborhood: str
    title: str
    bedrooms: int
    monthly_rent_eur: int
    pet_friendly: bool
    holding_deposit_eur: int
    highlights: list[str]


class HousingSearchOutput(BaseModel):
    status: Literal["ok"] = "ok"
    country: str
    total_matches: int
    listings: list[HousingListing]


class SchoolListing(BaseModel):
    school_id: str
    country: str
    city: str
    neighborhood: str
    name: str
    curriculum: str
    min_age: int
    max_age: int
    annual_tuition_eur: int
    languages: list[str]
    waitlist_status: str


class SchoolSearchOutput(BaseModel):
    status: Literal["ok"] = "ok"
    country: str
    total_matches: int
    schools: list[SchoolListing]


class HousingSchoolMatch(BaseModel):
    listing_id: str
    housing_title: str
    housing_neighborhood: str
    monthly_rent_eur: int
    school_id: str
    school_name: str
    school_neighborhood: str
    curriculum: str
    annual_tuition_eur: int
    estimated_commute_minutes: int


class CommuteMatchOutput(BaseModel):
    status: Literal["ok"] = "ok"
    country: str
    total_pairs: int
    recommended_pairs: list[HousingSchoolMatch]


class ActionConfirmationOutput(BaseModel):
    status: Literal["ok"] = "ok"
    action_type: str
    reference_id: str
    summary: str
    details: dict[str, Any]
    synthetic_notice: str


class RelocationPlanOutput(BaseModel):
    """Structured final relocation plan output schema for the planner agent."""

    destination_country: str = Field(..., description="Target relocation country.")
    destination_city: str = Field(..., description="Primary target city.")
    recommended_visa_track: str = Field(..., description="Best-fit synthetic visa track.")
    residency_checklist: list[str] = Field(
        ..., description="Ordered residency preparation steps."
    )
    recommended_housing_options: list[str] = Field(
        ..., description="Top matching housing IDs and neighborhood rationales."
    )
    recommended_school_options: list[str] = Field(
        ..., description="Top matching school IDs, curricula, and commute fit."
    )
    estimated_monthly_cost_summary: str = Field(
        ..., description="Combined rent and amortized monthly tuition overview."
    )
    suggested_next_actions_requiring_confirmation: list[str] = Field(
        ...,
        description="High-stakes actions (viewing hold, school inquiry, pre-app) awaiting human approval.",
    )
    non_legal_advice_disclaimer: str = Field(
        ...,
        description="Explicit disclaimer noting synthetic toy data and non-legal immigration guidance.",
    )
