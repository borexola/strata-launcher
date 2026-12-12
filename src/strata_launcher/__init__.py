"""Strata Launcher: a small desktop window to set up, start, stop and watch a local AI server, Strata or Basalt.

Unofficial: not made or endorsed by Strata (https://github.com/Niko1221/Strata) or by Basalt
(https://github.com/jesdga95/basalt). It contains neither server and runs the one that is installed.
"""

__version__ = "0.1.1"

APP_NAME = "Strata Launcher"
APP_ID = "strata-launcher"

# Where this project lives on GitHub, as "owner/name". The update check and the links in the window use it.
# A copy whose owner part is the placeholder "OWNER" keeps the update check off.
GITHUB_REPO = "borexola/strata-launcher"

STRATA_URL = "https://github.com/Niko1221/Strata"
BASALT_URL = "https://github.com/jesdga95/basalt"


def repo_is_set(repo: str = "") -> bool:
    repo = repo or GITHUB_REPO
    owner, _, name = repo.partition("/")
    return bool(owner and name) and owner != "OWNER"
