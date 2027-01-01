"""Create the Codeberg release of a tag, with its CHANGELOG.md section as text.

Run by the ``codeberg-release`` step in ``.woodpecker/release.yml`` after the upload
to PyPI. Does nothing if the release exists, so it can also be run by hand:

    CODEBERG_TOKEN=... python tools/codeberg_release.py v0.4.0

Standard library only: nothing installed in CI gets to see the token.
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parents[1] / "CHANGELOG.md"
RELEASES_URL = "https://codeberg.org/api/v1/repos/PaZuFa/pazufa-scraper-core/releases"


def changelog_section(text: str, version: str) -> str:
    heading = re.search(rf"^## \[{re.escape(version)}\].*\n", text, re.MULTILINE)
    if not heading:
        raise ValueError(f"CHANGELOG.md has no section for {version}")
    rest = text[heading.end() :]
    next_heading = re.search(r"^## ", rest, re.MULTILINE)
    section = rest[: next_heading.start() if next_heading else None].strip()
    if not section:
        raise ValueError(f"the section for {version} in CHANGELOG.md is empty")
    return section


def create_release(tag: str, body: str, token: str) -> bool:
    """Return False if the tag already has a release."""
    request = urllib.request.Request(  # noqa: S310  # fixed https URL
        RELEASES_URL,
        data=json.dumps({"tag_name": tag, "name": tag, "body": body}).encode(),
        headers={
            "Authorization": f"token {token}",
            "Content-Type": "application/json",
            # Codeberg answers urllib's default User-Agent with 403.
            "User-Agent": "pazufa-release",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30):  # noqa: S310  # see above
            return True
    except urllib.error.HTTPError as error:
        if error.code == 409:
            return False
        raise


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("usage: codeberg_release.py vX.Y.Z")
    tag = sys.argv[1]
    token = os.environ.get("CODEBERG_TOKEN", "").strip()
    if not token:
        sys.exit("ERROR: CODEBERG_TOKEN is not set")
    try:
        body = changelog_section(
            CHANGELOG.read_text(encoding="utf-8"), tag.removeprefix("v")
        )
        created = create_release(tag, body, token)
    except ValueError as error:
        sys.exit(f"ERROR: {error}")
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:500]
        sys.exit(f"ERROR: Codeberg answered HTTP {error.code}: {detail}")
    except urllib.error.URLError as error:
        sys.exit(f"ERROR: Codeberg is not reachable: {error.reason}")
    print(f"Created release {tag}" if created else f"Release {tag} already exists")


if __name__ == "__main__":
    main()
