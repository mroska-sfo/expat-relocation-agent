"""Family housing search tool with strict schema validation and guided recovery."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from app.schemas import HousingListing, HousingSearchInput, HousingSearchOutput
from app.tools.error_helpers import (
    SUPPORTED_COUNTRIES,
    build_guided_error,
    handle_validation_error,
    load_catalog,
)


def search_family_housing_listings(
    country: str,
    max_monthly_rent_eur: int,
    min_bedrooms: int = 2,
    pets_required: bool = False,
    neighborhood: str = "any",
) -> dict[str, Any]:
    """Search synthetic family-friendly housing rentals in a destination country.

    Use this tool when an expat family wants housing recommendations filtered by monthly
    budget, minimum bedroom count, pet policy, or preferred neighborhood.

    Args:
        country: Destination country ('portugal', 'netherlands', 'spain', 'japan').
        max_monthly_rent_eur: Maximum monthly rent in EUR (500 to 50000).
        min_bedrooms: Minimum number of bedrooms needed (1 to 10, default 2).
        pets_required: Set True if the family is relocating with pets (default False).
        neighborhood: Specific neighborhood name or 'any' to search all neighborhoods.

    Returns:
        A JSON-serializable dictionary matching HousingSearchOutput when status == 'ok',
        or ToolErrorOutput with budget/filter adjustment suggestions when no homes match.
    """
    normalized_country = country.strip().lower()
    if normalized_country not in SUPPORTED_COUNTRIES:
        return build_guided_error(
            error_code="UNSUPPORTED_COUNTRY",
            message=f"Country '{country}' is not available in the synthetic housing catalog.",
            recovery_instruction=(
                "Ask the user to pick one of the supported countries in valid_options."
            ),
            valid_options=SUPPORTED_COUNTRIES,
        )

    try:
        validated = HousingSearchInput.model_validate(
            {
                "country": normalized_country,
                "max_monthly_rent_eur": max_monthly_rent_eur,
                "min_bedrooms": min_bedrooms,
                "pets_required": pets_required,
                "neighborhood": neighborhood.strip(),
            }
        )
    except ValidationError as exc:
        return handle_validation_error(exc, "search_family_housing_listings")

    catalog = load_catalog()
    country_homes = [
        h for h in catalog["housing_listings"] if h["country"] == validated.country
    ]

    matches = []
    for home in country_homes:
        if home["monthly_rent_eur"] > validated.max_monthly_rent_eur:
            continue
        if home["bedrooms"] < validated.min_bedrooms:
            continue
        if validated.pets_required and not home["pet_friendly"]:
            continue
        if (
            validated.neighborhood.lower() != "any"
            and home["neighborhood"].lower() != validated.neighborhood.lower()
        ):
            continue
        matches.append(HousingListing.model_validate(home))

    if not matches:
        cheapest = min(h["monthly_rent_eur"] for h in country_homes)
        neighborhoods = sorted({h["neighborhood"] for h in country_homes})
        return build_guided_error(
            error_code="NO_HOUSING_MATCHES",
            message=(
                f"No homes matched rent <= €{validated.max_monthly_rent_eur}, "
                f"bedrooms >= {validated.min_bedrooms}, pets_required={validated.pets_required}, "
                f"neighborhood='{validated.neighborhood}' in {validated.country.title()}."
            ),
            recovery_instruction=(
                f"Cheapest synthetic listing in {validated.country.title()} starts at "
                f"€{cheapest}/month. Suggest raising the rent budget, setting neighborhood='any', "
                "or adjusting bedroom/pet filters, then retry."
            ),
            valid_options=neighborhoods,
        )

    matches.sort(key=lambda item: item.monthly_rent_eur)
    output = HousingSearchOutput(
        country=validated.country,
        total_matches=len(matches),
        listings=matches,
    )
    return output.model_dump(mode="json")
