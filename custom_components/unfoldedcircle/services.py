"""Unfolded Circle services."""

import asyncio
from datetime import timedelta
import logging
from typing import Any

from unfurled.helpers.exceptions import AuthenticationError
import voluptuous as vol
from voluptuous import Any as VolAny

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import (
    UnfoldedCircleConfigEntry,
    UnfoldedCircleCoordinator,
    UnfoldedCircleDockCoordinator,
)
from .helpers import Command

_LOGGER: logging.Logger = logging.getLogger(__package__)

LEARNING_TIMEOUT = timedelta(seconds=30)
UPDATE_ACTIVITY_SERVICE = "update_activity"
LEARN_IR_COMMAND_SERVICE = "learn_ir_command"
SEND_IR_COMMAND_SERVICE = "send_ir_command"
SEND_BUTTON_COMMAND_SERVICE = "send_button_command"
INHIBIT_STANDBY_SERVICE = "inhibit_standby"

INHIBIT_STANDBY_SERVICE_SCHEMA = cv.make_entity_service_schema(
    {
        vol.Required("duration"): int,
        vol.Optional("reason", default="User Action"): str,
    }
)

PREVENT_SLEEP_SCHEMA = cv.make_entity_service_schema(
    {
        vol.Optional("prevent_sleep"): cv.boolean,
        vol.Optional("state"): vol.In(("ON", "OFF")),
    }
)

SEND_BUTTON_SCHEMA = cv.make_entity_service_schema(
    {
        vol.Required("command"): VolAny(str, list[str]),
        vol.Optional("num_repeats"): str,
        vol.Optional("activity"): str,
        vol.Optional("delay_secs"): str,
        vol.Optional("hold"): bool,
    },
    extra=vol.ALLOW_EXTRA,
)

CREATE_CODESET_SCHEMA = cv.make_entity_service_schema(
    {
        vol.Required("remote"): dict,
        vol.Required("ir_dataset"): dict,
        vol.Optional("dock"): str,
    },
    extra=vol.ALLOW_EXTRA,
)


def _validate_ir_codeset(data: dict[str, Any]) -> dict[str, Any]:
    """A manufacturer codeset needs a manufacturer, including in YAML calls."""
    if (data.get("codeset") or "").strip() and not (data.get("device") or "").strip():
        raise vol.Invalid("A device/manufacturer is required when specifying a codeset")
    return data


SEND_CODESET_SCHEMA = vol.All(
    cv.make_entity_service_schema(
        {
            vol.Required("command"): VolAny(str, list[str]),
            vol.Optional("device"): str,
            vol.Optional("codeset"): str,
            vol.Optional("num_repeats", default=0): vol.All(
                vol.Coerce(int), vol.Range(min=0, max=20)
            ),
            vol.Optional("dock"): str,
            vol.Optional("port"): str,
        },
        extra=vol.ALLOW_EXTRA,
    ),
    _validate_ir_codeset,
)


SUPPORTED_SERVICES = (
    INHIBIT_STANDBY_SERVICE,
    UPDATE_ACTIVITY_SERVICE,
    SEND_BUTTON_COMMAND_SERVICE,
    LEARN_IR_COMMAND_SERVICE,
    SEND_IR_COMMAND_SERVICE,
)
SERVICE_TO_SCHEMA = {
    INHIBIT_STANDBY_SERVICE: INHIBIT_STANDBY_SERVICE_SCHEMA,
    UPDATE_ACTIVITY_SERVICE: PREVENT_SLEEP_SCHEMA,
    SEND_BUTTON_COMMAND_SERVICE: SEND_BUTTON_SCHEMA,
    LEARN_IR_COMMAND_SERVICE: CREATE_CODESET_SCHEMA,
    SEND_IR_COMMAND_SERVICE: SEND_CODESET_SCHEMA,
}


@callback
def async_setup_services(
    hass: HomeAssistant, _config_entry: UnfoldedCircleConfigEntry
) -> None:
    """Set up services for Unfolded Circle integration."""

    services = {
        INHIBIT_STANDBY_SERVICE: async_inhibit_standby,
        UPDATE_ACTIVITY_SERVICE: async_prevent_sleep,
        SEND_BUTTON_COMMAND_SERVICE: async_service_handle,
        LEARN_IR_COMMAND_SERVICE: async_service_handle,
        SEND_IR_COMMAND_SERVICE: async_service_handle,
    }

    async def async_call_unfolded_circle_service(service_call: ServiceCall) -> None:
        """Call correct Unfolded Circle service."""
        await services[service_call.service](hass, service_call)

    for service in SUPPORTED_SERVICES:
        hass.services.async_register(
            DOMAIN,
            service,
            async_call_unfolded_circle_service,
            schema=SERVICE_TO_SCHEMA.get(service),
        )


