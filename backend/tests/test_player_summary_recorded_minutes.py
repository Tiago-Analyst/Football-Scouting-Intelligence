"""`recorded_minutes` on the player summary is additive.

A response built before the field existed, and a client written before it
existed, must both keep working: the field is optional on the way in, absent
from the schema's required list, and null when nobody supplied it.
"""

from app.schemas.api import PlayerSummary


def test_field_is_optional_with_a_null_default() -> None:
    field = PlayerSummary.model_fields["recorded_minutes"]
    assert not field.is_required()
    assert field.default is None


def test_not_in_the_required_list_of_the_published_schema() -> None:
    assert "recorded_minutes" not in PlayerSummary.model_json_schema()["required"]


def test_an_old_payload_without_it_still_validates_and_serialises_null() -> None:
    required = PlayerSummary.model_json_schema()["required"]
    old = {name: _example(name) for name in required}
    summary = PlayerSummary.model_validate(old)
    assert summary.recorded_minutes is None
    assert summary.model_dump(mode="json")["recorded_minutes"] is None


def _example(name: str):
    annotation = str(PlayerSummary.model_fields[name].annotation)
    if "bool" in annotation:
        return False
    if "None" in annotation:
        return None
    if "int" in annotation or "float" in annotation:
        return 0
    return "x"
