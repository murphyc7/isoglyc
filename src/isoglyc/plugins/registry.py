"""A small generic registry with lazy entry-point discovery.

Plugins come from two places: explicit ``register`` calls (used by tests and by built-in
code) and installed packages that declare an entry point in a named group. Listing names
never imports a plugin. A plugin is imported, instantiated and checked on first ``get``, so
one broken third-party package cannot stop the others from being listed or used.

An entry point must resolve to a zero-argument callable (a class or a function) that
returns the plugin instance. Instances are not accepted, because a class and an instance
cannot be told apart reliably.
"""

from collections.abc import Callable
from importlib.metadata import EntryPoint, entry_points

from isoglyc.core.errors import PluginError, UnknownPluginError


class Registry[T]:
    """Maps plugin names to validated plugin instances."""

    def __init__(
        self,
        group: str,
        *,
        kind: str,
        validate: Callable[[str, object], T],
        discover: bool = True,
    ) -> None:
        """``validate(name, obj)`` returns ``obj`` as a ``T`` or raises ``PluginError``.

        With ``discover=False`` installed entry points are ignored, so tests see only what
        they register themselves.
        """
        self._scan_entry_points = discover
        self._group = group
        self._kind = kind
        self._validate = validate
        self._factories: dict[str, Callable[[], object]] = {}
        self._cache: dict[str, T] = {}
        self._failures: dict[str, str] = {}
        self._entry_points: dict[str, EntryPoint] | None = None
        self._conflicts: dict[str, str] = {}

    @property
    def group(self) -> str:
        """The entry-point group that third-party packages use."""
        return self._group

    def register(self, name: str, factory: Callable[[], object]) -> None:
        """Register ``factory`` under ``name``. Names are unique across all sources."""
        if not name:
            raise PluginError(f"{self._kind} name must not be empty")
        if name in self.names() or name in self._conflicts:
            raise PluginError(f"{self._kind} {name!r} is already registered")
        self._factories[name] = factory

    def names(self) -> list[str]:
        """Sorted names of every usable plugin. Nothing is imported."""
        return sorted({*self._factories, *self._discovered()})

    def get(self, name: str) -> T:
        """Return the plugin called ``name``, loading and checking it on first use."""
        if name in self._cache:
            return self._cache[name]
        eps = self._discovered()
        if name in self._conflicts:
            raise PluginError(f"{self._kind} {name!r}: {self._conflicts[name]}")
        if name in self._factories:
            factory = self._factories[name]
        elif name in eps:
            factory = self._loader(eps[name])
        else:
            known = ", ".join(self.names()) or "none"
            raise UnknownPluginError(f"unknown {self._kind} {name!r}; available: {known}")
        try:
            plugin = self._validate(name, factory())
        except PluginError as exc:
            self._failures[name] = str(exc)
            raise
        except Exception as exc:
            message = f"{self._kind} {name!r} failed to load: {type(exc).__name__}: {exc}"
            self._failures[name] = message
            raise PluginError(message) from exc
        self._cache[name] = plugin
        return plugin

    def problems(self) -> dict[str, str]:
        """Name to reason, for plugins that conflicted or failed to load so far."""
        self._discovered()
        return {**self._conflicts, **self._failures}

    def refresh(self) -> None:
        """Forget discovered entry points and load failures, so the next call rescans."""
        self._entry_points = None
        self._conflicts = {}
        self._failures = {}
        self._cache = {}

    @staticmethod
    def _loader(entry_point: EntryPoint) -> Callable[[], object]:
        def load() -> object:
            target = entry_point.load()
            if not callable(target):
                raise TypeError(f"entry point {entry_point.value!r} is not callable")
            return target()

        return load

    def _discovered(self) -> dict[str, EntryPoint]:
        if self._entry_points is None:
            found: dict[str, EntryPoint] = {}
            for ep in entry_points(group=self._group) if self._scan_entry_points else ():
                if ep.name in self._conflicts:
                    continue
                if ep.name not in found:
                    found[ep.name] = ep
                elif found[ep.name].value != ep.value:
                    del found[ep.name]
                    self._conflicts[ep.name] = "declared by more than one package"
            self._entry_points = found
        return self._entry_points