async def async_inhibit_standby(
    hass: HomeAssistant,
    service_call: ServiceCall,
) -> None:
    """Inhibit standby on the Unfolded Circle Remote."""

    config_entry = get_config_entry_by_remote_target(hass, service_call)
    duration = service_call.data["duration"]
    if duration is None:
        return

    reason = service_call.data["reason"]
    if reason is None:
        reason = "User Requested"

    inhibitors = await config_entry.runtime_data.coordinator.api.system.refresh_standby_inhibitors()
    length = len(inhibitors)
    inhibitor_id = f"HA{length}"

    await config_entry.runtime_data.coordinator.api.system.set_standby_inhibitor(
        inhibitor_id, "Home Assistant", why=reason, delay=duration
    )


async def async_prevent_sleep(
    hass: HomeAssistant,
    service_call: ServiceCall,
) -> None:
    """Handle dispatched services."""

    config_entry = get_config_entry_by_entity_id(hass, service_call)
    entity_registry = er.async_get(hass)
    for selected_entity in service_call.data.get("entity_id", []):
        entities = [
            entity
            for entity in er.async_entries_for_config_entry(
                entity_registry, config_entry.entry_id
            )
            if entity.entity_id == selected_entity
        ]
        if not entities:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="activity_not_found",
            )

        for entity in entities:
            if service_call.service == UPDATE_ACTIVITY_SERVICE:
                coordinator = config_entry.runtime_data.coordinator
                # unique_id format is "{model}_{serial}_{activity_id}"; strip the prefix
                prefix = f"{coordinator.api.device.model_number}_{coordinator.api.device.serial_number}_"
                activity_id = entity.unique_id.removeprefix(prefix)
                activity = coordinator.api.find_activity(activity_id)
                if activity is None:
                    raise HomeAssistantError(
                        translation_domain=DOMAIN,
                        translation_key="activity_not_found",
                    )
                if "prevent_sleep" in service_call.data:
                    await activity.edit(
                        prevent_sleep=service_call.data["prevent_sleep"]
                    )
                if "state" in service_call.data:
                    if not coordinator.api.system.flags.entity_state_update_available:
                        raise HomeAssistantError(
                            "This remote firmware does not support activity state updates"
                        )
                    await activity.set_state(service_call.data["state"])
                coordinator.async_set_updated_data({"updated": True})


async def async_service_handle(
    hass: HomeAssistant,
    service_call: ServiceCall,
) -> None:
    """Handle dispatched services."""
    dock_coordinator = None
    dock_name = None
    config_entry = get_config_entry_by_entity_id(hass, service_call)

    # If a dock name is explicitly specified in the service call, use that one
    if "dock" in service_call.data:
        dock_name = service_call.data.get("dock")
    else:
        # For IR services, try to resolve the dock from the target (entity_id or device_id)
        if service_call.service in (
            SEND_IR_COMMAND_SERVICE,
            LEARN_IR_COMMAND_SERVICE,
        ):
            entity_registry = er.async_get(hass)
            device_registry = dr.async_get(hass)

            # Try resolving from device_id target first
            for selected_device_id in service_call.data.get("device_id", []):
                ha_device = device_registry.async_get(selected_device_id)
                if ha_device:
                    for coor in config_entry.runtime_data.docks.values():
                        dock_identifiers = {
                            (
                                DOMAIN,
                                coor.subentry.unique_id,
                                coor.api.device.model_number,
                                coor.api.device.serial_number,
                            )
                        }
                        if dock_identifiers & ha_device.identifiers:
                            dock_name = coor.api.device.name
                            break

            # Fall back to resolving from entity_id target
            if dock_name is None:
                for selected_entity_id in service_call.data.get("entity_id", []):
                    entity = entity_registry.async_get(selected_entity_id)
                    if entity and entity.device_id:
                        ha_device = device_registry.async_get(entity.device_id)
                        if ha_device:
                            for coor in config_entry.runtime_data.docks.values():
                                dock_identifiers = {
                                    (
                                        DOMAIN,
                                        coor.subentry.unique_id,
                                        coor.api.device.model_number,
                                        coor.api.device.serial_number,
                                    )
                                }
                                if dock_identifiers & ha_device.identifiers:
                                    dock_name = coor.api.device.name
                                    break

        # A coordinator is kept for unreachable docks too, so only consider
        # docks currently able to answer when auto-selecting one.
        if dock_name is None:
            reachable_docks = [
                coor
                for coor in config_entry.runtime_data.docks.values()
                if coor.last_update_success
            ]
            if len(reachable_docks) == 1:
                dock_name = reachable_docks[0].api.device.name
            elif service_call.service in (
                LEARN_IR_COMMAND_SERVICE,
                SEND_IR_COMMAND_SERVICE,
            ):
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="unknown_dock",
                )

    for coor in config_entry.runtime_data.docks.values():
        if coor.api.device.name == dock_name:
            dock_coordinator = coor
            break

    if service_call.service == LEARN_IR_COMMAND_SERVICE:
        if dock_coordinator is None:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="unknown_dock",
            )
        ir = IR(None, dock_coordinator, hass, data=service_call.data)
        await ir.async_learn_command()

    if service_call.service == SEND_IR_COMMAND_SERVICE:
        coordinator = config_entry.runtime_data.coordinator

        ir = IR(
            coordinator,
            dock_coordinator,
            hass,
            data=service_call.data,
            dock_name=dock_name,
        )
        await ir.async_send_command()

    if service_call.service == SEND_BUTTON_COMMAND_SERVICE:
        coordinator = config_entry.runtime_data.coordinator

        command = Command(coordinator, hass, data=service_call.data)
        await command.async_send()


