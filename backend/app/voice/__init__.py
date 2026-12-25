"""Real-time voice runtime: speech pipeline, check-in tools and the call lifecycle."""

import os
from importlib.metadata import version as _distribution_version

import piopiy as _piopiy

# ONNX Runtime, which runs the voice detector, reports usage to Microsoft unless told not to.
# Set before anything loads it. Set ORT_DISABLE_TELEMETRY=0 to opt back in.
os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")

# The `piopiy` REST client and `piopiy-ai` install the same top level package. When the REST
# client's files win, `piopiy.version`, which the Gemini services import, goes missing.
if not hasattr(_piopiy, "version"):
    _piopiy.version = lambda: _distribution_version("piopiy-ai")
