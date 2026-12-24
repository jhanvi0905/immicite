from app.cli import main


def test_embed_without_a_voyage_key_exits_2(monkeypatch, capsys):
    monkeypatch.setenv("VOYAGE_API_KEY", "")
    assert main(["embed"]) == 2
    assert capsys.readouterr().err.strip() == "VOYAGE_API_KEY is not set"


def test_search_without_a_voyage_key_exits_2(monkeypatch, capsys):
    monkeypatch.setenv("VOYAGE_API_KEY", "")
    assert main(["search", "work permit"]) == 2
    assert capsys.readouterr().err.strip() == "VOYAGE_API_KEY is not set"