class IR:
    """Class representing reusable IR related actions"""

    def __init__(
        self,
        coordinator: UnfoldedCircleCoordinator | None,
        dock_coordinator: UnfoldedCircleDockCoordinator | None,
        hass,
        data,
        dock_name: str | None = None,
    ):
        self.coordinator = coordinator
        self.dock_coordinator = dock_coordinator
        self.hass = hass
        self.data = data
        self.dock_name = dock_name

    async def async_learn_command(self, **kwargs: Any) -> None:
        """Learn a list of commands from a remote."""

        name = self.data.get("remote").get("name")
        description = self.data.get("remote").get("description")
        icon = self.data.get("remote").get("icon")
        subdevice = self.data.get("ir_dataset").get("name")
        try:
            for command in self.data.get("ir_dataset").get("command"):
                try:
                    await self._async_learn_ir_command(
                        command, subdevice, name, description, icon
                    )
                except (AuthenticationError, OSError) as err:
                    _LOGGER.error("Failed to learn '%s': %s", command, err)
                    break
                except Exception as err:
                    _LOGGER.error("Failed to learn '%s': %s", command, err)
                    continue
        finally:
            await self.dock_coordinator.api.stop_ir_learning()

    async def _async_learn_ir_command(self, command, device, name, description, icon):
        """Learn an infrared command."""

        try:
            await self.dock_coordinator.api.start_ir_learning()

        except (Exception, OSError) as err:
            _LOGGER.debug("Failed to enter learning mode: %s", err)
            raise

        persistent_notification.async_create(
            self.hass,
            f"Press the '{command}' button.",
            title=f"Learn command for {device}",
            notification_id="learn_command",
        )

        is_existing_list = False
        remote_entity_id = ""
        await self.dock_coordinator.api.get_remotes_complete()
        for remote in self.dock_coordinator.api.remotes_complete:
            if not isinstance(remote, dict):
                continue
            options = remote.get("options") or {}
            ir_options = options.get("ir") or {}
            codeset = ir_options.get("codeset") or {}
            if codeset.get("name") == device:
                remote_entity_id = remote.get("entity_id")
                is_existing_list = True

        if not is_existing_list:
            # First check the codeset isn't already created
            await self.dock_coordinator.api.get_custom_codesets()
            for codeset in self.dock_coordinator.api.codesets:
                if codeset.get("device") == device:
                    # delete the codeset, if it exists but isn't assigned to a remote
                    await self.dock_coordinator.api.delete_custom_codeset(
                        codeset.get("device_id")
                    )
                    break

            try:
                new_remote = await self.dock_coordinator.api.create_remote(
                    name=name,
                    device=device,
                    description=description,
                    icon=icon,
                )
                remote_entity_id = new_remote.get("entity_id")
                await self.dock_coordinator.api.get_remotes_complete()
            except Exception as err:
                _LOGGER.error("Failed to create new remote: %s", err)
                raise

        try:
            start_time = dt_util.utcnow()
            self.dock_coordinator.api.clear_learned_code()
            while (dt_util.utcnow() - start_time) < LEARNING_TIMEOUT:
                await asyncio.sleep(1)
                try:
                    if self.dock_coordinator.api.learned_code:
                        ir_format = self.dock_coordinator.api.learned_code["format"]
                        ir_code = self.dock_coordinator.api.learned_code["value"]

                        await self.dock_coordinator.api.add_remote_command_to_codeset(
                            remote_entity_id,
                            command,
                            ir_code,
                            ir_format,
                        )
                        self.dock_coordinator.api.clear_learned_code()
                        return
                except AuthenticationError:
                    continue

            raise TimeoutError(
                f"No infrared code received within {LEARNING_TIMEOUT.total_seconds()} seconds"
            )

        finally:
            persistent_notification.async_dismiss(
                self.hass, notification_id="learn_command"
            )

    async def async_send_command(self, **kwargs: Any) -> None:
        """Send a list of commands from a remote."""

        device = self.data.get("device")
        codeset = self.data.get("codeset")
        repeat = self.data.get("num_repeats", 0)
        dock_name = self.dock_name or self.data.get("dock", None)
        port = self.data.get("port", None)

        device = device.strip() if device else device
        codeset = codeset.strip() if codeset else codeset
        dock_name = dock_name.strip() if dock_name else dock_name
        port = port.strip() if port else port

        if port:
            port = self.translate_port(port)

        commands: list[str] = []
        if isinstance(self.data.get("command"), list):
            commands = self.data.get("command")
        else:
            commands.append(self.data.get("command"))

        for command in commands:
            command = command.strip()
            try:
                send_kwargs: dict[str, Any] = {
                    "emitter_name": dock_name,
                    "port_id": port,
                    "repeat": repeat,
                    "dock": (
                        self.dock_coordinator.api
                        if self.dock_coordinator is not None
                        else None
                    ),
                }
                if codeset:
                    send_kwargs["manufacturer"] = device
                    send_kwargs["codeset"] = codeset
                elif device:
                    send_kwargs["remote_name"] = device

                await self.coordinator.api.ir.send(command, **send_kwargs)
            except (AuthenticationError, OSError) as err:
                _LOGGER.error(
                    "Failed to send IR command via %s (port=%s): %s",
                    dock_name or "the default emitter",
                    port,
                    err,
                )
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="failed_to_send_command",
                ) from err

            except Exception as err:
                _LOGGER.error(
                    "Failed to send IR command via %s (port=%s): %s",
                    dock_name or "the default emitter",
                    port,
                    err,
                )
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="failed_to_send_command",
                ) from err

    def translate_port(self, port_name) -> str:
        """Translate the service value to dock internal port id"""
        match port_name:
            case "All Outputs" | "Default (all outputs)":
                return "0"
            case "Dock":
                if self.dock_coordinator is not None:
                    model = self.dock_coordinator.api.device.model_number.upper()
                    if model == "UCD2":
                        return "2"
                    if model == "UCD3":
                        return "3"
                return "3"
            case "Dock Top":
                return "2"
            case "Dock Bottom":
                return "1"
            case "Ext 1":
                return "4"
            case "Ext 2":
                return "8"
            case "Ext 1 & 2":
                return "12"
            case "Dock Bottom & Ext 1":
                return "5"
            case "Dock Bottom & Ext 2":
                return "9"
            case _:
                return port_name


