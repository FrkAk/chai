"""Upgrade coverage starts at the oldest supported schema."""

import ast
import sys
from pathlib import Path

from chai.store import migrations
from chai.store.migrations import upgrade

PACKAGE = Path(migrations.__file__).parent


def test_each_supported_source_has_one_step_and_the_first_schema_has_none():
    """Only supported older schemas can enter the conversion path."""
    assert 1 <= migrations.OLDEST_SUPPORTED <= upgrade.SCHEMA_VERSION
    assert set(migrations.MIGRATIONS) == set(
        range(migrations.OLDEST_SUPPORTED, upgrade.SCHEMA_VERSION)
    )


def test_migrations_import_only_the_standard_library():
    """Keep upgrade code independent of application services and dependencies."""
    for path in PACKAGE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                # Relative imports stay inside the package; nothing from chai.
                assert node.level <= 1, (path.name, node.module)
                names = [node.module] if node.level == 0 else []
            elif isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            else:
                continue
            for name in names:
                assert name.split(".")[0] in sys.stdlib_module_names, (path.name, name)
