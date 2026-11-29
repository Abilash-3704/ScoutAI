"""Versioned prompt files: `prompts/<name>.v<N>.md`. The version is recorded with each output."""

import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Prompt:
    name: str
    version: int
    template: str

    def render(self, **values: str) -> str:
        # Plain replace (not str.format) so braces in user text or JSON examples are safe.
        out = self.template
        for key, value in values.items():
            out = out.replace("{" + key + "}", value)
        return out


def load_prompt(prompts_dir: Path, name: str) -> Prompt:
    """Load the highest version of the named prompt."""
    found = []
    for path in prompts_dir.glob(f"{name}.v*.md"):
        m = re.fullmatch(rf"{re.escape(name)}\.v(\d+)\.md", path.name)
        if m:
            found.append((int(m.group(1)), path))
    if not found:
        raise FileNotFoundError(f"no prompt named {name!r} in {prompts_dir}")
    version, path = max(found)
    return Prompt(name=name, version=version, template=path.read_text())
