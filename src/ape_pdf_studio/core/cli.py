"""Optional headless PDF commands: useful for automation and integration testing."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from ..preferences import application_settings, saved_language
from .localization import current_language, tr
from .user_paths import user_path

from .editor import parse_page_range
from .errors import PDFOperationError
from .broker_editor import BrokerEditor as PDFEditor


def _parse_args(argv):
    # argparse uses its own gettext hook for both help and diagnostics. Limit
    # the translation to parsing, including subcommands and early SystemExit.
    messages = {
        "usage: ": tr("Uso") + ": ",
        "positional arguments": tr("Argomenti"),
        "options": tr("Opzioni"),
        "show this help message and exit": tr("Mostra questo aiuto ed esci"),
        "%(prog)s: error: %(message)s\n": "%(prog)s: " + tr("ERRORE: {0}", "%(message)s") + "\n",
        "argument %(argument_name)s: %(message)s": tr("Argomento {0}: {1}", "%(argument_name)s", "%(message)s"),
        "the following arguments are required: %s": tr("Argomenti obbligatori mancanti: {0}", "%s"),
        "unrecognized arguments: %s": tr("Argomenti non riconosciuti: {0}", "%s"),
        "expected one argument": tr("Manca un valore"),
        "ignored explicit argument %r": tr("Valore inatteso: {0}", "%r"),
        "invalid %(type)s value: %(value)r": tr("Numero intero non valido: {0}", "%(value)r"),
        "invalid choice: %(value)r (choose from %(choices)s)": tr(
            "Scelta non valida: {0}. Valori ammessi: {1}", "%(value)r", "%(choices)s"),
    }
    original = argparse._
    try:
        argparse._ = lambda message: messages.get(message, message)
        return make_parser().parse_args(argv)
    finally:
        argparse._ = original


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ape-pdf-cli", description=tr("APE PDF Studio — motore di editing da terminale"))
    parser.add_argument("input", type=Path, metavar="PDF", help=tr("Documento PDF di partenza"))
    subs = parser.add_subparsers(dest="command", title=tr("Comandi"), metavar=tr("COMANDO"), required=True)
    subs.add_parser("info", help=tr("Visualizza informazioni sul PDF"))

    rotate = subs.add_parser("rotate", help=tr("Ruota una pagina"))
    rotate.add_argument("--degrees", type=int, default=90, choices=[90, 180, 270, -90, -180, -270],
                        help=tr("Angolo di rotazione in gradi"))

    delete = subs.add_parser("delete", help=tr("Elimina una pagina"))
    move = subs.add_parser("move", help=tr("Sposta la pagina di una posizione"))

    insert = subs.add_parser("insert", help=tr("Inserisci un PDF dopo una pagina"))
    insert.add_argument("--after", type=int, required=True, metavar=tr("PAGINA"), help=tr("Inserisci dopo questa pagina"))
    insert.add_argument("--file", type=Path, required=True, metavar="PDF", help=tr("PDF da inserire"))

    note = subs.add_parser("note", help=tr("Aggiungi una nota alla pagina"))
    for command in (rotate, delete, move, note):
        command.add_argument("page", type=int, metavar=tr("PAGINA"), help=tr("Numero di pagina (da 1)"))
    move.add_argument("direction", choices=["up", "down"], metavar="{up,down}", help=tr("Sposta su (up) o giù (down)"))
    note.add_argument("text", metavar=tr("TESTO"), help=tr("Testo della nota"))

    extract = subs.add_parser("extract", help=tr("Estrai un intervallo, ad es. 1,3-5"))
    extract.add_argument("pages", metavar=tr("PAGINE"), help=tr("Estrai un intervallo, ad es. 1,3-5"))

    for name, child in subs.choices.items():
        if name != "info":
            child.add_argument("-o", "--output", required=True, type=Path, metavar="PDF", help=tr("Percorso PDF di output"))
    return parser


def main(argv: list[str] | None = None) -> int:
    # Read the saved GUI preference before parsing even --help. Workers inherit
    # the same language without reading the user's settings in the sandbox.
    previous = os.environ.get("APE_UI_LANGUAGE")
    os.environ["APE_UI_LANGUAGE"] = saved_language(application_settings(), current_language())
    try:
        return _run(_parse_args(argv))
    finally:
        if previous is None:
            os.environ.pop("APE_UI_LANGUAGE", None)
        else:
            os.environ["APE_UI_LANGUAGE"] = previous


def _run(args) -> int:
    editor = None
    try:
        editor = PDFEditor(args.input)
        if args.command == "info":
            print(tr('File: {0}', user_path(args.input)))
            print(tr('Protetto: {0}', tr('Sì') if editor.encrypted else tr('No')))
            if not editor.encrypted:
                print(tr('Pagine: {0}', editor.metadata().page_count))
            return 0
        if args.command == "rotate":
            editor.rotate(args.page - 1, args.degrees)
        elif args.command == "delete":
            editor.delete(args.page - 1)
        elif args.command == "move":
            editor.move(args.page - 1, -1 if args.direction == "up" else 1)
        elif args.command == "insert":
            editor.insert_pdf(args.file, args.after - 1)
        elif args.command == "note":
            editor.add_note(args.page - 1, args.text)
        elif args.command == "extract":
            pages = parse_page_range(args.pages, editor.metadata().page_count)
            editor.extract(pages, args.output)
            print(tr('Creato: {0}', user_path(args.output)))
            return 0
        editor.save_as(args.output)
        print(tr('Creato: {0}', user_path(args.output)))
        return 0
    except (PDFOperationError, OSError) as exc:
        print(tr('ERRORE: {0}', exc), file=sys.stderr)
        return 2
    finally:
        if editor:
            editor.close()


if __name__ == "__main__":
    raise SystemExit(main())
