import importlib
import pkgutil
import logging

logger = logging.getLogger("pushWork")


def discover_senders():
    for _, name, _ in pkgutil.iter_modules(__path__, prefix=__name__ + "."):
        if name.endswith("base") or name.endswith("registry"):
            continue
        try:
            importlib.import_module(f"{name}.plugin")
            logger.debug(f"Loaded sender plugin: {name}")
        except Exception as e:
            logger.warning(f"Failed to load sender plugin '{name}': {e}")
