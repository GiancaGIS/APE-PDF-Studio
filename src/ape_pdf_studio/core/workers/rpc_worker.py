"""Single-document editor worker. All original PDF parsing stays in this process."""
from __future__ import annotations

import os
from pathlib import Path
import sys

if not getattr(sys,'frozen',False):
    sys.path.insert(0,str(Path(__file__).resolve().parents[3]))

from ape_pdf_studio.core.workers import rpc_codec

METHODS = frozenset(('prepare_signature','insert_signature','insert_blank','add_watermark','ink','update_ink','metadata','signature_certificates','update_metadata','interactions','fill_form','rotate','create_form_fields',
    'form_design','update_form_fields','delete','move','insert_pdf','add_note','notes','update_note','move_note',
    'attachments','add_attachment','remove_attachment','extract_attachment',
    'prepare_stamp','organize_pages','insert_pages','update_bookmarks','number_pages','pictures','edit_picture',
    'add_text_markup','add_measurements','highlight_search','validate_ocr','extract','write_repaired_metadata_copy','text_at','text_boxes','replace_text','paragraph_at','paragraph_boxes',
    'paragraph_info','text_preview','replace_paragraph','new_paragraph_at','delete_text','apply_ocr','undo','redo'))


def checked_path(path,root):
    path=Path(path).resolve()
    if not path.is_relative_to(root):
        raise ValueError('Path outside the document workspace')
    current=path
    while current!=root:
        if current.exists() and (current.is_symlink() or getattr(current.lstat(),'st_file_attributes',0)&0x400):
            raise ValueError('Reparse point in document workspace')
        current=current.parent
    return path


def state(editor):
    return dict(revisions=list(editor._revisions), index=editor._index,
        encrypted=editor.encrypted, document_info=editor.document_info, security_report=editor.security_report)


