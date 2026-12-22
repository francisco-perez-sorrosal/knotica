"""Who may read every configured vault, the catalog included, and who must take the knowledge ones.

The configured list holds the generated catalog's entry beside the knowledge vaults, so a consumer
that walks ``ConfiguredVaults.entries`` and acts on each as on a knowledge vault would read,
search or bill the catalog by mistake. Every consumer takes ``knowledge``, ``catalog`` or
``catalog_name``; ``entries`` and the configuration's ``catalog_vault`` key are read only where the
reader needs the catalog's entry beside the others, and each such module is named below with its
reason. A new reader fails this test until its author names it and says why, and an entry that
nothing needs any longer fails it too, so the list never outlives its readers.

The scan is syntactic: a read of ``entries`` is an attribute access on a name that a function takes
as a ``ConfiguredVaults`` or binds from a call that returns one, and a read of the key is its
literal (or a module constant holding it) subscripted or given to ``get``. It finds neither a list
reached through a container nor a key built at run time.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import knotica

SOURCE_ROOT = Path(knotica.__file__).resolve().parent
LIST_TYPE = "ConfiguredVaults"
CATALOG_KEY = "catalog_vault"

#: Modules that read ``entries``, by path under ``src/knotica``, each with the reason it needs the
#: catalog's entry among the others.
ENTRIES_READERS = {
    "core/config.py": "the one reader of the file: builds the entries, the knowledge and catalog "
    "views over them, and the listing that says every configured vault",
    "core/overview_read.py": "the overview shows the catalog's row beside the knowledge vaults' in "
    "name order, so it keeps an entry that is a knowledge vault or the catalog",
    "core/catalog/build.py": "refuses two vault names that differ only in letter case, the "
    "catalog's own among them: names only, no vault is read",
    "core/catalog/create.py": "refuses a name or a folder any configured vault already holds, the "
    "catalog's included: names and roots only, no vault is read",
    "core/catalog/offer.py": "picks a catalog name no entry holds in any case: names only",
}

#: Modules that read the configuration's ``catalog_vault`` key, with the reason. The listing's key
#: of the same name is read by the two listings that say every configured vault is listed.
KEY_READERS = {
    "core/config.py": "the one reader of the configuration file",
    "mcp_server/tools_dispatch_vault.py": "vault list and vault status say which entry is the "
    "catalog, and report a default set by hand to it",
}


def _name_of(func: ast.expr) -> str:
    return func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")


def returners_of_the_list(trees: list[ast.Module]) -> frozenset[str]:
    """Names of the functions whose return annotation holds the configured list."""
    return frozenset(
        node.name
        for tree in trees
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and node.returns is not None
        and LIST_TYPE in ast.unparse(node.returns)
    )


def _list_names(
    function: ast.FunctionDef | ast.AsyncFunctionDef, returners: frozenset[str]
) -> set[str]:
    """The names a function holds the configured list under: its parameters and its bindings."""
    arguments = function.args
    parameters = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]
    names = {
        argument.arg
        for argument in parameters
        if argument.annotation is not None and LIST_TYPE in ast.unparse(argument.annotation)
    }
    for node in ast.walk(function):
        if isinstance(node, ast.Assign | ast.AnnAssign) and isinstance(node.value, ast.Call):
            if _name_of(node.value.func) in returners:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                names.update(target.id for target in targets if isinstance(target, ast.Name))
    return names


def entries_reads(source: str, returners: frozenset[str]) -> list[int]:
    """Lines at which ``source`` reads ``entries`` off a configured list."""
    lines: list[int] = []
    for function in ast.walk(ast.parse(source)):
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        held = _list_names(function, returners)
        lines.extend(
            node.lineno
            for node in ast.walk(function)
            if isinstance(node, ast.Attribute)
            and node.attr == "entries"
            and isinstance(node.value, ast.Name)
            and node.value.id in held
        )
    return sorted(set(lines))


def catalog_key_reads(source: str) -> list[int]:
    """Lines at which ``source`` reads the ``catalog_vault`` key: subscripted or given to ``get``."""
    tree = ast.parse(source)
    spellings = {
        target.id
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Constant)
        and node.value.value == CATALOG_KEY
        for target in node.targets
        if isinstance(target, ast.Name)
    }

    def is_key(node: ast.expr) -> bool:
        if isinstance(node, ast.Constant):
            return node.value == CATALOG_KEY
        return isinstance(node, ast.Name) and node.id in spellings

    lines: list[int] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Subscript)
            and isinstance(node.ctx, ast.Load)
            and is_key(node.slice)
        ):
            lines.append(node.lineno)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and node.args
            and is_key(node.args[0])
        ):
            lines.append(node.lineno)
    return sorted(set(lines))


def _sources() -> dict[str, str]:
    return {
        path.relative_to(SOURCE_ROOT).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(SOURCE_ROOT.rglob("*.py"))
    }


@pytest.fixture(scope="module")
def sources() -> dict[str, str]:
    return _sources()


@pytest.fixture(scope="module")
def entries_found(sources: dict[str, str]) -> dict[str, list[int]]:
    returners = returners_of_the_list([ast.parse(text) for text in sources.values()])
    found = {path: entries_reads(text, returners) for path, text in sources.items()}
    return {path: lines for path, lines in found.items() if lines}


@pytest.fixture(scope="module")
def key_found(sources: dict[str, str]) -> dict[str, list[int]]:
    found = {path: catalog_key_reads(text) for path, text in sources.items()}
    return {path: lines for path, lines in found.items() if lines}


def test_only_the_named_modules_read_every_configured_vault(
    entries_found: dict[str, list[int]],
) -> None:
    strangers = {
        path: lines for path, lines in entries_found.items() if path not in ENTRIES_READERS
    }
    assert not strangers, (
        f"these modules read ConfiguredVaults.entries, which holds the catalog's entry: {strangers}; "
        "take .knowledge, .catalog or .catalog_name, or name the module in ENTRIES_READERS with its reason"
    )


def test_only_the_named_modules_read_the_catalog_key_of_the_configuration(
    key_found: dict[str, list[int]],
) -> None:
    strangers = {path: lines for path, lines in key_found.items() if path not in KEY_READERS}
    assert not strangers, (
        f"these modules read the {CATALOG_KEY} key: {strangers}; "
        "take ConfiguredVaults.catalog_name, or name the module in KEY_READERS with its reason"
    )


def test_every_named_reader_still_reads_what_it_is_named_for(
    entries_found: dict[str, list[int]], key_found: dict[str, list[int]]
) -> None:
    idle = {
        "entries": sorted(set(ENTRIES_READERS) - set(entries_found)),
        "catalog_vault": sorted(set(KEY_READERS) - set(key_found)),
    }
    assert idle == {"entries": [], "catalog_vault": []}, (
        f"these named modules no longer read what they are named for: {idle}; drop them from the list"
    )


def test_every_named_reader_is_a_module_and_gives_its_reason(sources: dict[str, str]) -> None:
    named = {**ENTRIES_READERS, **KEY_READERS}
    missing = sorted(path for path in named if path not in sources)
    reasonless = sorted(path for path, reason in named.items() if len(reason.split()) < 4)
    assert (missing, reasonless) == ([], [])


class TestTheScanFindsWhatItPins:
    """The scan is the pin: these cases show it flags a reader and passes a consumer that complies."""

    RETURNERS = frozenset({"configured_vaults"})

    def test_it_flags_an_entries_read_on_a_parameter_typed_as_the_list(self) -> None:
        source = (
            "def walk(configured: ConfiguredVaults | ConfigProblem):\n"
            "    return [entry.name for entry in configured.entries]\n"
        )
        assert entries_reads(source, self.RETURNERS) == [2]

    def test_it_flags_an_entries_read_on_a_name_bound_from_a_returning_call(self) -> None:
        source = (
            "def walk(path):\n"
            "    vaults = configured_vaults(path)\n"
            "    return tuple(vaults.entries)\n"
        )
        assert entries_reads(source, self.RETURNERS) == [3]

    def test_it_passes_a_consumer_that_takes_the_knowledge_vaults(self) -> None:
        source = (
            "def walk(configured: ConfiguredVaults):\n"
            "    vaults = configured_vaults()\n"
            "    return [entry for entry in configured.knowledge], vaults.catalog, vaults.catalog_name\n"
        )
        assert entries_reads(source, self.RETURNERS) == []

    def test_it_ignores_entries_of_other_things(self) -> None:
        source = (
            "def walk(manifest: Manifest):\n"
            "    vaults = other_listing()\n"
            "    return manifest.entries, vaults.entries\n"
        )
        assert entries_reads(source, self.RETURNERS) == []

    def test_it_flags_the_key_read_by_subscript_get_and_a_constant_that_holds_it(self) -> None:
        source = (
            'KEY = "catalog_vault"\n'
            "def read(config, listing):\n"
            '    config.get("catalog_vault")\n'
            "    config.get(KEY)\n"
            '    return listing["catalog_vault"]\n'
        )
        assert catalog_key_reads(source) == [3, 4, 5]

    def test_it_passes_a_key_that_is_only_written_or_spelled_in_a_message(self) -> None:
        source = (
            'KEY = "catalog_vault"\n'
            "def write(data, name):\n"
            "    data[KEY] = name\n"
            '    return {"catalog_vault": name}, "remove catalog_vault from the file"\n'
        )
        assert catalog_key_reads(source) == []
