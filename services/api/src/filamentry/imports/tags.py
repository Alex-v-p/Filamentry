"""Tag suggestions from fixed rules, so the library gets them with AI off."""

from typing import Any
from uuid import UUID, uuid5

from sqlalchemy.orm import Session

from filamentry.core.text import visible_text
from filamentry.imports.models import Plate
from filamentry.imports.parsing.types import ParsedGeometry
from filamentry.imports.queries import load_requirements
from filamentry.library import service as library
from filamentry.library.contracts import SuggestionOrigin, TagSuggestion

# Fixed for good: the same model and tag must always give the same proposal.
PROPOSAL_NAMESPACE = UUID("8f0c5c1e-2d0b-4f57-9a57-1b7f4a0c9d11")

SMALL_UP_TO_MM = 50
LARGE_FROM_MM = 200


def suggest_tags(session: Session, model_id: UUID, geometry: ParsedGeometry | None) -> None:
    found: dict[str, dict[str, Any]] = {}

    # A size in unknown units says nothing.
    if geometry is not None and geometry.unit == "mm":
        longest = max(geometry.size_x, geometry.size_y, geometry.size_z)

        if longest <= SMALL_UP_TO_MM:
            found["small"] = {"longest_side_mm": str(longest)}
        elif longest >= LARGE_FROM_MM:
            found["large"] = {"longest_side_mm": str(longest)}

    plates = load_requirements(session, Plate.model_id == model_id)
    channels = [channel for plate in plates for channel in plate.channels]
    materials = sorted(
        {
            channel.material
            for channel in channels
            if channel.material and visible_text(channel.material)
        }
    )

    for material in materials:
        found[material.lower()] = {"material_in_plates": material}

    colours = sorted({channel.colour_hex.upper() for channel in channels if channel.colour_hex})

    if len(colours) > 1:
        found["multi-colour"] = {"colours": colours}

    if len(plates) > 1:
        found["multi-plate"] = {"plates": len(plates)}

    for tag, evidence in found.items():
        library.suggest_tag(
            session,
            TagSuggestion(
                origin=SuggestionOrigin.RULE,
                model_id=model_id,
                tag=tag,
                evidence={"rule": tag, **evidence},
                proposal_id=uuid5(PROPOSAL_NAMESPACE, f"{model_id}:{tag}"),
            ),
        )
