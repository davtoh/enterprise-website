"""Plugin registry package with lazy exports for stdlib-only scaffolding imports."""

import sys
import types

__all__ = ["AppPlugin", "MenuItemDefinition", "PluginZone", "registry"]

_LAZY_BASE_EXPORTS = ("AppPlugin", "MenuItemDefinition", "PluginZone")


class _PluginRegistryPackage(types.ModuleType):
    """Module subclass ensuring `plugin_registry.registry` always resolves to the singleton.

    Importing the submodule `plugin_registry.registry` (e.g. from `PluginRegistryConfig.ready()`
    or `rest_api.v1_urls`) causes Python's import machinery to bind the submodule object onto
    `plugin_registry.__dict__['registry']`, which shadows PEP 562 `__getattr__`. A data
    descriptor on the module class intercepts that submodule binding while keeping
    `plugin_registry` free of eager Django imports for `plugin_registry.scaffolding`.
    """

    @property
    def registry(self):
        override = self.__dict__.get("_registry_override")
        if override is not None:
            return override
        from .registry import registry as _registry

        return _registry

    @registry.setter
    def registry(self, value):
        if isinstance(value, types.ModuleType) and value.__name__ == f"{self.__name__}.registry":
            # Ignore importlib binding the submodule `plugin_registry.registry` onto the package.
            return
        self.__dict__["_registry_override"] = value

    @registry.deleter
    def registry(self):
        self.__dict__.pop("_registry_override", None)


def __getattr__(name: str):
    if name in _LAZY_BASE_EXPORTS:
        from .base import AppPlugin, MenuItemDefinition, PluginZone

        return {
            "AppPlugin": AppPlugin,
            "MenuItemDefinition": MenuItemDefinition,
            "PluginZone": PluginZone,
        }[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


sys.modules[__name__].__class__ = _PluginRegistryPackage
