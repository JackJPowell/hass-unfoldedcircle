"""Validate IR action field combinations."""

import probatio as vol
import pytest

from custom_components.unfoldedcircle.services import SEND_CODESET_SCHEMA


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"device": "Living Room TV"},
        {"device": "Samsung", "codeset": "Generic TV 1"},
        {"codeset": ""},
    ],
)
def test_ir_action_accepts_raw_learned_and_manufacturer_commands(fields):
    data = {"entity_id": "remote.living_room", "command": "POWER", **fields}
    result = SEND_CODESET_SCHEMA(data)
    assert result["command"] == "POWER"
    assert result["num_repeats"] == 0
    for key, value in fields.items():
        assert result[key] == value


@pytest.mark.parametrize("device", [None, "", "   "])
def test_ir_action_rejects_codeset_without_manufacturer(device):
    data = {
        "entity_id": "remote.living_room",
        "command": "POWER",
        "codeset": "Generic TV 1",
    }
    if device is not None:
        data["device"] = device
    with pytest.raises(vol.Invalid, match="device/manufacturer is required"):
        SEND_CODESET_SCHEMA(data)
