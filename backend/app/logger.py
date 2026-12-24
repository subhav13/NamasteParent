"""Application logger: plain lines on stdout."""

import sys

from loguru import logger

logger.remove()
# backtrace/diagnose off: they would print local variables, including secrets and transcripts.
logger.add(
    sys.stdout,
    format="{time:YYYY-MM-DD HH:mm:ss} | {level:<8} | {name}:{function} - {message}",
    level="INFO",
    colorize=False,
    backtrace=False,
    diagnose=False,
)

__all__ = ["logger"]
