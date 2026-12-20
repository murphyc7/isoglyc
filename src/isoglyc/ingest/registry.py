"""Finding and running importers."""

from pathlib import Path

from isoglyc.core.errors import (
    AmbiguousSourceError,
    IngestError,
    PluginError,
    UnsupportedSourceError,
)
from isoglyc.datamodel.capabilities import capability_names
from isoglyc.ingest.protocol import Importer, ImportOptions, ImportResult
from isoglyc.plugins.registry import Registry

IMPORTER_GROUP = "isoglyc.importers"

#: Below this confidence an importer is not considered a match.
DEFAULT_THRESHOLD = 0.5
#: The best importer must beat the runner-up by at least this much, or detection is ambiguous.
DEFAULT_MARGIN = 0.1


def _validate(name: str, obj: object) -> Importer:
    if not isinstance(obj, Importer):
        raise PluginError(f"importer {name!r} does not implement the Importer protocol")
    if obj.name != name:
        raise PluginError(f"importer registered as {name!r} calls itself {obj.name!r}")
    return obj


def new_registry(*, discover: bool = True) -> Registry[Importer]:
    """A fresh importer registry. Tests pass ``discover=False`` to ignore installed plugins."""
    return Registry(IMPORTER_GROUP, kind="importer", validate=_validate, discover=discover)


importers: Registry[Importer] = new_registry()


def detect(
    source: Path,
    *,
    registry: Registry[Importer] = importers,
    threshold: float = DEFAULT_THRESHOLD,
    margin: float = DEFAULT_MARGIN,
) -> Importer:
    """Pick the importer that recognises ``source``.

    Importers that fail to load are skipped and listed by ``registry.problems()``.
    """
    _require_file(source)
    scored: list[tuple[float, str]] = []
    for name in registry.names():
        try:
            importer = registry.get(name)
        except PluginError:
            continue
        scored.append((importer.sniff(source).confidence, name))
    scored.sort(key=lambda item: (-item[0], item[1]))
    matches = [item for item in scored if item[0] >= threshold]
    if not matches:
        raise UnsupportedSourceError("no importer recognises this source")
    best = matches[0][0]
    close = [name for score, name in matches if best - score < margin]
    if len(close) > 1:
        raise AmbiguousSourceError(f"several importers match about equally: {', '.join(close)}")
    return registry.get(close[0])


def load(
    source: Path,
    options: ImportOptions,
    *,
    importer: str | None = None,
    registry: Registry[Importer] = importers,
) -> ImportResult:
    """Import ``source`` with the named importer, or the one ``detect`` chooses."""
    _require_file(source)
    chosen = registry.get(importer) if importer is not None else detect(source, registry=registry)
    result = chosen.load(source, options)
    extra = result.dataset.capabilities & ~chosen.capabilities
    if extra:
        raise IngestError(
            f"importer {chosen.name!r} produced capabilities it did not declare: "
            f"{capability_names(extra)}"
        )
    return result


def _require_file(source: Path) -> None:
    if not source.is_file():
        raise IngestError("source is not a readable file")
