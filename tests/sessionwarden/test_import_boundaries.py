"""Static check that sessionwarden keeps its import boundaries.

TestFindLibraryViolations is the actual check: no library module imports the app or an HTTP
framework, and only the SQLAlchemy subpackage imports SQLAlchemy. The other classes test the
helpers behind it, so the check cannot pass just because they find no files or no imports.
"""

import ast
from pathlib import Path
from typing import NamedTuple

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LIBRARY_PACKAGE = "sessionwarden"
LIBRARY_ROOT = PROJECT_ROOT / LIBRARY_PACKAGE
PACKAGE_INIT = LIBRARY_ROOT / "__init__.py"

# The library must not depend on the app or on an HTTP framework
FORBIDDEN_EVERYWHERE = ("app", "fastapi", "starlette")
# Only the SQLAlchemy integration may use SQLAlchemy; the core stays free of it
SQLALCHEMY_SUBPACKAGE = f"{LIBRARY_PACKAGE}.sqlalchemy"
FORBIDDEN_IN_CORE = ("sqlalchemy", SQLALCHEMY_SUBPACKAGE)

CORE_MODULE = f"{LIBRARY_PACKAGE}.tokens"
SQLALCHEMY_MODULE = f"{SQLALCHEMY_SUBPACKAGE}.models"


class LibraryModule(NamedTuple):
    name: str
    path: Path
    is_package: bool


def collect_library_modules() -> list[LibraryModule]:
    modules = []
    for path in sorted(LIBRARY_ROOT.rglob("*.py")):
        parts = path.relative_to(PROJECT_ROOT).with_suffix("").parts
        is_package = parts[-1] == "__init__"
        name = ".".join(parts[:-1] if is_package else parts)
        modules.append(LibraryModule(name, path, is_package))

    return modules


def is_within(name: str, package: str) -> bool:
    return name == package or name.startswith(f"{package}.")


def resolve_from_module(node: ast.ImportFrom, module: str, *, is_package: bool) -> str:
    if not node.level:
        return node.module or ""

    # A package's __init__ resolves relative imports against itself, a module against its parent
    package_parts = module.split(".") if is_package else module.split(".")[:-1]
    base = ".".join(package_parts[: len(package_parts) - (node.level - 1)])

    return f"{base}.{node.module}" if node.module else base


def find_forbidden_imports(source: str, module: str, *, is_package: bool = False) -> list[str]:
    forbidden = list(FORBIDDEN_EVERYWHERE)
    if not is_within(module, SQLALCHEMY_SUBPACKAGE):
        forbidden.extend(FORBIDDEN_IN_CORE)

    violations = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            candidate_groups = [[alias.name] for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            from_module = resolve_from_module(node, module, is_package=is_package)
            # An imported name may be a submodule, as in "from sessionwarden import sqlalchemy"
            candidate_groups = [
                [from_module, *(f"{from_module}.{alias.name}" for alias in node.names)]
            ]
        else:
            continue

        for candidates in candidate_groups:
            match = next(
                (
                    name
                    for name in candidates
                    if any(is_within(name, package) for package in forbidden)
                ),
                None,
            )
            if match is not None:
                violations.append(match)

    return violations


def find_library_violations() -> dict[str, list[str]]:
    return {
        module.name: found
        for module in collect_library_modules()
        if (
            found := find_forbidden_imports(
                module.path.read_text(encoding="utf-8"),
                module.name,
                is_package=module.is_package,
            )
        )
    }


class TestFindLibraryViolations:
    def test_find_library_violations_current_library_returns_empty_dict(self):
        assert find_library_violations() == {}


class TestCollectLibraryModules:
    def test_collect_library_modules_returns_package_init(self):
        package_init = LibraryModule(LIBRARY_PACKAGE, PACKAGE_INIT, is_package=True)

        assert package_init in collect_library_modules()


class TestFindForbiddenImports:
    @pytest.mark.parametrize(
        "source, expected_violation",
        [
            pytest.param("import app.core.config", "app.core.config", id="app"),
            pytest.param("from fastapi import Depends", "fastapi", id="fastapi"),
            pytest.param(
                "from starlette.requests import Request", "starlette.requests", id="starlette"
            ),
            pytest.param("import sqlalchemy", "sqlalchemy", id="sqlalchemy"),
            pytest.param(
                "from sqlalchemy.orm import Mapped", "sqlalchemy.orm", id="sqlalchemy_submodule"
            ),
            pytest.param(
                "from .sqlalchemy import models",
                SQLALCHEMY_SUBPACKAGE,
                id="relative_sqlalchemy_subpackage",
            ),
            pytest.param(
                "from sessionwarden import sqlalchemy",
                SQLALCHEMY_SUBPACKAGE,
                id="sqlalchemy_subpackage_as_name",
            ),
            pytest.param(
                "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import sqlalchemy",
                "sqlalchemy",
                id="type_checking_block",
            ),
        ],
    )
    def test_find_forbidden_imports_core_imports_forbidden_package_returns_violation(
        self, source: str, expected_violation: str
    ):
        assert find_forbidden_imports(source, CORE_MODULE) == [expected_violation]

    def test_find_forbidden_imports_package_init_imports_sqlalchemy_relatively_returns_violation(
        self,
    ):
        source = "from .sqlalchemy import models"

        violations = find_forbidden_imports(source, LIBRARY_PACKAGE, is_package=True)

        assert violations == [SQLALCHEMY_SUBPACKAGE]

    @pytest.mark.parametrize(
        "source",
        [
            pytest.param("import hashlib", id="standard_library"),
            pytest.param("from .tokens import TokenCodec", id="relative_core_module"),
            pytest.param(
                "from sessionwarden.errors import InvalidToken", id="absolute_core_module"
            ),
            pytest.param("import sqlalchemy_utils", id="similar_package_name"),
        ],
    )
    def test_find_forbidden_imports_core_imports_allowed_module_returns_empty_list(
        self, source: str
    ):
        assert find_forbidden_imports(source, CORE_MODULE) == []

    @pytest.mark.parametrize(
        "source",
        [
            pytest.param("import sqlalchemy", id="sqlalchemy"),
            pytest.param("from sqlalchemy.orm import Mapped", id="sqlalchemy_submodule"),
            pytest.param("from ..tokens import TokenCodec", id="core_module"),
        ],
    )
    def test_find_forbidden_imports_sqlalchemy_subpackage_imports_allowed_module_returns_empty_list(
        self, source: str
    ):
        assert find_forbidden_imports(source, SQLALCHEMY_MODULE) == []

    @pytest.mark.parametrize(
        "source, expected_violation",
        [
            pytest.param("import app.models", "app.models", id="app"),
            pytest.param("from fastapi import Depends", "fastapi", id="fastapi"),
        ],
    )
    def test_find_forbidden_imports_sqlalchemy_subpackage_imports_forbidden_package_returns_violation(
        self, source: str, expected_violation: str
    ):
        assert find_forbidden_imports(source, SQLALCHEMY_MODULE) == [expected_violation]
