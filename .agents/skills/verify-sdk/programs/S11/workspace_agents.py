"""Inspect project agent definitions using the public discovery API."""

from pathlib import Path
from tempfile import TemporaryDirectory

from sdk_verify import emit

from openhands.sdk.subagent import discover_agents


with TemporaryDirectory() as root:
    directory = Path(root) / ".agents" / "agents"
    directory.mkdir(parents=True)
    (directory / "reviewer.md").write_text(
        "---\nname: reviewer\ndescription: Review notes\n---\nRead the notes."
    )
    (reviewer,) = discover_agents(Path(root), include_user=False)
    emit(
        {
            "name": reviewer.name,
            "level": reviewer.level,
            "prompt": reviewer.system_prompt,
        }
    )
