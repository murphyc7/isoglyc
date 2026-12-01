import pytest

from isoglyc import __version__
from isoglyc.cli import main


def test_help_includes_disclaimer(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "not a medical device" in capsys.readouterr().out


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["--version"])
    assert excinfo.value.code == 0
    assert __version__ in capsys.readouterr().out
