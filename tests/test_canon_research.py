"""Добірка research/1 зі старої версії порталу, без залежності від його коду."""
from pathlib import Path

from typer.testing import CliRunner

from nyshporka.canon.check import check
from nyshporka.cli import app
from nyshporka.storage.files import read_person


def test_import_research_v1(tmp_path: Path) -> None:
    root = tmp_path / "data" / "canonical"
    root.mkdir(parents=True)
    data = Path(__file__).with_name("research-v1.json").read_text(encoding="utf8")
    for i, key in enumerate(("DAD", "MOTHER", "CHILD", "FAMILY"), 1):
        prefix = "F" if i == 4 else "I"
        data = data.replace(f"#{key}#", f"{prefix}{i:04d}")
    packet = tmp_path / "sample.json"
    packet.write_text(data, encoding="utf8")
    cmd = ["canon", "import-research", str(packet), str(tmp_path)]
    runner = CliRunner()
    preview = runner.invoke(app, cmd)
    assert preview.exit_code == 0, preview.output
    assert not list(root.iterdir())
    first = runner.invoke(app, [*cmd, "--apply"])
    assert first.exit_code == 0, first.output
    assert check(tmp_path).ok
    people = [read_person(p) for p in (root / "persons").glob("*.md")]
    assert len(people) == 3
    child = next(p for p in people if p.parent_family)
    cit = child.facts[0].citations[0]
    assert cit.quote == "один\nдва\nтри"
    assert cit.note and "CC0" in cit.note
    second = runner.invoke(app, [*cmd, "--apply"])
    assert second.exit_code == 0 and "· 0" in second.output, second.output
    invalid = tmp_path / "invalid.json"
    invalid.write_text('{"schema":"nyshporka.research/2"}', encoding="utf8")
    bad = runner.invoke(app, ["canon", "import-research", str(invalid), str(tmp_path)])
    assert bad.exit_code != 0 and "Невідомий формат" in bad.output
