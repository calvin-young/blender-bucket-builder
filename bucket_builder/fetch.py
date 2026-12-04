# SPDX-License-Identifier: GPL-3.0-or-later
"""The add-on's only network code: Install Decal Press (labels.py) downloads the
newest Decal Press release from GitHub, when the user presses that button and
Blender's online access is on. Nothing else in the add-on reaches the network
(tests/test_privacy.py allows network modules in this file alone, and only
github.com addresses in it). Nothing about the user or the file is sent.
"""

import json
import os
import urllib.request

REPO = "calvin-young/blender-decal-press"
RELEASES = f"https://api.github.com/repos/{REPO}/releases?per_page=10"
HOSTS = ("https://api.github.com/", "https://github.com/", "https://objects.githubusercontent.com/")


def _get(url, timeout):
    if not url.startswith(HOSTS):
        raise RuntimeError("not a GitHub address")
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"
                                               if "api.github" in url else "application/octet-stream"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def latest_zip_url(timeout=15):
    """(tag, url) of the newest release with a zip, pre-releases included (Decal Press has no other)."""
    for rel in json.loads(_get(RELEASES, timeout)):
        if rel.get("draft"):
            continue
        for a in rel.get("assets", ()):
            if a.get("name", "").endswith(".zip"):
                return rel.get("tag_name", ""), a["browser_download_url"]
    raise RuntimeError("no release with a zip found")


def decal_press_zip(folder, timeout=60):
    """Download the newest Decal Press zip into folder. Returns (tag, path)."""
    tag, url = latest_zip_url()
    path = os.path.join(folder, os.path.basename(url))
    with open(path, "wb") as f:
        f.write(_get(url, timeout))
    return tag, path
