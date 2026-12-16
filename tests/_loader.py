"""Laedt Module der Integration ohne Home Assistant.

Das Paket-__init__ zieht Home Assistant nach; die Tests haengen die Module
deshalb unter ein leeres Ersatzpaket. Wo ein Modul selbst Home Assistant
importiert (coordinators.py), stellt stub_homeassistant() das Noetigste bereit.
"""

import importlib
import pathlib
import sys
import types

PKG = "eufy_s1_pro_under_test"
SRC = (
    pathlib.Path(__file__).resolve().parents[1]
    / "custom_components"
    / "eufy_robovac_s1_pro"
)


def load(name: str):
    if PKG not in sys.modules:
        pkg = types.ModuleType(PKG)
        pkg.__path__ = [str(SRC)]
        sys.modules[PKG] = pkg
    return importlib.import_module(f"{PKG}.{name}")


class FakeCoordinatorBase:
    """Ersatz fuer DataUpdateCoordinator: nur, was coordinators.py benutzt."""

    def __init__(self, *args, **kwargs):
        self.data = None
        self.listener_updates = 0

    def async_set_updated_data(self, data):
        self.data = data

    def async_update_listeners(self):
        self.listener_updates += 1


def stub_homeassistant() -> None:
    if "homeassistant.helpers.update_coordinator" in sys.modules:
        return
    ha = types.ModuleType("homeassistant")
    helpers = types.ModuleType("homeassistant.helpers")
    uc = types.ModuleType("homeassistant.helpers.update_coordinator")
    uc.DataUpdateCoordinator = FakeCoordinatorBase
    ha.helpers = helpers
    helpers.update_coordinator = uc
    sys.modules.setdefault("homeassistant", ha)
    sys.modules.setdefault("homeassistant.helpers", helpers)
    sys.modules["homeassistant.helpers.update_coordinator"] = uc
