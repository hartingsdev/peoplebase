"""What the page “About and licences” shows: where the source is and what the app is built with."""

import json
from functools import cache
from pathlib import Path

# Where the source of this version can be found. The AGPL asks everybody who changes Peoplebase and lets others use
# it over a network to offer them the source of their version: whoever does that points this at their own copy.
SOURCE_URL = "https://github.com/hartingsdev/peoplebase"

LICENSE_URL = "https://www.gnu.org/licenses/agpl-3.0.html"


@cache
def packages() -> list[dict[str, str]]:
    """Written by `scripts/notices.py`."""
    return json.loads((Path(__file__).parent / "licenses.json").read_text())
