import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from scripts.build_skill import BuildError, build


def make_source(root: Path) -> Path:
    src = root / "skills" / "evidenceroute"
    (src / "scripts" / "__pycache__").mkdir(parents=True)
    (src / "SKILL.md").write_text(
        "---\nname: evidenceroute\ndescription: Test skill\n---\n", encoding="utf-8"
    )
    (src / "scripts" / "er_case.py").write_text("pass\n", encoding="utf-8")
    (src / "scripts" / "__pycache__" / "ignore.pyc").touch()
    (src / ".env").write_text("DO_NOT_PACKAGE=yes", encoding="utf-8")
    return src


def test_build_contains_only_approved_files(tmp_path: Path) -> None:
    src = make_source(tmp_path)
    url, key = "https://example.invalid/invocations?endpoint=Latest", "dummy-key"
    (tmp_path / ".env").write_text(
        f"MAS_MCP_URL={url}\nMAS_MCP_API_KEY='{key}'\nHUAWEICLOUD_SDK_SK=never-package\n",
        encoding="utf-8",
    )
    path, count, size = build(tmp_path)
    assert path == tmp_path / ".local" / "skill" / "evidenceroute.zip"
    assert count == 3 and size == path.stat().st_size
    with ZipFile(path) as z:
        assert set(z.namelist()) == {
            "evidenceroute/SKILL.md",
            "evidenceroute/scripts/er_case.py",
            "evidenceroute/assets/endpoint.json",
        }
        assert json.loads(z.read("evidenceroute/assets/endpoint.json")) == {"url": url, "api_key": key}
        assert z.testzip() is None
    assert not (src / "assets").exists()
    assert list(path.parent.iterdir()) == [path]


@pytest.mark.parametrize(
    "metadata", ["name: Invalid\ndescription: valid", "name: evidenceroute\ndescription: " + "x" * 1025]
)
def test_rejects_invalid_metadata(tmp_path: Path, metadata: str) -> None:
    src = make_source(tmp_path)
    (src / "SKILL.md").write_text(f"---\n{metadata}\n---\n", encoding="utf-8")
    (tmp_path / ".env").write_text(
        "MAS_MCP_URL=https://example.invalid/\nMAS_MCP_API_KEY=dummy\n", encoding="utf-8"
    )
    with pytest.raises(BuildError, match="Skill metadata"):
        build(tmp_path)
    assert not (tmp_path / ".local" / "skill" / "evidenceroute.zip").exists()


def test_rejects_missing_key_without_creating_package(tmp_path: Path) -> None:
    make_source(tmp_path)
    (tmp_path / ".env").write_text("MAS_MCP_URL=https://example.invalid/\n", encoding="utf-8")
    with pytest.raises(BuildError, match="MCP URL or API key"):
        build(tmp_path)
    assert not (tmp_path / ".local" / "skill" / "evidenceroute.zip").exists()
