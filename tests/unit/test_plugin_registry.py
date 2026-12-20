import sys
import types
from collections.abc import Callable
from importlib.metadata import EntryPoint

import pytest

from isoglyc.core.errors import PluginError, UnknownPluginError
from isoglyc.plugins import registry as registry_module
from isoglyc.plugins.registry import Registry

GROUP = "isoglyc.test_plugins"


class Widget:
    def __init__(self, name: str) -> None:
        self.name = name


def _validate(name: str, obj: object) -> Widget:
    if not isinstance(obj, Widget):
        raise PluginError(f"{name!r} is not a Widget")
    return obj


def _registry() -> Registry[Widget]:
    return Registry(GROUP, kind="widget", validate=_validate)


@pytest.fixture
def entry_points(monkeypatch: pytest.MonkeyPatch) -> list[EntryPoint]:
    """Installed entry points, replaced by a list the test controls."""
    declared: list[EntryPoint] = []

    def fake(*, group: str) -> list[EntryPoint]:
        assert group == GROUP
        return list(declared)

    monkeypatch.setattr(registry_module, "entry_points", fake)
    return declared


@pytest.fixture
def plugin_module(monkeypatch: pytest.MonkeyPatch) -> types.ModuleType:
    """An importable module that stands in for a third-party package."""
    module = types.ModuleType("fake_isoglyc_plugin")
    monkeypatch.setitem(sys.modules, "fake_isoglyc_plugin", module)
    return module


def _ep(name: str, attr: str) -> EntryPoint:
    return EntryPoint(name=name, value=f"fake_isoglyc_plugin:{attr}", group=GROUP)


def test_register_get_and_names_are_sorted(entry_points: list[EntryPoint]) -> None:
    reg = _registry()
    reg.register("b", lambda: Widget("b"))
    reg.register("a", lambda: Widget("a"))
    assert reg.names() == ["a", "b"]
    assert reg.get("a").name == "a"
    assert reg.group == GROUP


def test_installed_entry_points_can_be_ignored(
    entry_points: list[EntryPoint], plugin_module: types.ModuleType
) -> None:
    plugin_module.Make = lambda: Widget("viaep")  # type: ignore[attr-defined]
    entry_points.append(_ep("viaep", "Make"))
    quiet: Registry[Widget] = Registry(GROUP, kind="widget", validate=_validate, discover=False)
    assert quiet.names() == []
    quiet.register("viaep", lambda: Widget("viaep"))  # the same name is free to register
    assert quiet.names() == ["viaep"]
    assert quiet.problems() == {}


def test_plugins_are_created_once(entry_points: list[EntryPoint]) -> None:
    calls: list[int] = []

    def factory() -> Widget:
        calls.append(1)
        return Widget("a")

    reg = _registry()
    reg.register("a", factory)
    assert reg.get("a") is reg.get("a")
    assert calls == [1]


def test_duplicate_and_empty_names_are_rejected(entry_points: list[EntryPoint]) -> None:
    reg = _registry()
    reg.register("a", lambda: Widget("a"))
    with pytest.raises(PluginError, match="already registered"):
        reg.register("a", lambda: Widget("a"))
    with pytest.raises(PluginError, match="must not be empty"):
        reg.register("", lambda: Widget(""))


def test_unknown_name_lists_what_is_available(entry_points: list[EntryPoint]) -> None:
    reg = _registry()
    with pytest.raises(UnknownPluginError, match="available: none"):
        reg.get("x")
    reg.register("a", lambda: Widget("a"))
    with pytest.raises(UnknownPluginError, match="available: a"):
        reg.get("x")


def test_validation_failures_are_reported_and_remembered(entry_points: list[EntryPoint]) -> None:
    reg = _registry()
    reg.register("a", lambda: object())
    with pytest.raises(PluginError, match="not a Widget"):
        reg.get("a")
    assert "not a Widget" in reg.problems()["a"]


