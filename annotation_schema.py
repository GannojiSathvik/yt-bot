"""Evidence-first annotation contract shared by validation and Claude requests."""

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict


class Feature(str, Enum):
    lexical_choice = "lexical_choice"
    register_mixing = "register_mixing"
    repetition = "repetition"
    direct_address = "direct_address"
    rhetorical_question = "rhetorical_question"
    audience_objection = "audience_objection"
    personal_disclosure = "personal_disclosure"
    opening = "opening"
    transition = "transition"
    closing = "closing"
    callback = "callback"
    analogy = "analogy"
    example_first = "example_first"
    principle_first = "principle_first"
    counterargument = "counterargument"
    uncertainty = "uncertainty"
    hyperbole = "hyperbole"
    irony = "irony"
    self_deprecation = "self_deprecation"
    other_humor = "other_humor"
    expressed_opinion = "expressed_opinion"


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    feature: Feature
    description: str
    quote: str
    speaker: Literal["creator", "guest", "quoted_speaker", "unknown"]
    context: Literal[
        "explaining", "reacting", "joking", "audience_interaction", "sponsor", "other", "unclear"
    ]
    confidence: Literal["high", "medium", "low"]
    uncertainty_reason: str | None
    topic: str | None
    expressed_position: str | None


class Annotation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observations: list[Observation]
    limitations: list[str]


SCHEMA_VERSION = "1.0"


def validate_evidence(raw: dict, passage: str, passage_start: int = 0) -> dict:
    """Require exact, unambiguous quotes; compute offsets ourselves, never via LLM."""
    annotation = Annotation.model_validate(raw)
    if len(annotation.observations) > 8:
        raise ValueError("At most eight observations per passage")
    verified = []
    seen = set()
    for item in annotation.observations:
        if not item.description.strip() or not item.quote.strip():
            raise ValueError("Description and quote must be nonempty")
        offset = passage.find(item.quote)
        if offset < 0 or offset != passage.rfind(item.quote):
            raise ValueError("Quote must occur exactly once in the target passage")
        if item.confidence != "high" and not (item.uncertainty_reason or "").strip():
            raise ValueError("Medium/low confidence requires an uncertainty reason")
        if item.feature == Feature.expressed_opinion:
            if not (item.topic or "").strip() or not (item.expressed_position or "").strip():
                raise ValueError("An opinion requires a topic and an explicitly expressed position")
        elif item.topic is not None or item.expressed_position is not None:
            raise ValueError("Opinion fields must be null for non-opinion features")
        start = passage_start + offset
        identity = (item.feature, start, item.quote)
        if identity in seen:
            continue
        seen.add(identity)
        verified.append(
            {
                **item.model_dump(mode="json"),
                "start_char": start,
                "end_char": start + len(item.quote),
                "start_seconds": None,
                "end_seconds": None,
                "review_status": "unreviewed",
            }
        )
    return {"observations": verified, "limitations": annotation.limitations}
