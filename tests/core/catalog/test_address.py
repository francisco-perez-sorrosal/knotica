"""The repository rule: what the catalog lists for a vault's ``origin`` address.

An http or https address loses its whole user part; an address of any other scheme loses only the
password and keeps the user's name, so it still clones; every address with a scheme loses its query
string and fragment. The short form and a local path are listed as git holds them, and no address
is no repository.
"""

from __future__ import annotations

from collections.abc import Callable
from itertools import product

import pytest

from knotica.core.catalog.address import listed_address

TOKEN = "tok3n"
PASSWORD = "s3cret"
PLAIN = "https://example.invalid/team/a.git"

SPECIFIED = [
    pytest.param(PLAIN, PLAIN, id="https-plain"),
    pytest.param(f"https://{TOKEN}@example.invalid/team/a.git", PLAIN, id="https-token"),
    pytest.param(f"https://user:{PASSWORD}@example.invalid/team/a.git", PLAIN, id="https-user-pw"),
    pytest.param("git@example.invalid:team/a.git", "git@example.invalid:team/a.git", id="scp"),
    pytest.param(
        "ssh://git@example.invalid/team/a.git",
        "ssh://git@example.invalid/team/a.git",
        id="ssh-user",
    ),
    pytest.param(
        f"ssh://user:{PASSWORD}@example.invalid/team/a.git",
        "ssh://user@example.invalid/team/a.git",
        id="ssh-user-pw",
    ),
    pytest.param(f"{PLAIN}?access_token={TOKEN}#readme", PLAIN, id="query-and-fragment"),
    pytest.param("/srv/repos/bare/a.git", "/srv/repos/bare/a.git", id="local-bare-path"),
]

EDGES = [
    pytest.param(
        f"https://{TOKEN}@example.invalid:8443/team/a.git",
        "https://example.invalid:8443/team/a.git",
        id="https-token-and-port",
    ),
    pytest.param(
        "https://example.invalid/team/a@b.git",
        "https://example.invalid/team/a@b.git",
        id="at-in-path",
    ),
    pytest.param("https://example.invalid/team/a.git?who=u@h", PLAIN, id="at-in-query"),
    pytest.param(
        f"https://u:{PASSWORD}@[2001:db8::1]:8443/a.git",
        "https://[2001:db8::1]:8443/a.git",
        id="ipv6-host",
    ),
    pytest.param("https://@example.invalid/team/a.git", PLAIN, id="empty-user-part"),
    pytest.param(f"https://a@b:{PASSWORD}@example.invalid/team/a.git", PLAIN, id="two-ats"),
    pytest.param(
        f"HTTPS://u:{PASSWORD}@example.invalid/team/a.git",
        "HTTPS://example.invalid/team/a.git",
        id="scheme-in-capitals",
    ),
    pytest.param(
        f"https://me%40corp.example:{PASSWORD}@example.invalid/team/a.git", PLAIN, id="pct40"
    ),
    pytest.param(
        f"https://u:{PASSWORD}@example.invalid/a.git\n",
        "https://example.invalid/a.git",
        id="newline",
    ),
    pytest.param(
        f"ssh://a@b:{PASSWORD}@example.invalid/x.git",
        "ssh://a@b@example.invalid/x.git",
        id="ssh-two-ats",
    ),
    pytest.param(
        f"ssh://git:{PASSWORD}@example.invalid:2222/x.git",
        "ssh://git@example.invalid:2222/x.git",
        id="ssh-port",
    ),
    pytest.param(
        f"ssh://:{PASSWORD}@example.invalid/x.git", "ssh://example.invalid/x.git", id="ssh-no-name"
    ),
    pytest.param(
        f"git://example.invalid/x.git?t={TOKEN}", "git://example.invalid/x.git", id="git-query"
    ),
    pytest.param(f"file:///srv/a.git#{TOKEN}", "file:///srv/a.git", id="file-fragment"),
    pytest.param("/srv/repos/a@b?c#d.git", "/srv/repos/a@b?c#d.git", id="local-path-with-marks"),
    pytest.param(
        f"{TOKEN}@example.invalid:team/a.git",
        f"{TOKEN}@example.invalid:team/a.git",
        id="scp-unchanged",
    ),
    pytest.param(
        f"hg::https://user:{PASSWORD}@example.invalid/team/a.git",
        "hg::https://example.invalid/team/a.git",
        id="remote-helper-https",
    ),
    pytest.param(
        f"hg::ssh://user:{PASSWORD}@example.invalid/x?t={TOKEN}",
        "hg::ssh://user@example.invalid/x",
        id="remote-helper-ssh",
    ),
    pytest.param(
        f"9p://user:{PASSWORD}@example.invalid/x", "9p://user@example.invalid/x", id="digit-scheme"
    ),
    pytest.param(
        "ext::ssh -i key user@example.invalid %S a.git",
        "ext::ssh -i key user@example.invalid %S a.git",
        id="remote-helper-command-unchanged",
    ),
]


@pytest.mark.parametrize(("raw", "listed"), [*SPECIFIED, *EDGES])
def test_an_origin_address_is_listed_by_the_repository_rule(raw: str, listed: str) -> None:
    assert listed_address(raw) == listed


@pytest.mark.parametrize(("raw", "listed"), [*SPECIFIED, *EDGES])
def test_a_listed_address_listed_again_is_unchanged(raw: str, listed: str) -> None:
    assert listed_address(listed_address(raw)) == listed


