"""Check the actions Home Assistant exposes and the commands sent to Lavva."""

from dataclasses import replace
from unittest.mock import call, patch

import pytest
from homeassistant.components.cover import CoverEntityFeature
from homeassistant.const import ATTR_SUPPORTED_FEATURES

from custom_components.wisniowski_connected.const import DATA_COORDINATOR, DOMAIN
from custom_components.wisniowski_connected.cover import WisniowskiGateCover


@pytest.fixture
async def controls(hass, entry, cloud):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id][DATA_COORDINATOR]
    with (
        patch.object(coordinator.client, "_async_rest_post") as post,
        patch.object(coordinator, "async_schedule_update_ha_state_soon"),
    ):
        yield coordinator, post


@pytest.mark.parametrize(
    ("gate_capabilities", "expected"),
    [
        ({"supportedGateFeatures": ["STEP_BY_STEP"], "gateMode": "ROLL_UP"}, 0),
        ({"gateMode": "STEP_BY_STEP"}, 0),
        ({"supportedGateFeatures": ["STEP_BY_STEP", "SET_POS"]}, CoverEntityFeature.SET_POSITION),
    ],
    ids=["explicit-step", "legacy-step", "step-with-position"],
)
async def test_only_the_step_button_can_toggle_a_gate_without_direction_control(
    hass, controls, expected
):
    coordinator, post = controls
    (gate,) = coordinator.data.values()
    (cover_id,) = hass.states.async_entity_ids("cover")
    (button_id,) = hass.states.async_entity_ids("button")
    cover = WisniowskiGateCover(coordinator, gate.channel_id)

    await hass.services.async_call("cover", "stop_cover", {"entity_id": "all"}, blocking=True)
    post.assert_not_awaited()

    # Even direct calls that bypass Home Assistant's feature check must be safe.
    states = (("CLOSED", 100), ("OPEN", 0), ("CLOSING", 50), ("OPENING", 50), (None, None))
    for direction, position in states:
        coordinator.async_set_updated_data(
            {gate.channel_id: replace(gate, direction=direction, position=position)}
        )
        await cover.async_stop_cover()
        await cover.async_open_cover()
        await cover.async_close_cover()
        post.assert_not_awaited()
        assert hass.states.get(cover_id).attributes[ATTR_SUPPORTED_FEATURES] == expected

    await hass.services.async_call("button", "press", {"entity_id": button_id}, blocking=True)
    post.assert_awaited_once_with(
        "/gate/stepByStep", {"deviceId": gate.device_id, "channelId": gate.channel_id}
    )


@pytest.mark.parametrize(
    "gate_capabilities",
    [{"supportedGateFeatures": ["SET_DIR", "SET_POS", "STEP_BY_STEP"]}, {"gateMode": "ROLL_UP"}],
    ids=["direct-and-step", "legacy-roll-up"],
)
async def test_direct_controls_keep_their_direction_and_position_commands(hass, controls):
    coordinator, post = controls
    (gate,) = coordinator.data.values()
    (cover_id,) = hass.states.async_entity_ids("cover")
    target = {"entity_id": cover_id}
    for service in ("open_cover", "close_cover", "stop_cover"):
        await hass.services.async_call("cover", service, target, blocking=True)
    await hass.services.async_call(
        "cover", "set_cover_position", {**target, "position": 35}, blocking=True
    )

    ids = {"deviceId": gate.device_id, "channelId": gate.channel_id}
    assert post.await_args_list == [
        call("/gate/setDirection", {**ids, "direction": 2}),
        call("/gate/setDirection", {**ids, "direction": 3}),
        call("/gate/setDirection", {**ids, "direction": 1}),
        call("/gate/setPosition", {**ids, "position": 65}),
    ]
