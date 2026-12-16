"""Select platform for Eufy Robovac."""
import asyncio
import logging

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo, EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import clean_mode as cm
from .const import CONF_COORDINATOR, CONF_DISCOVERED_DEVICES, DOMAIN

logger = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the select platform."""
    discovered_devices = hass.data[DOMAIN][config_entry.entry_id][CONF_DISCOVERED_DEVICES]

    logger.debug("Setting up select entities for discovered devices: %s", discovered_devices)

    entities = []
    for device_id, props in discovered_devices.items():
        entities.append(CleaningModeSelect(coordinator=props[CONF_COORDINATOR]))

    async_add_entities(entities)


class CleaningModeSelect(CoordinatorEntity, RestoreEntity, SelectEntity):
    """Auswahlfeld fuer den Reinigungsmodus.

    Angezeigt wird der gewuenschte Modus, den der Coordinator fuehrt und
    dauerhaft speichert - nicht mehr der Live-Zustand des Roboters. Den meldet
    der Roboter nur bei Aenderungen (nach einem Neustart fehlt er) und waehrend
    eines Auftrags mit den Werten des Auftrags. Was der Roboter zuletzt
    gemeldet hat, steht zur Diagnose im Attribut reported_by_robot.
    """

    _attr_name = "Cleaning Mode"
    _attr_icon = "mdi:broom"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator):
        """Initialize the select entity."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.tuya_client.device_id}_cleaning_mode"

    async def async_added_to_hass(self) -> None:
        """Umstieg von aelteren Versionen: dort stand der Modus nur im Zustand
        dieser Entitaet. Ist noch nichts gespeichert, wird er von dort geholt."""
        await super().async_added_to_hass()
        if self.coordinator.cleaning_mode is not None:
            return
        last_state = await self.async_get_last_state()
        mode = cm.key_of(last_state.state) if last_state else None
        if mode is not None:
            logger.debug("Reinigungsmodus aus dem letzten Zustand uebernommen: %s", mode)
            await self.coordinator.async_set_cleaning_mode(mode)

    @property
    def device_info(self) -> DeviceInfo:
        """Return device info."""
        return DeviceInfo(
            identifiers={(DOMAIN, self.coordinator.tuya_client.device_id)},
            manufacturer="Eufy",
            name="Eufy Robovac S1 Pro",
            model="S1 Pro (T2080)",
        )

    @property
    def options(self) -> list[str]:
        """Return available options."""
        return cm.names()

    @property
    def current_option(self) -> str | None:
        """Der gewuenschte Modus; None, solange noch keiner bekannt ist."""
        return cm.name_of(self.coordinator.cleaning_mode)

    @property
    def extra_state_attributes(self) -> dict:
        """Zur Diagnose: der Modus, den der Roboter zuletzt gemeldet hat."""
        return {"reported_by_robot": cm.name_of(cm.mode_from_dps(self.coordinator.data))}

    async def async_select_option(self, option: str) -> None:
        """Change the selected option."""
        mode = cm.key_of(option)
        if mode is None:
            logger.error("Invalid cleaning mode selected: %s", option)
            return

        # Erst merken, dann senden: der Wunsch gilt fuer den naechsten Auftrag
        # auch dann, wenn der Roboter gerade nicht erreichbar ist.
        await self.coordinator.async_set_cleaning_mode(mode)

        cfg = cm.MODES[mode]
        try:
            await self.coordinator.tuya_client.async_set({cm.DPS_MODE: cfg["dps154"]})
            await asyncio.sleep(0.5)
            if cfg["dps10"]:
                await self.coordinator.tuya_client.async_set({cm.DPS_WATER: cfg["dps10"]})
            await asyncio.sleep(0.5)
            await self.coordinator.async_request_refresh()
            logger.info("Cleaning mode set to: %s", cfg["name"])
        except Exception as e:
            logger.error(
                "Reinigungsmodus %s gespeichert, aber nicht an den Roboter gesendet: %s",
                cfg["name"], e,
            )
