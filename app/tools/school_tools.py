"""School discovery and housing-to-school commute matching tools."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from app.schemas import (
    CommuteMatchInput,
    CommuteMatchOutput,
    HousingSchoolMatch,
    SchoolListing,
    SchoolSearchInput,
    SchoolSearchOutput,
)
from app.tools.error_helpers import (
    SUPPORTED_COUNTRIES,
    build_guided_error,
    handle_validation_error,
    load_catalog,
)


def _estimate_commute_minutes(
    catalog: dict[str, Any],
    country: str,
    home_neighborhood: str,
    school_neighborhood: str,
) -> int:
    """Return synthetic door-to-door commute time in minutes between neighborhoods."""
    if home_neighborhood.lower() == school_neighborhood.lower():
        return 10
    matrix = catalog["commute_minutes"].get(country, {})
    key_ab = f"{home_neighborhood}|{school_neighborhood}"
    key_ba = f"{school_neighborhood}|{home_neighborhood}"
    return int(matrix.get(key_ab, matrix.get(key_ba, 30)))


def _normalize_curriculum(curriculum: str) -> str:
    lookup = {
        "ib": "IB",
        "british": "British",
        "american": "American",
        "bilingual": "Bilingual",
        "local": "Local",
        "any": "any",
    }
    return lookup.get(curriculum.strip().lower(), curriculum.strip())


def search_international_and_local_schools(
    country: str,
    child_ages: list[int],
    max_annual_tuition_eur: int = 25_000,
    curriculum: str = "any",
) -> dict[str, Any]:
    """Search synthetic international, bilingual, and local schools for a family's children.

    Use this tool to find schools in the destination country that accommodate every child's
    age, fit the annual tuition budget, and match preferred curriculum.

    Args:
        country: Destination country ('portugal', 'netherlands', 'spain', 'japan').
        child_ages: Non-empty list of ages for all school-age children (e.g., [6, 10]).
        max_annual_tuition_eur: Maximum annual tuition per child in EUR (default 25000).
        curriculum: Preferred curriculum ('IB', 'British', 'American', 'Bilingual',
            'Local', or 'any').

    Returns:
        A JSON-serializable dictionary matching SchoolSearchOutput when status == 'ok',
        or ToolErrorOutput with recovery guidance when no schools cover all child ages/filters.
    """
    normalized_country = country.strip().lower()
    if normalized_country not in SUPPORTED_COUNTRIES:
        return build_guided_error(
            error_code="UNSUPPORTED_COUNTRY",
            message=f"Country '{country}' is not in the synthetic school directory.",
            recovery_instruction=(
                "Ask the family to select one of the supported countries in valid_options."
            ),
            valid_options=SUPPORTED_COUNTRIES,
        )

    try:
        validated = SchoolSearchInput.model_validate(
            {
                "country": normalized_country,
                "child_ages": child_ages,
                "max_annual_tuition_eur": max_annual_tuition_eur,
                "curriculum": _normalize_curriculum(curriculum),
            }
        )
    except ValidationError as exc:
        return handle_validation_error(exc, "search_international_and_local_schools")

    if any(age < 2 or age > 19 for age in validated.child_ages):
        return build_guided_error(
            error_code="OUT_OF_SCHOOL_AGE_RANGE",
            message=f"Child ages {validated.child_ages} include ages outside school range (2-19).",
            recovery_instruction=(
                "Confirm each child's age with the parent and only pass school-age children "
                "(ages 2 to 19) to search_international_and_local_schools."
            ),
        )

    catalog = load_catalog()
    country_schools = [
        s for s in catalog["schools"] if s["country"] == validated.country
    ]

    matches = []
    for school in country_schools:
        if school["annual_tuition_eur"] > validated.max_annual_tuition_eur:
            continue
        if validated.curriculum != "any" and school["curriculum"] != validated.curriculum:
            continue
        if all(school["min_age"] <= age <= school["max_age"] for age in validated.child_ages):
            matches.append(SchoolListing.model_validate(school))

    if not matches:
        curricula = sorted({s["curriculum"] for s in country_schools})
        min_tuition = min(s["annual_tuition_eur"] for s in country_schools)
        return build_guided_error(
            error_code="NO_SCHOOL_MATCHES",
            message=(
                f"No single school in {validated.country.title()} matched ages "
                f"{validated.child_ages}, curriculum='{validated.curriculum}', "
                f"tuition <= €{validated.max_annual_tuition_eur}."
            ),
            recovery_instruction=(
                f"Available curricula in {validated.country.title()} are {curricula} "
                f"(starting at €{min_tuition}/year). Retry with curriculum='any', raise "
                "max_annual_tuition_eur, or query each child's age separately if siblings "
                "need different campuses."
            ),
            valid_options=curricula,
        )

    matches.sort(key=lambda item: item.annual_tuition_eur)
    output = SchoolSearchOutput(
        country=validated.country,
        total_matches=len(matches),
        schools=matches,
    )
    return output.model_dump(mode="json")


def match_housing_and_school_commute(
    country: str,
    max_monthly_rent_eur: int,
    min_bedrooms: int,
    child_ages: list[int],
    max_commute_minutes: int = 30,
    curriculum: str = "any",
    pets_required: bool = False,
) -> dict[str, Any]:
    """Pair family housing listings with compatible schools within a commute limit.

    Use this tool when synthesizing a relocation plan to recommend home-and-school
    combinations that minimize daily school-run commute time while honoring rent,
    bedroom, pet, and curriculum constraints.

    Args:
        country: Destination country ('portugal', 'netherlands', 'spain', 'japan').
        max_monthly_rent_eur: Maximum monthly rent in EUR.
        min_bedrooms: Minimum bedrooms required.
        child_ages: Ages of all school-age children (e.g., [7, 11]).
        max_commute_minutes: Maximum acceptable one-way commute in minutes (5-90, default 30).
        curriculum: Preferred school curriculum or 'any'.
        pets_required: Whether the home must allow pets (default False).

    Returns:
        A JSON-serializable dictionary matching CommuteMatchOutput sorted by shortest
        commute and lowest rent, or ToolErrorOutput with relaxation guidance.
    """
    normalized_country = country.strip().lower()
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
        validated = CommuteMatchInput.model_validate(
            {
                "country": normalized_country,
                "max_monthly_rent_eur": max_monthly_rent_eur,
                "min_bedrooms": min_bedrooms,
                "child_ages": child_ages,
                "max_commute_minutes": max_commute_minutes,
                "curriculum": _normalize_curriculum(curriculum),
                "pets_required": pets_required,
            }
        )
    except ValidationError as exc:
        return handle_validation_error(exc, "match_housing_and_school_commute")

    catalog = load_catalog()
    homes = [
        h
        for h in catalog["housing_listings"]
        if h["country"] == validated.country
        and h["monthly_rent_eur"] <= validated.max_monthly_rent_eur
        and h["bedrooms"] >= validated.min_bedrooms
        and (not validated.pets_required or h["pet_friendly"])
    ]
    schools = [
        s
        for s in catalog["schools"]
        if s["country"] == validated.country
        and (validated.curriculum == "any" or s["curriculum"] == validated.curriculum)
        and all(s["min_age"] <= age <= s["max_age"] for age in validated.child_ages)
    ]

    pairs: list[HousingSchoolMatch] = []
    for home in homes:
        for school in schools:
            commute = _estimate_commute_minutes(
                catalog, validated.country, home["neighborhood"], school["neighborhood"]
            )
            if commute <= validated.max_commute_minutes:
                pairs.append(
                    HousingSchoolMatch(
                        listing_id=home["listing_id"],
                        housing_title=home["title"],
                        housing_neighborhood=home["neighborhood"],
                        monthly_rent_eur=home["monthly_rent_eur"],
                        school_id=school["school_id"],
                        school_name=school["name"],
                        school_neighborhood=school["neighborhood"],
                        curriculum=school["curriculum"],
                        annual_tuition_eur=school["annual_tuition_eur"],
                        estimated_commute_minutes=commute,
                    )
                )

    if not pairs:
        return build_guided_error(
            error_code="NO_COMMUTE_MATCHES",
            message=(
                f"No home+school pair in {validated.country.title()} satisfied all filters "
                f"within {validated.max_commute_minutes} minutes commute."
            ),
            recovery_instruction=(
                "Retry with a larger max_commute_minutes (e.g., 40), set curriculum='any', "
                "or call search_family_housing_listings and search_international_and_local_schools "
                "independently to show trade-offs to the family."
            ),
        )

    pairs.sort(key=lambda item: (item.estimated_commute_minutes, item.monthly_rent_eur))
    output = CommuteMatchOutput(
        country=validated.country,
        total_pairs=len(pairs),
        recommended_pairs=pairs[:5],
    )
    return output.model_dump(mode="json")
