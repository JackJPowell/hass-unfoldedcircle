"""Firmware download and installation lifecycle coverage."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call, patch

import pytest
from unfurled.helpers.exceptions import HTTPError

from custom_components.unfoldedcircle.update import Update
from homeassistant.exceptions import HomeAssistantError


@pytest.fixture
def entity():
    coordinator = Mock()
    coordinator.api.system.update_info = SimpleNamespace(
        in_progress=False,
        download_percent=0,
        download_state=None,
        update_percent=0,
        latest_version="2",
        available=[{"id": "firmware-2", "version": "2"}],
        release_notes="",
    )
    coordinator.api.device.sw_version = "1"
    coordinator.api.system.update_firmware = AsyncMock(return_value="START")
    coordinator.api.system.get_update_status = AsyncMock()
    coordinator.api.system.force_update_check = AsyncMock(return_value={})
    entity = Update(coordinator)
    entity.async_write_ha_state = Mock()
    return entity


@pytest.mark.asyncio
async def test_already_downloaded(entity):
    await entity.async_install(None, False)
    entity.coordinator.api.system.force_update_check.assert_awaited_once()
    entity.coordinator.api.system.update_firmware.assert_awaited_once_with(
        update_id="firmware-2"
    )
    entity.coordinator.api.system.get_update_status.assert_not_awaited()
    assert entity._attr_in_progress is True


@pytest.mark.asyncio
async def test_download_then_retry_install(entity):
    system = entity.coordinator.api.system
    system.update_firmware.side_effect = [
        "DOWNLOAD",
        HTTPError(409, "Busy"),
        "DOWNLOAD",
        "START",
    ]
    system.get_update_status.side_effect = [
        {"state": "DOWNLOAD", "download_percent": percentage}
        for percentage in [10, 50, 99, 100, 100, 100]
    ]
    progress = []
    entity.async_write_ha_state.side_effect = lambda: progress.append(
        entity.update_percentage
    )
    with patch(
        "custom_components.unfoldedcircle.update.Update._async_wait_for_download_poll",
        new_callable=AsyncMock,
    ):
        await entity.async_install(None, False)
    assert system.update_firmware.await_args_list == [call(update_id="firmware-2")] * 4
    assert (
        system.get_update_status.await_args_list == [call(update_id="firmware-2")] * 6
    )
    assert progress == [0, 1, 5, 9, 10, 10, 10, 10]
    assert entity._attr_in_progress is True


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["retries", "stall", "failure", "http", "timeout"])
async def test_failure_clears_progress(entity, failure):
    system = entity.coordinator.api.system
    system.update_firmware.return_value = "DOWNLOAD"
    system.get_update_status.return_value = {
        "state": "DOWNLOAD",
        "download_percent": 100,
    }
    if failure == "stall":
        system.get_update_status.return_value["download_percent"] = 30
    elif failure == "failure":
        system.get_update_status.return_value = {"state": "FAILURE"}
    elif failure == "http":
        system.get_update_status.side_effect = HTTPError(500, "Server error")
    elif failure == "timeout":
        system.get_update_status.side_effect = TimeoutError
    with (
        patch(
            "custom_components.unfoldedcircle.update.Update._async_wait_for_download_poll",
            new_callable=AsyncMock,
        ),
        pytest.raises(HomeAssistantError),
    ):
        await entity.async_install(None, False)
    assert entity._attr_in_progress is False
    assert entity._updated_requested is False
    assert entity._is_downloading is False
    # Late WebSocket progress cannot revive a cancelled HA attempt.
    system.update_info.download_percent = 100
    entity._handle_coordinator_update()
    assert entity._attr_in_progress is False
    assert entity.update_percentage is None


@pytest.mark.asyncio
async def test_existing_install_is_monitored_without_reposting(entity):
    system = entity.coordinator.api.system
    system.update_firmware.side_effect = HTTPError(409, "Busy")
    system.get_update_status.return_value = {"state": "RUN"}
    with patch(
        "custom_components.unfoldedcircle.update.Update._async_wait_for_download_poll",
        new_callable=AsyncMock,
    ):
        await entity.async_install(None, False)
    system.update_firmware.assert_awaited_once()


@pytest.mark.asyncio
async def test_websocket_completion_survives_stale_poll(entity):
    system = entity.coordinator.api.system
    system.update_firmware.side_effect = ["DOWNLOAD", "START"]
    system.update_info.download_percent = 100
    system.get_update_status.return_value = {
        "state": "DOWNLOAD",
        "download_percent": 99,
    }
    with patch(
        "custom_components.unfoldedcircle.update.Update._async_wait_for_download_poll",
        new_callable=AsyncMock,
    ):
        await entity.async_install(None, False)
    assert system.update_firmware.await_count == 2


@pytest.mark.asyncio
async def test_progress_resets_stall_budget(entity):
    system = entity.coordinator.api.system
    system.update_firmware.side_effect = ["DOWNLOAD", "START"]
    system.get_update_status.side_effect = [
        {"state": "DOWNLOAD", "download_percent": value}
        for value in [10, 10, 20, 20, 100]
    ]
    with (
        patch(
            "custom_components.unfoldedcircle.update.Update._async_wait_for_download_poll",
            new_callable=AsyncMock,
        ),
        patch("custom_components.unfoldedcircle.update._DOWNLOAD_STALL_TIMEOUT", 12),
    ):
        await entity.async_install(None, False)
    assert entity._attr_in_progress is True


@pytest.mark.asyncio
async def test_cancelled_attempt_clears_progress(entity):
    import asyncio

    entity.coordinator.api.system.update_firmware.side_effect = asyncio.CancelledError
    with pytest.raises(asyncio.CancelledError):
        await entity.async_install(None, False)
    assert entity._attr_in_progress is False
    assert entity._updated_requested is False


def test_completed_install_clears_progress(entity):
    entity._updated_requested = True
    entity.coordinator.api.device.sw_version = "2"
    entity._handle_coordinator_update()
    assert entity._attr_in_progress is False
    assert entity._updated_requested is False


@pytest.mark.asyncio
async def test_websocket_failure_wakes_wait_and_clears_spinner(entity):
    import asyncio

    system = entity.coordinator.api.system
    system.update_firmware.return_value = "DOWNLOAD"
    task = asyncio.create_task(entity.async_install(None, False))
    await asyncio.sleep(0)
    system.update_info.download_state = "FAILURE"
    entity._handle_coordinator_update()
    assert entity._attr_in_progress is False
    # A stale poll/event must not erase the latched failure.
    system.update_info.download_state = "DOWNLOAD"
    entity._handle_coordinator_update()
    assert entity._attr_in_progress is False
    with pytest.raises(HomeAssistantError, match="download failure"):
        await asyncio.wait_for(task, timeout=1)
    system.get_update_status.assert_not_awaited()
    assert entity._is_downloading is False
    # A fresh attempt must clear the failure latch.
    system.update_info.download_state = None
    system.update_firmware.return_value = "START"
    await entity.async_install(None, False)
    assert entity._attr_in_progress is True


@pytest.mark.asyncio
async def test_poll_observes_dependency_download_failure(entity):
    system = entity.coordinator.api.system
    system.update_firmware.return_value = "DOWNLOAD"

    async def poll(*, update_id):
        assert update_id == "firmware-2"
        system.update_info.download_state = "FAILURE"
        return {"state": "DOWNLOAD", "download_percent": 99}

    system.get_update_status.side_effect = poll
    with (
        patch.object(entity, "_async_wait_for_download_poll", new_callable=AsyncMock),
        pytest.raises(HomeAssistantError, match="download failure"),
    ):
        await entity.async_install(None, False)
    assert entity._attr_in_progress is False
    system.update_firmware.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["initial", "poll", "retry"])
async def test_http_error_identifies_request(entity, phase):
    system = entity.coordinator.api.system
    code = 500 if phase == "poll" else 404
    error = HTTPError(code, "Request failed")
    system.update_firmware.side_effect = (
        error if phase == "initial" else ["DOWNLOAD", error]
    )
    system.get_update_status.return_value = {
        "state": "DOWNLOAD",
        "download_percent": 100,
    }
    if phase == "poll":
        system.get_update_status.side_effect = error
    operation = "GET" if phase == "poll" else "POST"
    suffix = r" \(install retry\)" if phase == "retry" else ""
    with (
        patch.object(entity, "_async_wait_for_download_poll", new_callable=AsyncMock),
        pytest.raises(
            HomeAssistantError,
            match=rf"{code} during {operation} /api/system/update/firmware-2{suffix}\.",
        ),
    ):
        await entity.async_install(None, False)
    assert entity._attr_in_progress is False


@pytest.mark.asyncio
async def test_get_404_falls_back_to_websocket(entity, caplog):
    system = entity.coordinator.api.system
    system.update_firmware.side_effect = ["DOWNLOAD", "START"]
    system.get_update_status.side_effect = HTTPError(404, "Not found")
    percentages = iter([10, 50, 100])

    async def receive_progress():
        system.update_info.download_percent = next(percentages)
        entity._handle_coordinator_update()
        # A subsequent refresh must not erase observed download completion.
        system.update_info.download_percent = 0
        system.update_info.in_progress = False

    with patch.object(entity, "_async_wait_for_download_poll", receive_progress):
        await entity.async_install(None, False)
    system.get_update_status.assert_awaited_once()
    assert system.update_firmware.await_count == 2
    assert entity.update_percentage == 10
    assert entity._attr_in_progress is True
    assert "using WebSocket firmware progress" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["stall", "failure", "retries"])
async def test_get_404_fallback_remains_bounded(entity, failure):
    system = entity.coordinator.api.system
    system.update_firmware.return_value = "DOWNLOAD"
    system.get_update_status.side_effect = HTTPError(404, "Not found")
    polls = 0

    async def receive_progress():
        nonlocal polls
        polls += 1
        if failure == "failure" and polls == 2:
            system.update_info.download_state = "FAILURE"
            entity._handle_coordinator_update()
        elif failure == "retries":
            system.update_info.download_percent = 100
            entity._handle_coordinator_update()

    message = {
        "stall": "stopped making progress",
        "failure": "download failure",
        "retries": "installation did not start",
    }[failure]
    with (
        patch.object(entity, "_async_wait_for_download_poll", receive_progress),
        patch(
            "custom_components.unfoldedcircle.update._DOWNLOAD_STALL_TIMEOUT",
            12 if failure == "stall" else 300,
        ),
        pytest.raises(HomeAssistantError, match=message),
    ):
        await entity.async_install(None, False)
    system.get_update_status.assert_awaited_once()
    assert entity._attr_in_progress is False
    assert entity._updated_requested is False
    assert system.update_firmware.await_count == (6 if failure == "retries" else 1)


@pytest.mark.asyncio
async def test_websocket_install_start_survives_cache_refresh(entity):
    system = entity.coordinator.api.system
    system.update_firmware.return_value = "DOWNLOAD"
    system.get_update_status.side_effect = HTTPError(404, "Not found")
    polls = 0

    async def receive_progress():
        nonlocal polls
        polls += 1
        if polls == 2:
            system.update_info.in_progress = True
            entity._handle_coordinator_update()
            system.update_info.in_progress = False
            entity._handle_coordinator_update()

    with patch.object(entity, "_async_wait_for_download_poll", receive_progress):
        await entity.async_install(None, False)
    system.get_update_status.assert_awaited_once()
    system.update_firmware.assert_awaited_once()
    assert entity._attr_in_progress is True


def test_metadata_refresh_cannot_fake_install_completion(entity):
    entity._updated_requested = True
    entity.coordinator.api.system.update_info.latest_version = "1"
    entity._handle_coordinator_update()
    assert entity._attr_in_progress is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "available",
    [
        [],
        [{"version": "2"}],
        [{"id": "latest", "version": "2"}],
        [{"id": "other", "version": "3"}],
    ],
)
async def test_missing_concrete_id_never_posts(entity, available):
    system = entity.coordinator.api.system
    system.update_info.available = available
    with pytest.raises(HomeAssistantError, match="No concrete firmware update ID"):
        await entity.async_install(None, False)
    system.update_firmware.assert_not_awaited()
    system.get_update_status.assert_not_awaited()
    assert entity._attr_in_progress is False
    assert entity._updated_requested is False


@pytest.mark.asyncio
async def test_update_check_failure_identifies_request(entity):
    system = entity.coordinator.api.system
    system.force_update_check.side_effect = HTTPError(500, "Failed")
    with pytest.raises(HomeAssistantError, match="500 during PUT /api/system/update"):
        await entity.async_install(None, False)
    system.update_firmware.assert_not_awaited()
    assert entity._attr_in_progress is False


@pytest.mark.asyncio
async def test_concrete_id_with_real_client(entity):
    from unfurled.api import CoreAPI
    from unfurled.submodules.systems import System

    remote = entity.coordinator.api
    remote.settings.get_text_for_locale = lambda text, **kwargs: text
    remote.api = CoreAPI("http://remote/api/")
    remote.system = System(remote)
    requests = [
        (
            "PUT",
            "system/update",
            {
                "available": [
                    {"id": "older", "version": "2"},
                    {"id": "firmware-3", "version": "3"},
                ]
            },
        ),
        ("POST", "system/update/firmware-3", {"state": "DOWNLOAD"}),
        (
            "GET",
            "system/update/firmware-3",
            {"state": "DOWNLOAD", "download_percent": 50},
        ),
        ("GET", "system/update/firmware-3", {"state": "DOWNLOADED"}),
        ("POST", "system/update/firmware-3", {"state": "START"}),
    ]

    async def request(method, path, **kwargs):
        expected_method, expected_path, response = requests.pop(0)
        assert (method, path) == (expected_method, expected_path)
        return response

    async def receive_progress():
        # Subsequent metadata changes must not change the selected ID.
        remote.system.update_info.available = [{"id": "firmware-4", "version": "4"}]
        remote.system.update_info.latest_version = "4"

    # Exercise the real System and CoreAPI endpoint methods, replacing only
    # their HTTP transport. The initial firmware has not been downloaded.
    with (
        patch.object(remote.api, "_request", side_effect=request),
        patch.object(entity, "_async_wait_for_download_poll", receive_progress),
    ):
        await entity.async_install(None, False)
    assert requests == []
    assert entity._target_version == "3"
    assert entity._attr_in_progress is True


@pytest.mark.parametrize(
    (
        "download_percent",
        "in_progress",
        "update_percent",
        "downloaded_record",
        "expected",
    ),
    [
        (0, False, 0, False, True),
        (50, False, 0, False, True),
        (100, False, 0, False, False),
        (0, True, 0, False, False),
        (0, False, 20, False, False),
        (0, False, 0, True, False),
    ],
)
def test_download_progress_message_visibility(
    entity, download_percent, in_progress, update_percent, downloaded_record, expected
):
    info = entity.coordinator.api.system.update_info
    info.download_percent = download_percent
    info.in_progress = in_progress
    info.update_percent = update_percent
    if downloaded_record:
        info.available[0]["state"] = "DOWNLOADED"
    # Exercise visibility on HA versions that predate the message API too.
    messages = (SimpleNamespace(translation_key="download_progress"),)
    with patch(
        "custom_components.unfoldedcircle.update._DOWNLOAD_PROGRESS_MESSAGES", messages
    ):
        assert entity.release_notes_messages == (messages if expected else ())


@pytest.mark.parametrize("phase", ["downloaded", "installing"])
def test_download_message_stays_hidden_after_cache_refresh(entity, phase):
    entity._updated_requested = True
    if phase == "downloaded":
        entity.update_download_status({"state": "DOWNLOADED"})
    else:
        entity.coordinator.api.system.update_info.in_progress = True
        entity._handle_coordinator_update()
        entity.coordinator.api.system.update_info.in_progress = False
    with patch(
        "custom_components.unfoldedcircle.update._DOWNLOAD_PROGRESS_MESSAGES",
        (object(),),
    ):
        assert entity.release_notes_messages == ()


def test_downloaded_older_version_does_not_hide_message(entity):
    entity.coordinator.api.system.update_info.available = [
        {"version": "1", "state": "DOWNLOADED"},
        {"version": "2", "state": "DOWNLOAD"},
    ]
    messages = (object(),)
    with patch(
        "custom_components.unfoldedcircle.update._DOWNLOAD_PROGRESS_MESSAGES", messages
    ):
        assert entity.release_notes_messages == messages


@pytest.mark.asyncio
async def test_release_notes_are_returned_unchanged(entity):
    notes = "## Firmware 2\n\nDevice release notes."
    entity.coordinator.api.system.update_info.release_notes = notes
    assert await entity.async_release_notes() == notes
