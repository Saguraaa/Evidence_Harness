import logging
from traceback import walk_tb


def log_safe_exception(logger: logging.Logger, message: str, exc: Exception) -> None:
    # Neither exception messages nor source lines/locals are trusted to be free of credentials.
    stack = "\n".join(
        f"  {frame.f_code.co_filename}:{line} in {frame.f_code.co_name}"
        for frame, line in walk_tb(exc.__traceback__)
    )
    logger.error("%s: %s (details redacted)\n%s", message, type(exc).__name__, stack)
