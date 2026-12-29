import argparse
import os
from pathlib import Path
import subprocess
import sys

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.constants import UserAccessPermissions

from ape_pdf_studio.core.cli import main
from ape_pdf_studio.core.localization import current_language
from test_gui import app
from test_localization import preferences


pytestmark = pytest.mark.usefixtures("preferences")


@pytest.mark.parametrize("language,commands,page_label,error,missing", [
    ("it", "Comandi", "PAGINA", "Numero intero non valido", "Argomenti obbligatori mancanti"),
    ("en", "Commands", "PAGE", "Invalid integer", "Missing required arguments"),
    ("es", "Comandos", "PÁGINA", "Número entero no válido", "Faltan argumentos obligatorios"),
    ("fr", "Commandes", "PAGE", "Nombre entier incorrect", "Arguments obligatoires manquants"),
])
def test_saved_language_applies_before_argument_parsing(preferences, capsys, language, commands, page_label, error, missing):
    preferences.setValue("ui/language", language)
    preferences.sync()
    previous = current_language()
    gettext = argparse._
    for args, code, message in [
        (["--help"], 0, commands),
        (["doc.pdf", "rotate", "--help"], 0, page_label),
        (["doc.pdf", "rotate", "abc", "-o", "out.pdf"], 2, error),
        (["doc.pdf", "rotate", "1"], 2, missing),
    ]:
        with pytest.raises(SystemExit) as exit_info:
            main(args)
        assert exit_info.value.code == code
        out, err = capsys.readouterr()
        assert message in (err if code else out)
        assert not (out if code else err)
        assert current_language() == previous and argparse._ is gettext


def test_cli_language_fallback_and_invalid_preference(preferences, monkeypatch, capsys, tmp_path):
    monkeypatch.delenv("APE_UI_LANGUAGE", raising=False)
    monkeypatch.delenv("APEX_UI_LANGUAGE", raising=False)
    missing = [str(tmp_path / "missing.pdf"), "info"]
    assert main(missing) == 2
    assert "Seleziona un file PDF esistente." in capsys.readouterr().err
    assert "APE_UI_LANGUAGE" not in os.environ
    monkeypatch.setenv("APEX_UI_LANGUAGE", "fr")
    assert main(missing) == 2
    assert "Sélectionnez un fichier PDF existant." in capsys.readouterr().err
    monkeypatch.setenv("APE_UI_LANGUAGE", "en")
    assert main(missing) == 2
    assert "Select an existing PDF file." in capsys.readouterr().err
    preferences.setValue("ui/language", "unknown")
    assert main(missing) == 2
    assert "Seleziona un file PDF esistente." in capsys.readouterr().err
    assert current_language() == "en"


def test_cli_reads_gui_preference_in_separate_headless_process(app, preferences, tmp_path):
    from ape_pdf_studio.ui.main_window import MainWindow

    source = tmp_path / "rapport.pdf"
    writer = PdfWriter()
    writer.add_blank_page(240, 300)
    writer.write(source)
    settings_root = Path(preferences.fileName()).parents[1]
    script = """
import sys
from PySide6.QtCore import QCoreApplication, QSettings
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, sys.argv[1])
from ape_pdf_studio.core.cli import main
code = main(sys.argv[2:])
assert QCoreApplication.instance() is None and 'PySide6.QtWidgets' not in sys.modules
sys.exit(code)
"""
    def run(*args):
        return subprocess.run([sys.executable, "-c", script, str(settings_root), str(source), *args],
                              env={**os.environ, "PYTHONIOENCODING": "utf-8", "APE_UI_LANGUAGE": "it"},
                              capture_output=True, encoding="utf-8", timeout=60)

    window = MainWindow()
    try:
        window._apply_ui_language("fr")
        info = run("info")
        assert info.returncode == 0 and "Pages : 1" in info.stdout and "Protégé : Non" in info.stdout
        output = tmp_path / "sortie.pdf"
        failed = run("rotate", "4", "-o", str(output))
        assert failed.returncode == 2 and "ERREUR : Page non valide : 4." in failed.stderr
        assert not output.exists()
        window._apply_ui_language("es")
        success = run("rotate", "1", "-o", str(output))
        assert success.returncode == 0 and "Creado:" in success.stdout and str(output) in success.stdout
        assert PdfReader(output).pages[0].rotation == 90
        assert current_language() == window.language_name == "it"
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_cli_rotate_and_extract(tmp_path: Path):
    source = tmp_path / "in.pdf"
    rotated = tmp_path / "rotated.pdf"
    extracted = tmp_path / "extracted.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=400, height=600)
    writer.add_blank_page(width=500, height=700)
    writer.write(source)
    assert main([str(source), "rotate", "2", "-o", str(rotated)]) == 0
    assert PdfReader(rotated).pages[1].get("/Rotate") == 90
    assert main([str(source), "extract", "2", "-o", str(extracted)]) == 0
    assert len(PdfReader(extracted).pages) == 1
    assert float(PdfReader(extracted).pages[0].mediabox.width) == 500
    assert len(PdfReader(source).pages) == 2


def test_cli_error(tmp_path: Path):
    assert main([str(tmp_path / "missing.pdf"), "info"]) == 2


@pytest.mark.parametrize("algorithm", ["RC4-128", "AES-128", "AES-256"])
def test_cli_reads_permissions_only_pdf_without_a_password(tmp_path, capsys, algorithm):
    source = tmp_path / "restricted.pdf"
    writer = PdfWriter()
    writer.add_blank_page(250, 400)
    writer.encrypt("", owner_password="owner-secret", algorithm=algorithm,
                   permissions_flag=UserAccessPermissions.PRINT | UserAccessPermissions.EXTRACT)
    writer.write(source)
    assert main([str(source), "info"]) == 0
    assert not capsys.readouterr().err
    destination = tmp_path / "modified.pdf"
    assert main([str(source), "rotate", "1", "-o", str(destination)]) == 2
    assert not destination.exists()
