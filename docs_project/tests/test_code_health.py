"""Проверки здоровья production-кода (спека 071).

Три инварианта, которые легко сломать правкой файла, но трудно заметить:

- нет подпорченной кодировки (`????` вместо кириллицы);
- нет BOM в исходниках;
- нет недостижимого кода после `return`/`raise`.
"""
import ast
import os
import sys

import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PROJECT_ROOT)

# Каталоги с production-кодом (тесты и сборка не проверяются)
SOURCE_DIRS = ('bot', 'UI/src', 'shared')
SKIP_DIRS = {'venv', '.venv', 'dist', 'build', '__pycache__', '.pytest_cache',
             'tests', 'test'}


def _iter_source_files():
    for root in SOURCE_DIRS:
        base = os.path.join(PROJECT_ROOT, root)
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for name in filenames:
                if name.endswith('.py'):
                    yield os.path.join(dirpath, name)


def _read(path):
    with open(path, 'rb') as f:
        return f.read()


class TestEncoding:
    def test_no_replacement_chars_in_sources(self):
        """Кириллица не заменена на вопросительные знаки."""
        broken = []
        for path in _iter_source_files():
            text = _read(path).decode('utf-8-sig')
            if '????' in text:
                broken.append(os.path.relpath(path, PROJECT_ROOT))
        assert not broken, f"Подпорченная кодировка в файлах: {broken}"

    def test_no_replacement_chars_in_specs(self):
        """В спеках (включая архив) нет подпорченной кириллицы."""
        specs_dir = os.path.join(PROJECT_ROOT, 'docs_project', 'specs')
        broken = []
        for dirpath, _dirnames, filenames in os.walk(specs_dir):
            for name in filenames:
                if not name.endswith('.md'):
                    continue
                path = os.path.join(dirpath, name)
                text = _read(path).decode('utf-8-sig')
                if '????' in text:
                    broken.append(os.path.relpath(path, PROJECT_ROOT))
        assert not broken, f"Подпорченная кодировка в файлах: {broken}"

    def test_no_bom_in_sources(self):
        """Исходники — UTF-8 без BOM."""
        with_bom = [os.path.relpath(p, PROJECT_ROOT)
                    for p in _iter_source_files()
                    if _read(p).startswith(b'\xef\xbb\xbf')]
        assert not with_bom, f"Файлы с BOM: {with_bom}"


# ─── Недостижимый код ─────────────────────────────────────────────────

EXIT_NODES = (ast.Return, ast.Raise)


def _always_exits(stmt):
    """True, если после выполнения stmt управление не возвращается."""
    if isinstance(stmt, EXIT_NODES):
        return True
    body = getattr(stmt, 'body', None)
    if isinstance(stmt, (ast.With, ast.AsyncWith)):
        return bool(body) and _always_exits(body[-1])
    if isinstance(stmt, ast.Try):
        if not (body and _always_exits(body[-1])):
            return False
        return bool(stmt.handlers) and all(
            h.body and _always_exits(h.body[-1]) for h in stmt.handlers
        )
    return False


def _unreachable_statements(body):
    """Операторы после безусловного выхода из блока."""
    result = []
    for index, stmt in enumerate(body[:-1]):
        if _always_exits(stmt):
            result.append(body[index + 1].lineno)
    return result


class _UnreachableVisitor(ast.NodeVisitor):
    def __init__(self, path):
        self.path = path
        self.found = []

    def _check(self, body, context):
        for lineno in _unreachable_statements(body):
            self.found.append((lineno, context))

    def visit_FunctionDef(self, node):
        self._check(node.body, node.name)
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node):
        self._check(node.body, node.name)
        self.generic_visit(node)

    def visit_If(self, node):
        self._check(node.body, 'if')
        self._check(node.orelse, 'if-else')
        self.generic_visit(node)

    def visit_For(self, node):
        self._check(node.body, 'for')
        self._check(node.orelse, 'for-else')
        self.generic_visit(node)

    def visit_While(self, node):
        self._check(node.body, 'while')
        self._check(node.orelse, 'while-else')
        self.generic_visit(node)

    def visit_With(self, node):
        self._check(node.body, 'with')
        self.generic_visit(node)

    def visit_AsyncWith(self, node):
        self._check(node.body, 'async with')
        self.generic_visit(node)

    def visit_Try(self, node):
        self._check(node.body, 'try')
        for handler in node.handlers:
            self._check(handler.body, 'except')
        self._check(node.orelse, 'try-else')
        self._check(node.finalbody, 'finally')
        self.generic_visit(node)


class TestUnreachableCode:
    def test_no_unreachable_code(self):
        """После return/raise нет выполняемого кода."""
        found = []
        for path in _iter_source_files():
            tree = ast.parse(_read(path).decode('utf-8-sig'))
            visitor = _UnreachableVisitor(path)
            visitor.visit(tree)
            for lineno, context in visitor.found:
                found.append(f"{os.path.relpath(path, PROJECT_ROOT)}:{lineno} ({context})")
        assert not found, f"Недостижимый код: {found}"


class TestUnusedImports:
    @pytest.mark.parametrize('path', list(_iter_source_files()))
    def test_no_unused_imports(self, path):
        """В production-модулях нет неиспользуемых импортов."""
        source = _read(path).decode('utf-8-sig')
        tree = ast.parse(source)
        lines = source.splitlines()

        imported = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported[alias.asname or alias.name.split('.')[0]] = node.lineno
            elif isinstance(node, ast.ImportFrom):
                if node.module == '__future__':
                    continue
                for alias in node.names:
                    if alias.name != '*':
                        imported[alias.asname or alias.name] = node.lineno

        used = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                used.add(node.id)
            elif isinstance(node, ast.Attribute):
                base = node
                while isinstance(base, ast.Attribute):
                    base = base.value
                if isinstance(base, ast.Name):
                    used.add(base.id)

        unused = []
        for name, lineno in imported.items():
            if name in used:
                continue
            if 'noqa' in lines[lineno - 1]:
                continue  # re-export
            # Имя может встречаться в строковых аннотациях — проверяем текст
            if any(name in line for index, line in enumerate(lines, 1) if index != lineno):
                continue
            unused.append(f"{name} (строка {lineno})")

        assert not unused, (f"{os.path.relpath(path, PROJECT_ROOT)}: "
                            f"неиспользуемые импорты: {unused}")