def test_factory_errors_are_wrapped(entry_points: list[EntryPoint]) -> None:
    def boom() -> Widget:
        raise RuntimeError("kaput")

    reg = _registry()
    reg.register("a", boom)
    with pytest.raises(PluginError, match="failed to load: RuntimeError: kaput"):
        reg.get("a")
    assert "kaput" in reg.problems()["a"]


def test_entry_points_are_listed_without_importing(
    entry_points: list[EntryPoint], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delitem(sys.modules, "fake_isoglyc_plugin", raising=False)
    entry_points.append(_ep("viaep", "Make"))
    reg = _registry()
    assert reg.names() == ["viaep"]
    assert "fake_isoglyc_plugin" not in sys.modules


def test_entry_point_classes_and_functions_are_instantiated(
    entry_points: list[EntryPoint], plugin_module: types.ModuleType
) -> None:
    plugin_module.Make = lambda: Widget("viaep")  # type: ignore[attr-defined]
    entry_points.append(_ep("viaep", "Make"))
    reg = _registry()
    assert reg.get("viaep").name == "viaep"
    assert reg.problems() == {}


def test_entry_point_that_is_not_callable_fails_cleanly(
    entry_points: list[EntryPoint], plugin_module: types.ModuleType
) -> None:
    plugin_module.Make = 42  # type: ignore[attr-defined]
    entry_points.append(_ep("viaep", "Make"))
    with pytest.raises(PluginError, match="not callable"):
        _registry().get("viaep")


def test_entry_point_that_cannot_be_imported_fails_cleanly(
    entry_points: list[EntryPoint], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delitem(sys.modules, "fake_isoglyc_plugin", raising=False)
    entry_points.append(_ep("viaep", "Make"))
    with pytest.raises(PluginError, match="ModuleNotFoundError"):
        _registry().get("viaep")


def test_conflicting_entry_points_are_excluded_and_reported(
    entry_points: list[EntryPoint], plugin_module: types.ModuleType
) -> None:
    plugin_module.Make = lambda: Widget("dup")  # type: ignore[attr-defined]
    entry_points.append(_ep("dup", "Make"))
    entry_points.append(_ep("dup", "Other"))
    entry_points.append(_ep("dup", "Third"))
    entry_points.append(_ep("fine", "Make"))
    reg = _registry()
    assert reg.names() == ["fine"]
    assert "more than one package" in reg.problems()["dup"]
    with pytest.raises(PluginError, match="more than one package"):
        reg.get("dup")
    with pytest.raises(PluginError, match="already registered"):
        reg.register("dup", lambda: Widget("dup"))


def test_identical_duplicate_entry_points_are_harmless(
    entry_points: list[EntryPoint], plugin_module: types.ModuleType
) -> None:
    plugin_module.Make = lambda: Widget("same")  # type: ignore[attr-defined]
    entry_points.extend([_ep("same", "Make"), _ep("same", "Make")])
    assert _registry().get("same").name == "same"


def test_explicit_registration_cannot_shadow_an_entry_point(
    entry_points: list[EntryPoint],
) -> None:
    entry_points.append(_ep("viaep", "Make"))
    with pytest.raises(PluginError, match="already registered"):
        _registry().register("viaep", lambda: Widget("viaep"))


def test_refresh_rescans_entry_points_and_clears_failures(
    entry_points: list[EntryPoint], plugin_module: types.ModuleType
) -> None:
    reg = _registry()
    assert reg.names() == []
    plugin_module.Make = lambda: Widget("late")  # type: ignore[attr-defined]
    entry_points.append(_ep("late", "Make"))
    assert reg.names() == []  # discovery is cached
    reg.refresh()
    assert reg.get("late").name == "late"
    reg.register("bad", lambda: object())
    with pytest.raises(PluginError):
        reg.get("bad")
    reg.refresh()
    assert reg.problems() == {}


def test_validate_callable_type_is_enforced_by_mypy_only() -> None:
    check: Callable[[str, object], Widget] = _validate
    assert check("w", Widget("w")).name == "w"