def main():
    from ape_pdf_studio.core.workers.security_worker import require_memory_limit
    require_memory_limit(renderer=True)
    from ape_pdf_studio.core.editor import PDFEditor
    from ape_pdf_studio.core.security.sandbox import in_appcontainer
    if os.name=='nt' and not in_appcontainer():
        return 2
    root=Path.cwd().resolve()
    editor=None
    qt=None
    try:
        while True:
            try:
                request=rpc_codec.read(sys.stdin.buffer)
            except EOFError:
                return 0
            try:
                if not isinstance(request,dict) or not isinstance(request.get('method'),str):
                    raise ValueError('Invalid worker request')
                method=request['method']
                if method=='images_pdf' and editor is None:
                    from ape_pdf_studio.core.editing.picture_tools import images_pdf
                    try:
                        images_pdf(root, request['count'])
                    except Exception:
                        return 1
                    return 0
                if method=='open':
                    if editor is not None:
                        raise ValueError('Document already open')
                    source=checked_path(request['source'],root)
                    # On Unix there is no AppContainer to redirect the default
                    # workspace. Keep revisions inside the broker's lease.
                    editor=PDFEditor(source,request.get('password'),workspace=root if os.name!='nt' else None)
                    restore=request.get('restore')
                    if restore:
                        revisions=[checked_path(p,root) for p in restore['revisions']]
                        index=restore['index']
                        if not revisions or len(revisions)>1000 or type(index)is not int or not 0<=index<len(revisions):
                            raise ValueError('Invalid revision history')
                        from ape_pdf_studio.core.security.policy import check_pdf
                        editor.security_report=check_pdf(revisions[index],request.get('password'))
                        editor._revisions=revisions
                        editor._index=index
                    result=None
                elif editor is None:
                    raise ValueError('No open document')
                elif method in METHODS:
                    args=request.get('args',[])
                    if not isinstance(args,list) or len(args)>8:
                        raise ValueError('Invalid method arguments')
                    lengths = {'prepare_stamp':4, 'organize_pages':4, 'insert_pages':4, 'move_note':4,
                               'update_bookmarks':2, 'number_pages':5, 'pictures':1, 'edit_picture':6}
                    if method in lengths and len(args)!=lengths[method]:
                        raise ValueError('Invalid edit request')
                    if method in ('validate_ocr','apply_ocr') and (len(args)!=2 or not isinstance(args[0],Path)
                            or args[0].parent!=root or args[0].suffix!='.pdf' or not isinstance(args[1],Path)):
                        raise ValueError('Invalid OCR snapshot')
                    if method in ('highlight_search','add_measurements') and (len(args)!=2 or not isinstance(args[1],Path)):
                        raise ValueError('Invalid annotation request')
                    if method == 'insert_pages' and (not isinstance(args[0],Path)
                            or args[0].parent!=root or args[0].suffix!='.pdf'):
                        raise ValueError('Invalid import snapshot')
                    if method == 'prepare_stamp' and any(
                            not isinstance(path,Path) or path.parent!=root or not path.name.endswith(suffix)
                            for path,suffix in zip(args[2:],('.signature.pdf','.rgba'))):
                        raise ValueError('Invalid stamp paths')
                    if method == 'edit_picture' and args[4] is not None and (
                            not isinstance(args[4],Path) or args[4].parent!=root or not args[4].name.endswith('.signature.pdf')):
                        raise ValueError('Invalid image asset')
                    if method == 'attachments' and args:
                        raise ValueError('Invalid attachment list request')
                    if method == 'extract_attachment' and (
                        len(args)!=4 or type(args[0]) is not int or not 0<=args[0]<1000
                        or not isinstance(args[1],Path) or args[1].parent!=root
                        or args[1].suffix!='.extracted' or not isinstance(args[2],Path)
                        or type(args[3]) is not str or len(args[3])>5
                    ):
                        raise ValueError('Invalid attachment export')
                    if method == 'add_attachment' and (
                        len(args)!=3 or not isinstance(args[0],Path) or args[0].parent!=root
                        or args[0].suffix!='.attachment' or not isinstance(args[2],Path)
                        or type(args[1]) is not str or len(args[1])>255
                    ):
                        raise ValueError('Invalid attachment snapshot')
                    if method == 'remove_attachment' and (
                        len(args)!=2 or type(args[0]) is not int or not isinstance(args[1],Path)
                    ):
                        raise ValueError('Invalid attachment selection')
                    if method == 'prepare_signature' and (len(args)!=3 or any(not isinstance(arg,Path) for arg in args)):
                        raise ValueError('Invalid signature artifact paths')
                    if method == 'insert_signature' and (len(args)!=4 or not isinstance(args[1],Path)):
                        raise ValueError('Invalid signature asset path')
                    if method == 'write_repaired_metadata_copy' and (
                        len(args)!=1 or not isinstance(args[0],Path) or args[0].parent!=root or args[0].suffix!='.pdf'
                    ):
                        raise ValueError('Invalid repaired PDF artifact path')
                    if method == 'text_preview' and (len(args) not in (4,5,6)
                            or len(args)==6 and (not isinstance(args[5],Path)
                                or args[5].parent!=root or args[5].suffix!='.rgba')):
                        raise ValueError('Invalid text preview artifact path')
                    for arg in args:
                        if isinstance(arg,Path):
                            checked_path(arg,root)
                    result=getattr(editor,method)(*args)
                elif method=='validate_form_design':
                    from ape_pdf_studio.core.forms.form_edit import validate_design
                    with editor._reader() as reader:
                        result=validate_design(reader,*request['args'])
                elif method=='font_details':
                    from ape_pdf_studio.core.editing.text_edit import font_details
                    result=font_details(editor.path,*request['args'])
                elif method.startswith('qt_') or method=='print_source':
                    if qt is None:
                        from ape_pdf_studio.core.workers.qt_worker_document import Documents
                        qt=Documents(editor,root)
                    result=qt.call(method,request.get('args',[]))
                else:
                    raise ValueError('Unknown document operation')
                response={'ok':True,'value':result,'state':state(editor)}
            except Exception as exc:
                response={'ok':False,'error':str(exc)[:4096],'type':type(exc).__name__}
            sys.stdout.buffer.write(rpc_codec.dumps(response))
            sys.stdout.buffer.flush()
    finally:
        if qt is not None:
            qt.close()
        if editor is not None:
            editor.close()


if __name__=='__main__':
    raise SystemExit(main())
