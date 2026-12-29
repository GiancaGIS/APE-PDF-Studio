"""Fidelity within the edited line, including the saved and reopened PDF."""
import pymupdf
import pytest
from pypdf import PdfReader
from PySide6.QtCore import QSize

from ape_pdf_studio.core.broker_editor import BrokerEditor
from ape_pdf_studio.core.editor import PDFEditor
from ape_pdf_studio.core.security.pdf_runtime import open_static_pdf
from ape_pdf_studio.core.workers.rpc_validation import result
from ape_pdf_studio.ui.viewer.remote_pdf import RemoteDocument
from test_paragraph_reflow import paragraph_pdf


def images(editor):
    remote = RemoteDocument(editor)
    remote.load(editor.path)

    def pixels(scale):
        image = remote.render(0, QSize(400 * scale, 240 * scale))
        return bytes(image.constBits())

    with open_static_pdf(editor.path) as pdf:
        return {(scale, channels): data for scale in (1, 2) for channels, data in (
            (3, pdf[0].get_pixmap(matrix=pymupdf.Matrix(scale, scale)).samples),
            (4, pixels(scale)))}


@pytest.mark.parametrize('before,after', [('di maggio 2026', 'di maggio 2027'), ('1.250,00', '1.280,00')])
def test_local_digit_keeps_every_other_pixel_after_reopen(tmp_path, before, after):
    source = tmp_path / 'invoice.pdf'
    prefix = 'Importo totale\nper il servizio erogato nel mese\n'
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=400, height=240)
        page.draw_rect((25, 45, 205, 155), color=None, fill=(.85, .96, 1))
        page.insert_text((48, 90), prefix + before, fontsize=12, lineheight=1.3, fontname='helv')
        page.insert_text((250, 90), 'EUR', fontsize=12)
        pdf.save(source)

    original = source.read_bytes()
    editor = BrokerEditor(source)
    output = tmp_path / 'saved.pdf'
    try:
        old = images(editor)
        target = editor.text_at(0, (51, 120))
        assert target.text == before
        i = next(i for i, pair in enumerate(zip(before, after)) if pair[0] != pair[1])
        left, right = target.stops[i][0], target.stops[i+1][0]
        preview, pixels = editor.preview_text(target, after, target.size, None, raster=True)
        assert preview['fits'] and preview['raster'], preview['message']
        assert not preview['message'] and not preview['fallback']
        editor.replace_text(target, after)
        editor.save_as(output)
    finally:
        editor.close()
    editor = BrokerEditor(output)
    try:
        with open_static_pdf(editor.path) as pdf:
            page = pdf[0]
            assert len(page.search_for(after)) == 1 and not page.search_for(before)
            box, width, height = preview['raster']
            scale = width / (box[2] - box[0])
            patch = page.get_pixmap(clip=box, matrix=pymupdf.Matrix(scale, scale))
            assert (patch.width, patch.height) == (width, height)
            assert sum(abs(a - b) for a, b in zip(pixels, patch.samples)) / len(pixels) <= .25
        for (scale, channels), data in images(editor).items():
            previous = old[scale, channels]
            assert previous != data
            stride = 400 * scale * channels
            for y in range(240 * scale):
                start = y * stride
                end = start + stride
                if 106 * scale <= y <= 128 * scale:
                    a = start + int((left - 1) * scale) * channels
                    b = start + round((right + 1) * scale) * channels
                    assert data[start:a] == previous[start:a] and data[b:end] == previous[b:end]
                else:
                    assert data[start:end] == previous[start:end]
        assert editor.text_at(0, (51, 120)).text == after
        for text in (PdfReader(output).pages[0].extract_text(), editor.call('qt_all_text', editor.path, 0)['text']):
            assert text.count(after) == 1 and before not in text
            assert text.index('Importo totale') < text.index('per il servizio') < text.index(after)
        editor.replace_text(editor.text_at(0, (51, 120)), before)
        assert editor.text_at(0, (51, 120)).text == before
        assert source.read_bytes() == original
    finally:
        editor.close()


def test_local_selected_style_and_untrusted_caret_positions(paragraph_pdf):
    editor = PDFEditor(paragraph_pdf)
    try:
        target = editor.text_at(0, (60, 90))
        formatting = (None, 0x0044ff, None, None, None, (1, 4))
        info = editor.text_preview(target, 'Alpha', 12, None, formatting)
        assert info['fits'], info['message']
        assert [(r[0], r[3]) for r in info['runs']] == [('A', 0), ('lph', 0x0044ff), ('a', 0)]
        for invalid in ((), ((0, 0), (float('nan'), 1)), ((0, 0), (1e20, 1))):
            runs = list(info['runs'])
            runs[0] = (*runs[0][:-1], invalid)
            with pytest.raises(ValueError):
                result('text_preview', dict(info, runs=runs))
    finally:
        editor.close()


def test_untrusted_target_caret_count_and_coordinates(paragraph_pdf):
    from dataclasses import replace
    from ape_pdf_studio.core.workers import rpc_codec

    editor = PDFEditor(paragraph_pdf)
    try:
        target = editor.text_at(0, (60, 90))
        for stops in (target.stops[1:], ((1e10, 0), *target.stops[1:]), ((True, 1), *target.stops[1:])):
            with pytest.raises(ValueError):
                rpc_codec.decode(rpc_codec.encode(replace(target, stops=stops)))
    finally:
        editor.close()


def test_shift_is_reported_and_missing_glyph_fallback_is_local(paragraph_pdf):
    editor = PDFEditor(paragraph_pdf)
    try:
        target = editor.text_at(0, (60, 90))
        info = editor.text_preview(target, target.text.replace('Alpha', 'A'), target.size)
        assert info['fits'] and 'sposta' in info['message']
        paragraph = editor.paragraph_at(0, (60, 90))
        info = editor.text_preview(paragraph, 'ABC日DEF', paragraph.size, 0)
        assert info['fits'] and info['fallback']
        assert [r[0] for r in info['runs']] == ['ABC', '日', 'DEF']
        fonts = [r[4] for r in info['runs']]
        assert fonts[0] == fonts[2] != fonts[1]
    finally:
        editor.close()


def test_opt_in_reflow_keeps_the_unchanged_leading_lines(tmp_path):
    path = tmp_path / 'short-first.pdf'
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=400, height=600)
        page.insert_text((48, 90), 'Importo totale\nper il servizio erogato nel mese\ndi maggio 2026',
                         fontsize=12, fontname='helv', lineheight=1.3)
        pdf.save(path)
    editor = PDFEditor(path)
    try:
        target = editor.paragraph_at(0, (60, 89))
        text = target.text.replace('2026', '2027 con diverse parole in più nella riga finale')
        info = editor.text_preview(target, text, target.size, 0)
        assert info['fits'] and info['lines'] > 3
        assert [run[0] for run in info['runs'][:2]] == ['Importo totale', 'per il servizio erogato nel mese']
    finally:
        editor.close()
