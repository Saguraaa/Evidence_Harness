"""Build the local EvidenceRoute Skill ZIP without logging credentials."""

import json
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

from dotenv import dotenv_values

MAX_BYTES = 10_000_000
SKILL = "evidenceroute"


class BuildError(Exception):
    """A packaging error safe to print to the user."""


def build(root: Path) -> tuple[Path, int, int]:
    source = root / "skills" / SKILL
    files = ["SKILL.md", "scripts/er_case.py"]
    if (source / "references/usage.md").is_file():
        files.append("references/usage.md")
    skill_text = (source / "SKILL.md").read_text(encoding="utf-8")
    front = re.match(r"\A---\n(.*?)\n---(?:\n|\Z)", skill_text, re.DOTALL)
    metadata = (
        dict(re.findall(r"^(name|description):[ \t]*(.*)$", front[1], re.MULTILINE)) if front else {}
    )
    description = metadata.get("description", "").strip()
    if metadata.get("name") != SKILL or not 1 <= len(description) <= 1024:
        raise BuildError(
            "Skill metadata must have the expected name and a description of 1–1024 characters"
        )
    config = dotenv_values(root / ".env", interpolate=False)
    url, key = config.get("MAS_MCP_URL") or "", config.get("MAS_MCP_API_KEY") or ""
    try:
        target = urlsplit(url)
        valid_url = (
            target.scheme == "https"
            and bool(target.hostname)
            and target.username is None
            and target.password is None
            and not target.fragment
        )
    except ValueError:
        valid_url = False
    if not valid_url or not re.fullmatch(r"[!-~]+", key):
        raise BuildError("Missing or invalid MCP URL or API key")

    dest = root / ".local" / "skill" / f"{SKILL}.zip"
    if not dest.parent.resolve().is_relative_to(root.resolve() / ".local"):
        raise BuildError("Skill archive must stay in the local output directory")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as directory:
        scratch = Path(directory)
        asset = scratch / "endpoint.json"
        asset.write_text(json.dumps({"url": url, "api_key": key}), encoding="utf-8")
        archive = scratch / dest.name
        expected = {f"{SKILL}/{name}" for name in [*files, "assets/endpoint.json"]}
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as bundle:
            for name in files:
                bundle.write(source / name, f"{SKILL}/{name}")
            bundle.write(asset, f"{SKILL}/assets/endpoint.json")
        size = archive.stat().st_size
        if size > MAX_BYTES:
            raise BuildError("Skill ZIP exceeds 10 MB")
        with ZipFile(archive) as bundle:
            if set(bundle.namelist()) != expected or bundle.testzip() is not None:
                raise BuildError("Skill ZIP validation failed")
        archive.replace(dest)
    return dest, len(expected), size


def main() -> int:
    try:
        path, count, size = build(Path(__file__).resolve().parents[1])
    except BuildError as exc:
        print(exc, file=sys.stderr)
        return 1
    except (OSError, ValueError):
        print("Could not build or validate the local Skill ZIP", file=sys.stderr)
        return 1
    print(f"{path}\nFiles: {count}\nSize: {size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
