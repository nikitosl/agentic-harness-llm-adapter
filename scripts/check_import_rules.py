#!/usr/bin/env python3
"""
Check import dependency rules across openhands packages.

Rule: openhands.sdk should NOT import from openhands.agent_server.
"""

import ast
import sys
from pathlib import Path


class ImportChecker(ast.NodeVisitor):
    """AST visitor to extract import statements."""

    def __init__(self):
        self.imports: set[str] = set()

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.imports.add(alias.name)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module:
            self.imports.add(node.module)
        self.generic_visit(node)


def get_imports_from_file(file_path: Path) -> set[str]:
    """Extract all import module names from a Python file."""
    try:
        with open(file_path, encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=str(file_path))
        checker = ImportChecker()
        checker.visit(tree)
        return checker.imports
    except SyntaxError as e:
        print(f"Warning: Could not parse {file_path}: {e}", file=sys.stderr)
        return set()
    except Exception as e:
        print(f"Warning: Error reading {file_path}: {e}", file=sys.stderr)
        return set()


def check_sdk_imports(sdk_path: Path) -> list[tuple[Path, str]]:
    """Check that openhands.sdk doesn't import from agent_server."""
    violations = []
    forbidden = "openhands.agent_server"

    for py_file in sdk_path.rglob("*.py"):
        for imp in get_imports_from_file(py_file):
            if imp == forbidden or imp.startswith(f"{forbidden}."):
                violations.append((py_file, imp))

    return violations


def main(files: list[str] | None = None) -> int:
    """
    Main entry point for import rule checking.

    Args:
        files: Optional list of specific files to check. If None, checks all files.

    Returns:
        0 if no violations found, 1 otherwise.
    """
    repo_root = Path(__file__).parent.parent
    sdk_path = repo_root / "openhands-sdk" / "openhands" / "sdk"

    if files and not any(str(sdk_path) in str(Path(f).resolve()) for f in files):
        print("All import dependency rules satisfied!")
        return 0

    violations = check_sdk_imports(sdk_path)
    if violations:
        print("[ERROR] Violations in openhands.sdk:")
        for file, imp in violations:
            rel_path = file.relative_to(repo_root)
            print(f"  {rel_path}: imports {imp} (sdk should not import agent_server)")
        return 1

    print("All import dependency rules satisfied!")
    return 0


if __name__ == "__main__":
    # Get files from command line arguments (from pre-commit)
    files = sys.argv[1:] if len(sys.argv) > 1 else None
    sys.exit(main(files))
