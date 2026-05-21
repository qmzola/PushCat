import importlib
import logging
import pkgutil

logger = logging.getLogger("receivers")


def discover_receivers():
    for _, name, _ in pkgutil.iter_modules(__path__, prefix=__name__ + "."):
        if name.endswith("base") or name.endswith("registry"):
            continue
        try:
            importlib.import_module(f"{name}.plugin")
            logger.debug(f"Loaded receiver plugin: {name}")
        except Exception as e:
            logger.warning(f"Failed to load receiver plugin '{name}': {e}")