def get_config_entry_by_remote_target(
    hass: HomeAssistant, service_call: ServiceCall
) -> UnfoldedCircleConfigEntry:
    """Return the config entry for a selected Unfolded Circle remote target.

    A Dock can expose a ``remote`` entity for its IR functionality. That
    entity belongs to the same config entry as its paired physical Remote, so
    either kind of remote entity can invoke this Remote-level action.
    """
    config_entries = {
        entry.entry_id: entry
        for entry in hass.config_entries.async_loaded_entries(DOMAIN)
    }
    entity_registry = er.async_get(hass)

    entity_ids = service_call.data.get("entity_id", [])
    if isinstance(entity_ids, str):
        entity_ids = [entity_ids]
    if len(entity_ids) == 1:
        entity = entity_registry.async_get(entity_ids[0])
        if entity is not None and entity.domain == "remote":
            config_entry = config_entries.get(entity.config_entry_id)
            if config_entry is not None:
                return config_entry

    device_ids = service_call.data.get("device_id", [])
    if isinstance(device_ids, str):
        device_ids = [device_ids]
    if len(device_ids) == 1:
        for entity in er.async_entries_for_device(entity_registry, device_ids[0]):
            if entity.domain != "remote":
                continue
            config_entry = config_entries.get(entity.config_entry_id)
            if config_entry is not None:
                return config_entry

    raise HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="unknown_config_entry",
    )


def get_config_entry_by_entity_id(
    hass: HomeAssistant, service_call: ServiceCall
) -> UnfoldedCircleConfigEntry | None:
    """Return the config entry for the given entity_id"""

    config_entries: list[UnfoldedCircleConfigEntry] = (
        hass.config_entries.async_loaded_entries(DOMAIN)
    )

    if "entity_id" in service_call.data:
        for config_entry in config_entries:
            entity_registry = er.async_get(hass)
            for selected_entity in service_call.data.get("entity_id", []):
                for entity in er.async_entries_for_config_entry(
                    entity_registry, config_entry.entry_id
                ):
                    if entity.entity_id == selected_entity:
                        return config_entry
    elif "device_id" in service_call.data:
        for config_entry in config_entries:
            entity_registry = er.async_get(hass)
            for selected_device in service_call.data.get("device_id", []):
                for device_id in er.async_entries_for_device(
                    entity_registry, selected_device
                ):
                    if device_id.device_id == selected_device:
                        return config_entry
    raise HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="unknown_config_entry",
    )
