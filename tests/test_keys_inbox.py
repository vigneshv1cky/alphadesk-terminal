"""The keys inbox (2026-12-12): typed values move into .env and the note is blanked."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("keys_inbox", Path(__file__).resolve().parents[1] / "scripts" / "keys_inbox.py")
inbox = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(inbox)

KEY, SECRET = "PKTESTKEYAAAA1111BBBB", "s" * 40


def test_labels_map_to_settings_and_quotes_are_stripped():
    found, problems = inbox.parse_inbox(f"# x\nalpaca key: `{KEY}`\nAlpaca Secret:  {SECRET}\nfmp: \"fmp-key-12345\"\nfinnhub:\nnotes: ignored\n")
    assert problems == []
    assert found == {"ALPACA_API_KEY": KEY, "ALPACA_SECRET_KEY": SECRET, "FMP_API_KEY": "fmp-key-12345"}


def test_problems_stop_everything():
    assert inbox.parse_inbox(f"alpaca key: {KEY}")[1]                       # a key without its secret
    assert inbox.parse_inbox(f"alpaca secret: {SECRET}")[1]                 # a secret without its key
    assert inbox.parse_inbox(f"alpaca key: BADKEY-1234567890\nalpaca secret: {SECRET}")[1]
    assert inbox.parse_inbox("fmp: two words here")[1]
    assert inbox.parse_inbox("fmp: short")[1]
    assert inbox.parse_inbox("polygon: abcdefgh1\nmassive: abcdefgh2")[1]   # the same setting, two values


def test_env_lines_are_replaced_in_place_or_added_and_duplicates_dropped():
    old = "A=1\nFMP_API_KEY=old-key-0000\nB=2\nFMP_API_KEY=older-key-9999\nALPACA_PAPER=true\n"
    new, status = inbox.update_env(old, {"FMP_API_KEY": "new-key-11111", "ALPACA_API_KEY": KEY})
    assert new == f"A=1\nFMP_API_KEY=new-key-11111\nB=2\nALPACA_PAPER=true\nALPACA_API_KEY={KEY}\n"
    assert status == {"FMP_API_KEY": "replaced", "ALPACA_API_KEY": "added"}
    assert inbox.update_env("FMP_API_KEY='same-key-1111'\n", {"FMP_API_KEY": "same-key-1111"})[1] == {"FMP_API_KEY": "unchanged"}


def test_the_inbox_is_blanked_and_keeps_its_labels_and_notes():
    text = f"# Keys inbox\nsome words: kept\nalpaca key: {KEY}\nfmp:   abc-key-12345\nfinnhub:\n"
    out = inbox.blank_inbox(text)
    assert KEY not in out and "abc-key-12345" not in out
    assert out == "# Keys inbox\nsome words: kept\nalpaca key:\nfmp:\nfinnhub:\n"


def test_end_to_end_prints_hints_only(tmp_path, capsys):
    note, env = tmp_path / "inbox.md", tmp_path / ".env"
    env.write_text("KEEP=1\n")
    env.chmod(0o600)
    note.write_text(f"alpaca key: {KEY}\nalpaca secret: {SECRET}\n")
    assert inbox.main(["--inbox", str(note), "--env", str(env), "--dry-run"]) == 0
    assert env.read_text() == "KEEP=1\n" and KEY in note.read_text()          # a dry run writes nothing
    assert inbox.main(["--inbox", str(note), "--env", str(env)]) == 0
    shown = capsys.readouterr().out
    assert KEY not in shown and SECRET not in shown and f"····{KEY[-4:]}" in shown
    assert env.read_text() == f"KEEP=1\nALPACA_API_KEY={KEY}\nALPACA_SECRET_KEY={SECRET}\n"
    assert oct(env.stat().st_mode & 0o777) == "0o600"
    assert KEY not in note.read_text() and SECRET not in note.read_text()
    assert "alpaca key:" in note.read_text()


def test_a_missing_inbox_is_made_from_the_template(tmp_path):
    note = tmp_path / "sub" / "inbox.md"
    assert inbox.main(["--inbox", str(note), "--env", str(tmp_path / ".env")]) == 0
    assert "alpaca key:" in note.read_text() and not (tmp_path / ".env").exists()
