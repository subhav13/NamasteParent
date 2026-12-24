"""Real-time voice runtime: speech pipeline, check-in tools and the call lifecycle."""

from importlib.metadata import version as _distribution_version

import piopiy as _piopiy

# The `piopiy` REST client and `piopiy-ai` install the same top level package. When the REST
# client's files win, `piopiy.version`, which the Gemini services import, goes missing.
if not hasattr(_piopiy, "version"):
    _piopiy.version = lambda: _distribution_version("piopiy-ai")
