"""Settings shared by every test."""

import os

# Services started by tests must never show real desktop notifications.
os.environ["SQUAWK_NO_NOTIFY"] = "1"

# The tests may be run from inside a Claude Code session. Its variables name
# that session's real inbox and token; no test may inherit them.
for _name in [name for name in os.environ if name.upper().startswith("CLAUDE")]:
    del os.environ[_name]
