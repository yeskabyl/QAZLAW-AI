"""The outside world: the source of the legislation, the provider of the language model, and the search model.

onnxruntime, which runs the search model, sends data about its use to Microsoft unless it is told not to, and
it looks for that only once, when it is loaded. This file is always read before the module that loads it.
"""

import os

os.environ["ORT_DISABLE_TELEMETRY"] = "1"