@pytest.mark.parametrize("raw", [None, ""])
def test_no_address_is_listed_as_no_repository(raw: str | None) -> None:
    assert listed_address(raw) is None


# A password holding a raw ``?``, ``#`` or ``/`` ends the authority before its ``@``: what is left
# where the host belongs is a piece of the secret. Git cannot use such an address.
NOT_A_HOST = [
    pytest.param(f"https://user:pa?{PASSWORD}@example.invalid/x", id="question-mark-in-password"),
    pytest.param(f"https://user:pa#{PASSWORD}@example.invalid/x", id="hash-in-password"),
    pytest.param(f"https://user:pa/{PASSWORD}@example.invalid/x", id="slash-in-password"),
    pytest.param(f"ssh://user:pa/{PASSWORD}@example.invalid/x", id="ssh-slash-in-password"),
    pytest.param(f"hg::https://user:pa?{PASSWORD}@example.invalid/x", id="behind-a-helper"),
    pytest.param(f"https://user:2024#{PASSWORD}@example.invalid/a.git", id="digits-then-a-hash"),
    pytest.param(f"https://user:1234/{PASSWORD}@example.invalid/x", id="digits-then-a-slash"),
    pytest.param(f"ssh://user:22?{PASSWORD}@example.invalid/x", id="ssh-digits-then-a-mark"),
    pytest.param("https://example.invalid:8443/team/a@b.git", id="a-port-and-an-at-after-it"),
    pytest.param("https://example.invalid:80a/x", id="port-with-a-letter"),
    pytest.param("https://[2001:db8::1]x:8443/x", id="text-after-a-bracket"),
    pytest.param("https://[2001:db8::1/x", id="bracket-never-closed"),
]


@pytest.mark.parametrize("raw", NOT_A_HOST)
def test_an_address_whose_host_and_port_cannot_be_read_is_listed_as_no_repository(raw: str) -> None:
    assert listed_address(raw) is None


def test_white_space_around_an_address_is_not_part_of_it() -> None:
    raw = f"  https://{TOKEN}@example.invalid/team/a.git\n"

    assert listed_address(raw) == PLAIN


@pytest.mark.parametrize(
    "raw",
    [
        "https://example.invalid:8443/team/a.git",
        "https://example.invalid/team/a@b.git",
        "https://example.invalid:/x",
        "https://example.invalid:8443",
        "ssh://git@example.invalid:22/x",
        "git://[2001:db8::1]/x",
        "git://[2001:db8::1]:9418/x",
        "file:///srv/a.git",
        "file://C:/srv/a.git",
    ],
)
def test_a_host_with_a_number_for_a_port_or_none_is_listed(raw: str) -> None:
    assert listed_address(raw) == raw


USER_PARTS = [TOKEN, f"user:{PASSWORD}", f"me%40corp:{PASSWORD}", f"a@b:{PASSWORD}", f":{PASSWORD}"]
HOSTS = ["example.invalid", "10.0.0.7", "[2001:db8::1]"]
PORTS = ["", ":8443"]
PATHS = ["", "/", "/team/a.git", "/a@b.git"]
TAILS = ["", f"?access_token={TOKEN}", f"#{PASSWORD}", f"?u=a@b#{TOKEN}"]


def generated(schemes: list[str], kept_user: Callable[[str], str]) -> list[tuple[str, str | None]]:
    """Every address of a bounded set of authorities, with the address the rule lists for it.

    ``kept_user`` answers what of a user part the scheme keeps before the ``@``.
    """
    cases: list[tuple[str, str | None]] = []
    for scheme, user, host, port, path, tail in product(
        schemes, USER_PARTS, HOSTS, PORTS, PATHS, TAILS
    ):
        kept = kept_user(user)
        listed = (
            f"{scheme}://{kept}@{host}{port}{path}" if kept else f"{scheme}://{host}{port}{path}"
        )
        # A port, and an ``@`` after the authority: what reads as a port may be a password's digits.
        expected = None if port and "@" in path + tail else listed
        cases.append((f"{scheme}://{user}@{host}{port}{path}{tail}", expected))
    return cases


def mismatches(cases: list[tuple[str, str | None]]) -> list[tuple[str, str | None]]:
    return [
        (raw, listed_address(raw)) for raw, expected in cases if listed_address(raw) != expected
    ]


def holding(cases: list[tuple[str, str | None]], secret: str) -> list[str | None]:
    return [listed for raw, _ in cases if secret in str(listed := listed_address(raw))]


HTTP_CASES = generated(["http", "https", "HTTPS", "Http"], lambda _user: "")
OTHER_CASES = generated(["ssh", "git+ssh", "SSH", "ftp"], lambda user: user.partition(":")[0])


def test_no_http_or_https_address_keeps_any_of_its_user_part() -> None:
    assert len(HTTP_CASES) == 1920
    assert mismatches(HTTP_CASES) == []
    assert holding(HTTP_CASES, TOKEN) == holding(HTTP_CASES, PASSWORD) == []


def test_an_address_of_another_scheme_keeps_the_name_and_loses_the_password_and_the_tail() -> None:
    assert mismatches(OTHER_CASES) == []
    assert holding(OTHER_CASES, PASSWORD) == []
