"""Bundled library of pre-tagged templates (regenerate with scripts/build_templates.py)."""

from dataclasses import dataclass
import json
from pathlib import Path

LIBRARY_DIR = Path(__file__).with_name("templates")


@dataclass(frozen=True)
class LibraryTemplate:
    template_id: str
    title: str
    description: str
    template: Path
    context: list[Path]

    def to_json(self) -> dict[str, str | list[str]]:
        return {"id": self.template_id, "title": self.title, "description": self.description,
                "context_files": [path.name for path in self.context]}


def list_templates(library_dir: Path = LIBRARY_DIR) -> list[LibraryTemplate]:
    catalog_path = library_dir / "catalog.json"
    if not catalog_path.is_file():
        return []
    templates: list[LibraryTemplate] = []
    for entry in json.loads(catalog_path.read_text(encoding="utf-8")):
        root = library_dir / entry["id"]
        templates.append(LibraryTemplate(
            entry["id"], entry["title"], entry["description"], root / entry["template"],
            [root / "context" / name for name in entry.get("context", [])],
        ))
    return templates


def get_template(template_id: str, library_dir: Path = LIBRARY_DIR) -> LibraryTemplate | None:
    # Look the id up in the catalog instead of joining it to a path: no traversal possible.
    return next((item for item in list_templates(library_dir) if item.template_id == template_id), None)
