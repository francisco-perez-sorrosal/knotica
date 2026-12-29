"""The build's format level: the one number a vault's writer floor is compared with.

A vault records, in its ``.knotica/format.json``, the lowest format level a build may write it
at (:mod:`knotica.core.writer_floor`). The package's version cannot be that number: one string
spans every commit of an editable install, so it does not move when a record's meaning does.
This module declares the level once, beside the digests of the record shapes it was declared
for; ``tests/test_format_level.py`` computes the shapes from the code and fails until they
agree with what is stated here.

Changing the shape of a record the build writes or the merge guard protects fails that test
until the same change states the level for it, in one of two ways:

* **raise** ``FORMAT_LEVEL`` by one and redeclare every shape in ``RECORD_SHAPES``, emptying
  ``KEPT`` (a build at the new level writes records an older build must not rewrite);
* **keep** the level and append a ``Kept`` line to ``KEPT`` with the record, its new digest
  and a one-line reason why a build at the current level carries the change safely.

The level is a whole number of at least 1 and only rises. A change that alters a record's
meaning without altering its shape is not seen by the test; review catches it.

Stdlib only and data only: nothing here imports another module of the package.
"""

from collections.abc import Mapping
from types import MappingProxyType
from typing import NamedTuple

__all__ = ["FORMAT_LEVEL", "KEPT", "RECORD_SHAPES", "Kept"]

#: Read as a module attribute at the moment a write is admitted, so a test can set it.
FORMAT_LEVEL = 1


class Kept(NamedTuple):
    """A shape change a build at the current level carries safely: the record, its new digest, why."""

    record: str
    digest: str
    reason: str


#: Each record a rewriter writes whole or the merge guard protects, to the digest of its shape
#: when ``FORMAT_LEVEL`` was last raised.
RECORD_SHAPES: Mapping[str, str] = MappingProxyType(
    {
        "arena-state": "1f16d7c62ed436c8ad8a9c75ac60e2ee90cd8aae7c59f800286eb4728889084e",
        "autonomy": "6e780a7d2bc4611ab40931994e0ade4457b16111b1564bde205de51f4d83171a",
        "canary-manifest": "dbf59c1f1e26bc073fee85e3a8072aafaf68fb82c894fe0a84e4e84e76daa344",
        "canary-measurement": "c5db87fb9c3c5ec61a4a2cc607387b6ce7aa2480313d41e4bb3afde0fbcf8ee9",
        "canary-question": "afcf908ec77549afbfe6c4d0e882659e9fff63e7d1a4b13d945b361e0dfdea60",
        "canary-reading": "ca420a10b26e1668d9caaaf88559bdd5c87ce2540c97b4c29ddfd67f4eca93ac",
        "canary-state": "0b14900411c98635e6d7c809e1dbaf35bfd3662728f201411e33d9bd2a7ba7ac",
        "charter-record": "d81055ecaaa681890195ca9cc66b3cd0d9e5d81f48b401371d8ea90970e291de",
        "compile-state": "db00d84b79878e4789e2b6062814ed25b4cbe779990b5d81fb3e212ea89febfd",
        "floors-switch": "e61c07ccfa87f080294c9bdec918ff154c40a3f33f5565f875863080e582cc89",
        "format": "060bebf5c5157d7c595cbf85d67f5c7dc9942fd459274c95f7d8eb7ae87e2afb",
        "gap-record": "4d17431df38bfd99a1620c842b4617066cd4195982429c5299368a5a4beee914",
        "goals-record": "1f31f3c7a4ec4145a4ab046c4ccdfcdb885acb2948aad48b4097b1c142588d41",
        "golden-line": "9b7c3d74622c1105b84d263c7cc1a9fa9533c0bc0213df56aede27356e564de4",
        "golden-manifest": "ae87b0e45f0bd97c8f30ff57103bd92a41ed400c78af372e303a1a78ef90f8b6",
        "golden-review-line": "6ae02cf3587b9fd3f1c584e9ced37b9e6a6ced63de788bffe1ce92747ddc7936",
        "loop-state": "dcb68573aadca1918fadc40be034a4d79bc48fb2ab4757a041256127bf1383f8",
        "noise-measurement": "11fd59be273a5bb673e52616d3d291d4a64f769e0383853f21f96edf0c82ec00",
        "vault-charter-record": "016a2099827f6845cfaf2441319e309ff0f731c98ab0a0f11ff9200f4ac534e1",
        "verdict-record": "da4bc18a51a3d68ba40f1e92b890623c5b0adc42e76179bd723bd13598813538",
    }
)

#: Shape changes stated without raising the level, oldest first; the newest line for a record
#: is its declaration. Emptied whenever the level is raised.
KEPT: tuple[Kept, ...] = (
    Kept(
        "charter-record",
        "d81055ecaaa681890195ca9cc66b3cd0d9e5d81f48b401371d8ea90970e291de",
        "a new record family no build below this one writes, so no older writer can drop its fields",
    ),
    Kept(
        "goals-record",
        "1f31f3c7a4ec4145a4ab046c4ccdfcdb885acb2948aad48b4097b1c142588d41",
        "a new record family no build below this one writes, so no older writer can drop its fields",
    ),
    Kept(
        "vault-charter-record",
        "016a2099827f6845cfaf2441319e309ff0f731c98ab0a0f11ff9200f4ac534e1",
        "a new record family no build below this one writes, so no older writer can drop its fields",
    ),
    Kept(
        "floors-switch",
        "e61c07ccfa87f080294c9bdec918ff154c40a3f33f5565f875863080e582cc89",
        "a new record family no build below this one writes, so no older writer can drop its fields",
    ),
    Kept(
        "verdict-record",
        "da4bc18a51a3d68ba40f1e92b890623c5b0adc42e76179bd723bd13598813538",
        "a new record family no build below this one writes, so no older writer can drop its fields",
    ),
)
