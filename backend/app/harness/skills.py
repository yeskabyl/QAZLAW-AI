"""Loading skills from ``SKILL.md`` files."""

from pathlib import Path

import yaml
from pydantic import ValidationError

from app.harness.contracts import SkillManifest


class SkillError(Exception):
    """A skill file that cannot be used. The application does not start with one."""


def load_skill(file: Path) -> SkillManifest:
    text = file.read_text(encoding="utf-8")
    parts = text.split("---\n", 2)
    if len(parts) != 3 or parts[0].strip():
        raise SkillError(f"{file.parent.name}: the file must start with front matter between two --- lines")
    try:
        manifest = SkillManifest.model_validate({**yaml.safe_load(parts[1]), "instructions": parts[2]})
    except (yaml.YAMLError, TypeError, ValidationError) as error:
        raise SkillError(f"{file.parent.name}: {error}") from error
    if manifest.name != file.parent.name:
        raise SkillError(f"{file.parent.name}: the name in the file is {manifest.name}")
    return manifest


def load_skills(folder: Path) -> dict[str, SkillManifest]:
    skills = [load_skill(file) for file in sorted(folder.glob("*/SKILL.md"))]
    return {skill.name: skill for skill in skills}
