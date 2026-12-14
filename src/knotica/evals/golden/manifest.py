"""The sibling ``MANIFEST.json`` that content-addresses a frozen evaluation set.

The proof that a set is the one that was frozen: a sha256 over the file's text as the
store reads it, in UTF-8, plus a ``split`` declaration that says which set it is -- ``held_out`` for
the golden eval set, ``canary`` for the canary. One reader parses and one check
seals both, so a set can never be loaded as the other: the caller says which split
it expects and a manifest of another split is a defect, never a manifest.

Parsing/verifying (read side) and rendering (freeze side) live together because
they are the two directions of one format -- a field added to the render must be
added to the parse in the same edit. The canary imports this module; this module
imports nothing from the canary.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal, Protocol, assert_never

from knotica.core.records import body_sha256
from knotica.evals.golden.contract import GoldenSetIntegrityError

#: The ``split`` value a conforming golden-set manifest must declare -- the marker
#: that this dataset is the held-out eval set, not the trainset.
GOLDEN_SPLIT = "held_out"

#: The ``split`` value a conforming canary manifest must declare.
CANARY_SPLIT = "canary"

#: The fields every set's manifest carries, in the order a manifest renders and
#: the reader reports them.
_STRING_FIELDS = ("sha256", "version", "source", "split")
_INTEGER_FIELD = "size"

_WITH_ARTICLE = {"string": "a string", "integer": "an integer"}


@dataclass(frozen=True, kw_only=True)
class GoldenManifest:
    """The sibling ``MANIFEST.json`` that content-addresses a frozen golden set.

    ``sha256`` is the digest of ``golden.jsonl``'s exact UTF-8 bytes; ``split`` is
    ``"held_out"`` for a conforming set; ``version``, ``source``, and ``size``
    record the freeze provenance. Parsed and verified on the read side; written on
    the freeze side.
    """

    sha256: str
    version: str
    source: str
    split: str
    size: int


@dataclass(frozen=True, kw_only=True)
class SetManifest:
    """A manifest read under the split its caller expected.

    The five fields every set carries, and ``extra`` -- the rest of the JSON
    object, for a set that records more (the canary's digests and provenance).
    """

    sha256: str
    version: str
    source: str
    split: str
    size: int
    extra: Mapping[str, object] = field(default_factory=lambda: MappingProxyType({}))


@dataclass(frozen=True)
class NotJson:
    """The text is not JSON, or is JSON the parser cannot finish (a number too long to convert).

    ``cause`` is the parser's own error, kept so a refusal built from this defect can
    chain it; it takes no part in equality and is never shown.
    """

    cause: Exception = field(compare=False, repr=False)


@dataclass(frozen=True)
class NotObject:
    """The manifest's JSON is not an object."""


@dataclass(frozen=True)
class MissingField:
    """A field every manifest carries is absent."""

    field: str


@dataclass(frozen=True)
class WrongFieldType:
    """A field is present with the wrong JSON type."""

    field: str
    expected: Literal["string", "integer"]


@dataclass(frozen=True)
class WrongSplit:
    """The manifest declares a split other than the one its reader expected."""

    declared: str
    expected: str


ManifestDefect = NotJson | NotObject | MissingField | WrongFieldType | WrongSplit


def parse_json_object(
    text: str, *, refuse_repeated_keys: bool = False
) -> dict[str, object] | NotJson | NotObject:
    """The JSON object ``text`` holds, or why it holds none.

    The one parser of a JSON object for a manifest, for a line of the canary's set and for
    a model's reply. Text the parser refuses and text it cannot finish (a number too long to
    convert, nesting too deep) are alike :class:`NotJson`; JSON that is not an object is
    :class:`NotObject`. A caller never sees a raw parser error.

    An object that repeats a key is read with the last value winning, as the golden set's
    manifest always has been, unless ``refuse_repeated_keys``: then it, or an object nested in
    it, that repeats a key is :class:`NotJson`, whose ``cause`` names no key.
    """
    try:
        data = json.loads(text, object_pairs_hook=_no_repeat if refuse_repeated_keys else None)
    except (ValueError, RecursionError) as error:
        return NotJson(cause=error)
    if not isinstance(data, dict):
        return NotObject()
    return data


def _no_repeat(pairs: list[tuple[str, object]]) -> dict[str, object]:
    members = dict(pairs)
    if len(members) != len(pairs):
        raise ValueError("an object repeats a key")
    return members


class _SealedManifest(Protocol):
    @property
    def sha256(self) -> str: ...


class _DefectFound(Exception):
    """Carries a defect out of the field readers to the one place that returns it."""

    def __init__(self, defect: ManifestDefect) -> None:
        super().__init__()
        self.defect = defect


def read_set_manifest(
    text: str, *, split: str, refuse_repeated_keys: bool = False
) -> SetManifest | ManifestDefect:
    """Parse a set's manifest, expecting it to declare ``split``.

    A field defect (not JSON, not an object, a missing or mistyped field) is
    reported before a declared split other than ``split``, so a malformed manifest
    is always told as malformed. A manifest that repeats a key is read as ever, the
    last value winning, unless ``refuse_repeated_keys``, which makes it not JSON.
    """
    try:
        manifest = _read_fields(text, refuse_repeated_keys=refuse_repeated_keys)
    except _DefectFound as found:
        return found.defect
    if manifest.split != split:
        return WrongSplit(declared=manifest.split, expected=split)
    return manifest


def verify_seal(manifest: _SealedManifest, body: str) -> bool:
    """Whether ``body``'s exact UTF-8 bytes are the ones the manifest's sha256 records."""
    return manifest.sha256 == body_sha256(body)


def defect_reason(defect: ManifestDefect) -> str:
    """The sentence fragment the golden loader reports for a manifest defect."""
    match defect:
        case NotJson():
            return "its MANIFEST.json is not valid JSON"
        case NotObject():
            return "its MANIFEST.json is not a JSON object"
        case MissingField(field=name):
            return f"its MANIFEST.json is missing the {name!r} field"
        case WrongFieldType(field=name, expected=expected):
            return f"its MANIFEST.json field {name!r} must be {_WITH_ARTICLE[expected]}"
        case WrongSplit(declared=declared, expected=expected):
            return f"its MANIFEST.json declares split {declared!r}, not {expected!r}"
        case _:
            assert_never(defect)


def _parse_manifest(text: str, *, topic: str) -> GoldenManifest:
    """Parse a golden-set manifest, raising a typed integrity error on a defect."""
    read = read_set_manifest(text, split=GOLDEN_SPLIT)
    if isinstance(read, NotJson):
        raise GoldenSetIntegrityError(topic, defect_reason(read)) from read.cause
    if not isinstance(read, SetManifest):
        raise GoldenSetIntegrityError(topic, defect_reason(read))
    return GoldenManifest(
        sha256=read.sha256,
        version=read.version,
        source=read.source,
        split=read.split,
        size=read.size,
    )


def _verify_manifest(manifest: GoldenManifest, golden_text: str, *, topic: str) -> None:
    """Check the manifest's sha256 against the golden bytes.

    The split was checked when the manifest was parsed, so a manifest of another
    split never reaches this check.
    """
    if not verify_seal(manifest, golden_text):
        raise GoldenSetIntegrityError(
            topic,
            "its golden.jsonl does not match the sha256 recorded in MANIFEST.json "
            "(the frozen set was modified after freezing)",
        )


def _render_manifest(manifest: GoldenManifest) -> str:
    """Serialize a :class:`GoldenManifest` to its ``MANIFEST.json`` text (trailing newline)."""
    payload = {
        "sha256": manifest.sha256,
        "version": manifest.version,
        "source": manifest.source,
        "split": manifest.split,
        "size": manifest.size,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def _read_fields(text: str, *, refuse_repeated_keys: bool) -> SetManifest:
    """The five fields and the rest of the object, or the first defect found."""
    data = parse_json_object(text, refuse_repeated_keys=refuse_repeated_keys)
    if isinstance(data, NotJson | NotObject):
        raise _DefectFound(data)
    strings = {name: _string_field(data, name) for name in _STRING_FIELDS}
    size = _integer_field(data, _INTEGER_FIELD)
    known = {*_STRING_FIELDS, _INTEGER_FIELD}
    extra = MappingProxyType({key: value for key, value in data.items() if key not in known})
    return SetManifest(
        sha256=strings["sha256"],
        version=strings["version"],
        source=strings["source"],
        split=strings["split"],
        size=size,
        extra=extra,
    )


def _present(data: dict[str, object], key: str) -> object:
    if key not in data:
        raise _DefectFound(MissingField(field=key))
    return data[key]


def _string_field(data: dict[str, object], key: str) -> str:
    value = _present(data, key)
    if not isinstance(value, str):
        raise _DefectFound(WrongFieldType(field=key, expected="string"))
    return value


def _integer_field(data: dict[str, object], key: str) -> int:
    value = _present(data, key)
    if not isinstance(value, int) or isinstance(value, bool):
        raise _DefectFound(WrongFieldType(field=key, expected="integer"))
    return value
