"""The repository rule: what the catalog lists for a vault's ``origin`` address, with no credential.

The address arrives as git holds it, credentials included. An http or https address loses its
whole user part (a name, a token, or a name and a password). An address of any other scheme loses
its password and keeps the user's name, so it still clones. Every address with a scheme loses its
query string and fragment, and one handed to a remote helper (``hg::https://...``) is read the same
way after the helper's name. An address with a scheme whose host and port cannot be read (a port
that is not a number, or a port with an ``@`` further on) is listed as no repository: git cannot
use it as meant, and what stands where the host belongs may be part of a password. Everything else, the short form ``user@host:path`` and a local path, is listed
as git holds it: the short form's user is a name, never a secret. Nothing here contacts the remote.

The parse is by hand rather than ``urllib.parse``: ``urlsplit`` drops tabs and newlines and raises
on a malformed bracket, and the rule keeps the rest of an address byte for byte.
"""

from __future__ import annotations

import re

# Git's own test for a URL: a scheme name followed by ``://``; the authority runs to the first
# ``/``, ``?`` or ``#``, and the path to the first ``?`` or ``#``. What follows the path is dropped.
# A remote helper's address (``<helper>::<address>``) is read past the helper's name, and a
# scheme may open with a digit: git hands both to a helper, credentials and all.
_NAME = r"[A-Za-z0-9][A-Za-z0-9+.-]*"
_WITH_A_SCHEME = re.compile(
    rf"(?P<helpers>(?:{_NAME}::)*)(?P<scheme>{_NAME})://(?P<authority>[^/?#]*)(?P<path>[^?#]*)"
)
_WHOLE_USER_PART_REMOVED = frozenset({"http", "https"})
# A host, bracketed or not, and after it at most a port that is a number. Anything else where the
# host belongs is not an address git can use, and may be a piece of a password (a raw ``?``, ``#``
# or ``/`` in one ends the authority before its ``@``): such an address is listed as none. So is
# one that reads as a host and a port and has an ``@`` further on: the port may be a password's
# digits, with the real host after that ``@``.
_HOST_AND_PORT = re.compile(r"(?:\[[^\[\]]*\]|[^:\[\]]*)(?P<port>:\d*)?")


def listed_address(raw: str | None) -> str | None:
    """Return the address the catalog lists for ``raw``, or ``None`` when there is no address."""
    address = raw.strip() if raw else ""
    if not address:
        return None
    parts = _WITH_A_SCHEME.match(address)
    if parts is None:
        return address
    helpers, scheme, authority, path = parts.group("helpers", "scheme", "authority", "path")
    host = _HOST_AND_PORT.fullmatch(authority.rpartition("@")[2])
    after_the_authority = address[parts.end("authority") :]
    if host is None or (host.group("port") is not None and "@" in after_the_authority):
        return None
    return f"{helpers}{scheme}://{_listed_authority(scheme, authority)}{path}"


def _listed_authority(scheme: str, authority: str) -> str:
    """The authority without its password, or without its whole user part for http and https.

    The user part runs to the authority's last ``@``, so a password holding an ``@`` goes with it.
    """
    user_part, at, host = authority.rpartition("@")
    if not at:
        return authority
    name = "" if scheme.lower() in _WHOLE_USER_PART_REMOVED else user_part.partition(":")[0]
    return f"{name}@{host}" if name else host
