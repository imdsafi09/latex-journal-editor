"""The command line, called the way a script would call it."""

import json
import zipfile

import pytest

from latexjournaleditor.cli import main
from latexjournaleditor.project.archive import import_any


def test_plan_and_convert(tmp_path, samples, capsys, dist):
    assert main(["convert", str(samples / "ieee-journal"), "elsarticle-num", "--plan"]) == 0
    assert "IEEEtran becomes elsarticle" in capsys.readouterr().out
    assert main(["convert", str(samples / "ieee-journal"), "elsarticle-num", "-o", str(tmp_path / "o"), "--no-build", "--json"]) == 0
    out = capsys.readouterr().out
    d = json.loads(out[out.index("{") :])
    assert d and (tmp_path / "o/main.tex").is_file() and (tmp_path / "o/conversion-report.html").is_file()


def test_build_check_pack(tmp_path, samples, capsys, dist):
    p = import_any(samples / "elsevier-article", tmp_path / "e")
    assert main(["build", str(p)]) == 0 and "OK" in capsys.readouterr().out
    assert main(["check", str(p), "--max-abstract", "5", "--report", str(tmp_path / "r.html"), "--json"]) in (0, 1)
    assert "abstract" in capsys.readouterr().out.lower() and "<html" in (tmp_path / "r.html").read_text("utf-8").lower()
    assert main(["pack", str(p), str(tmp_path / "s.zip")]) == 0
    assert "manuscript.tex" in zipfile.ZipFile(tmp_path / "s.zip").namelist()


def test_failures_have_an_exit_code(tmp_path, capsys, dist):
    (tmp_path / "main.tex").write_text("\\documentclass{article}\n\\begin{document}\n\\nope\n\\end{document}")
    assert main(["build", str(tmp_path)]) == 1
    assert "main.tex:3" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["build", str(tmp_path / "missing")])
    with pytest.raises(SystemExit):
        main(["convert", str(tmp_path), "no-such-template"])


def test_templates_and_doctor(capsys, dist):
    assert main(["templates"]) == 0 and "ieee-trans" in capsys.readouterr().out
    assert main(["doctor"]) == 0 and "pdflatex" in capsys.readouterr().out
