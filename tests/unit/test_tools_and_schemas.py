"""Unit tests for Milestone 1: strict schemas, descriptive tools, and guided error handling."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.schemas import HousingSearchInput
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


def test_strict_schema_forbids_extra_fields():
    with pytest.raises(ValidationError):
        HousingSearchInput.model_validate(
            {"country": "portugal", "max_monthly_rent_eur": 3000, "unexpected_key": True}
        )


def test_residency_requirements_happy_path_and_guided_error():
    ok = get_country_residency_requirements("Portugal")
    assert ok["status"] == "ok"
    assert len(ok["tracks"]) >= 2

    err = get_country_residency_requirements("Mars")
    assert err["status"] == "error"
    assert err["error_code"] == "UNSUPPORTED_COUNTRY"
    assert "portugal" in err["valid_options"]
    assert len(err["recovery_instruction"]) > 20


def test_visa_eligibility_calculates_dependent_uplift():
    result = assess_family_visa_eligibility(
        country="portugal",
        visa_track="digital_nomad",
        monthly_household_income_eur=6500,
        liquid_savings_eur=20000,
        num_dependents=2,
    )
    assert result["status"] == "ok"
    assert result["eligible"] is True
    assert result["required_monthly_income_eur"] == 5250


def test_housing_search_filters_and_guided_empty_recovery():
    ok = search_family_housing_listings(
        country="netherlands",
        max_monthly_rent_eur=3000,
        min_bedrooms=3,
        pets_required=True,
    )
    assert ok["status"] == "ok"
    assert ok["total_matches"] >= 1
    assert all(h["pet_friendly"] for h in ok["listings"])

    err = search_family_housing_listings(
        country="netherlands",
        max_monthly_rent_eur=900,
        min_bedrooms=4,
    )
    assert err["status"] == "error"
    assert err["error_code"] == "NO_HOUSING_MATCHES"
    assert "starts at" in err["recovery_instruction"]


def test_school_search_and_commute_pairing():
    schools = search_international_and_local_schools(
        country="spain",
        child_ages=[6, 10],
        max_annual_tuition_eur=12000,
        curriculum="IB",
    )
    assert schools["status"] == "ok"
    assert schools["schools"][0]["school_id"] == "SCH-VLC-001"

    pairs = match_housing_and_school_commute(
        country="spain",
        max_monthly_rent_eur=2700,
        min_bedrooms=3,
        child_ages=[6, 10],
        max_commute_minutes=25,
        curriculum="IB",
        pets_required=True,
    )
    assert pairs["status"] == "ok"
    assert pairs["recommended_pairs"][0]["estimated_commute_minutes"] <= 25


def test_high_stakes_actions_and_dynamic_hitl_predicate():
    assert requires_deposit_confirmation("HOM-LIS-001", "2027-05-10", 0) is False
    assert requires_deposit_confirmation("HOM-LIS-001", "2027-05-10", 500) is True

    hold = schedule_property_viewing_hold("HOM-LIS-001", "2027-05-10", 500)
    assert hold["status"] == "ok"
    assert hold["reference_id"].startswith("VIEW-")

    bad_hold = schedule_property_viewing_hold("HOM-DOES-NOT-EXIST", "2027-05-10", 0)
    assert bad_hold["status"] == "error"
    assert bad_hold["error_code"] == "LISTING_NOT_FOUND"
    assert "HOM-LIS-001" in bad_hold["valid_options"]

    inquiry = submit_school_admission_inquiry("SCH-LIS-001", [6, 10], "Fall 2027")
    assert inquiry["status"] == "ok"
    assert inquiry["reference_id"].startswith("ADM-")

    packet = submit_residency_preapplication_packet("portugal", "digital_nomad", 4, "2027-08")
    assert packet["status"] == "ok"
    assert packet["reference_id"].startswith("RES-")
