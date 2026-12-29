"""Trusted document broker: file dialogs/saves outside, PDF operations inside AppContainer."""
from __future__ import annotations

from pathlib import Path
from .user_paths import user_path, same_file
import logging
import queue
import subprocess
import threading
import unicodedata
import time
from uuid import uuid4

from .errors import PDFOperationError, PDFPasswordRequired, PDFSecurityError
from .localization import tr
from .security.private_work import PrivateDirectory, check_budget
from .security.policy import copy_checked,check_pdf
from .documents.docx_export import atomic_copy
from .security.sandbox import sandbox_command
from .workers import rpc_codec
from .security.provenance import read_zone


class BrokerEditor:
    def __init__(self,source,password=None):
        self.source=user_path(source)
        self.output_path=self.source
        self._zone=read_zone(self.source)
        if not self.source.is_file() or self.source.suffix.lower()!='.pdf':
            raise PDFOperationError(tr('Seleziona un file PDF esistente.'))
        self._temp=PrivateDirectory()
        self._root=Path(self._temp.name)
        self._original=self._root/'original.pdf'
        self._password=password
        self._process=None
        self._lock=threading.RLock()
        self._state=None
        self._saved_revision=None
        self._closed=False
        self._signatures=set()
        self.recovery_enabled = False
        self._recovery = None
        self.recovery_failed = False
        try:
            copy_checked(self.source,self._original)
            # Preserve the independent 12-second input gate before starting the
            # persistent editor (whose individual operations have a 30s budget).
            check_pdf(self._original,password)
            self._start()
            self._saved_revision=self.path
        except Exception:
            self.close()
            raise

    def _start(self):
        restore=self._state
        if restore:
            # A crash after committing an undo branch can leave old redo files
            # removed before the new state was acknowledged. Keep the selected
            # accepted revision and prune only unavailable history entries.
            selected=restore['revisions'][restore['index']]
            revisions=[]
            for path in restore['revisions']:
                try:
                    self.checked_path(path)
                    if path.is_file():revisions.append(path)
                except FileNotFoundError:pass
            if selected not in revisions:raise PDFOperationError(tr('La revisione selezionata non è disponibile per il recupero.'))
            restore={**restore,'revisions':revisions,'index':revisions.index(selected)}
        command=sandbox_command('rpc',self._root,timeout=3600000,output_limit=0)
        self._process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            cwd=self._root,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self._exchange(dict(method='open',source=self._original,password=self._password,restore=restore),30)

    def _exchange(self,request,timeout=30):
        process=self._process
        started=time.monotonic()
        received=queue.Queue(maxsize=1)
        def receive():
            try:
                received.put((True,rpc_codec.read(process.stdout)))
            except Exception as exc:
                received.put((False,exc))
        thread=threading.Thread(target=receive,daemon=True)
        thread.start()
        deadline=time.monotonic()+timeout
        watchdog=threading.Timer(timeout,lambda:process.kill() if process.poll() is None else None)
        watchdog.daemon=True
        watchdog.start()
        try:
            process.stdin.write(rpc_codec.dumps(request))
            process.stdin.flush()
            valid,response=received.get(timeout=max(.01,deadline-time.monotonic()))
            if not valid:
                raise response
            if not isinstance(response,dict) or type(response.get('ok'))is not bool:
                raise ValueError('Invalid worker envelope')
            if not response['ok']:
                message=response.get('error','PDF operation failed')
                if not isinstance(message,str) or len(message)>4096:
                    raise ValueError('Invalid worker error')
                message=''.join(ch for ch in message if ch in '\n\t' or not unicodedata.category(ch).startswith('C')).replace('<','‹').replace('>','›')
                error={'PDFPasswordRequired':PDFPasswordRequired,'PDFSecurityError':PDFSecurityError}.get(response.get('type'),PDFOperationError)
                raise error(message)
            state=response.get('state')
            if not isinstance(state,dict) or set(state)!= {'revisions','index','encrypted','document_info','security_report'}:
                raise ValueError('Invalid worker state')
            paths=state['revisions']
            if not isinstance(paths,list) or not 1<=len(paths)<=1000 or type(state['index'])is not int or not 0<=state['index']<len(paths):
                raise ValueError('Invalid revision history')
            for path in paths:
                self.checked_path(path)
            if type(state['encrypted'])is not bool:
                raise ValueError('Invalid encryption flag')
            from .documents.document_info import DocumentInfo
            from .security.policy import SecurityReport
            if not isinstance(state['document_info'],DocumentInfo) or not isinstance(state['security_report'],SecurityReport):
                raise ValueError('Invalid document description')
            from .workers.rpc_validation import result
            value=result(request['method'],response.get('value'))
            self._state=state
            return value
        except (PDFOperationError,):
            raise
        except Exception as exc:
            # Preserve the supervisor's exit status before _stop() can kill it.
            # Never log request arguments: they may contain passwords/PDF text.
            exit_code=process.poll()
            if isinstance(exc,EOFError) and exit_code is None:
                try:exit_code=process.wait(timeout=.2)
                except subprocess.TimeoutExpired:pass
            logging.getLogger(__name__).error(
                'PDF worker transport failed: method=%s pid=%s exit_code=%s elapsed=%.3fs budget=%ss error=%s',
                request.get('method'),process.pid,exit_code,time.monotonic()-started,timeout,type(exc).__name__)
            self._stop()
            raise PDFOperationError(tr('Processo PDF interrotto o risposta non valida. La revisione precedente è conservata.')) from exc
        finally:
            watchdog.cancel()

    def checked_path(self,path):
        if not isinstance(path,Path) or not path.is_absolute():
            raise ValueError('Invalid artifact path')
        target=path.resolve()
        if not target.is_relative_to(self._root):
            raise ValueError('Artifact outside document workspace')
        current=path
        while current!=self._root:
            info=current.lstat()
            if current.is_symlink() or getattr(info,'st_file_attributes',0)&0x400:
                raise ValueError('Artifact reparse point')
            current=current.parent
        return target

    def call(self,method,*args):
        with self._lock:
            if self._closed:
                raise PDFOperationError(tr('Documento chiuso.'))
            if self._process is None or self._process.poll() is not None:
                self._stop()
                self._start()
            before = self.path
            result = self._exchange(dict(method=method,args=list(args)))
            if self.recovery_enabled and before != self.path:
                self._checkpoint()
            return result

    def _discard_checkpoint(self):
        if self._recovery:
            self._recovery.close(discard=True)
            self._recovery = None
        self.recovery_failed = False

    def _checkpoint(self):
        from .documents.recovery import RecoveryCopy
        if self.encrypted or not self.dirty:
            self._discard_checkpoint()
            return
        try:
            if self._recovery is None:
                self._recovery = RecoveryCopy()
            self._recovery.update(self)
            self.recovery_failed = False
        except (OSError, ValueError, PDFOperationError):
            self.recovery_failed = True
            logging.getLogger(__name__).warning("Could not save PDF recovery copy")

    def __getattr__(self,name):
        from .workers.rpc_worker import METHODS
        if name in METHODS:
            return lambda *args:self.call(name,*args)
        raise AttributeError(name)

    def preview_text(self, target, text, size, alignment, formatting=None, *, raster=False, cancelled=None):
        args = (target, text, size, alignment, formatting)
        output = self._root / (uuid4().hex + '.rgba') if raster else None
        try:
            with self._lock:
                if cancelled is not None and cancelled.is_set():
                    return None, None
                info = self.call('text_preview', *(args + (output,) if output else args))
                if info['raster'] is None:
                    return info, None
                if output is None:
                    raise PDFOperationError(tr('Anteprima del testo non valida.'))
                from .security.artifacts import read_artifact
                _, width, height = info['raster']
                self.checked_path(output)
                data = read_artifact(output, self._root, width * height * 3)
                if len(data) != width * height * 3:
                    raise PDFOperationError(tr('Anteprima del testo non valida.'))
                return info, data
        finally:
            if output is not None:
                output.unlink(missing_ok=True)

    @property
    def path(self):return self._state['revisions'][self._state['index']]
    @property
    def dirty(self):return self.path!=self._saved_revision
    @property
    def modified_from_original(self):return self._state['index']!=0
    @property
    def can_undo(self):return self._state['index']>0
    @property
    def can_redo(self):return self._state['index']<len(self._state['revisions'])-1
    @property
    def encrypted(self):return self._state['encrypted']
    @property
    def document_info(self):return self._state['document_info']
    @property
    def security_report(self):return self._state['security_report']

    def insert_pdf(self,incoming,after):
        snapshot=self._root/(uuid4().hex+'.pdf')
        try:
            copy_checked(Path(incoming),snapshot)
            zone=read_zone(Path(incoming))
            self._zone=max((z for z in (zone,self._zone) if z is not None),default=None)
            result=self.call('insert_pdf',snapshot,after)
            return result
        finally:snapshot.unlink(missing_ok=True)

    def add_attachment(self, source, revision):
        from .documents.attachments import validate_name, size_error
        from .security.policy import MAX_STREAM_BYTES
        source = user_path(source)
        validate_name(source.name)
        with self._lock:
            if self.encrypted:
                raise PDFOperationError(tr("I PDF protetti sono in sola lettura."))
            if not source.is_file() or source.stat().st_size > MAX_STREAM_BYTES:
                raise size_error()
            check_budget(self._root, self.path.stat().st_size + 2 * MAX_STREAM_BYTES)
            zone = read_zone(source)
            snapshot = self._root / (uuid4().hex + '.attachment')
            try:
                with source.open('rb') as incoming, snapshot.open('xb') as output:
                    while chunk := incoming.read(1024 * 1024):
                        if output.tell() + len(chunk) > MAX_STREAM_BYTES:
                            raise size_error()
                        output.write(chunk)
                self._zone = max((z for z in (zone, self._zone) if z is not None), default=None)
                self.call('add_attachment', snapshot, source.name, revision)
            finally:
                snapshot.unlink(missing_ok=True)

    def extract_attachment(self, index, destination, revision):
        """Publish a verified export without granting the worker access to the chosen folder."""
        import os
        import tempfile
        from .security.artifacts import read_artifact
        from .documents.attachments import blocked_extraction, extraction_suffix
        from .security.provenance import propagate_zone
        from .security.policy import MAX_STREAM_BYTES

        destination = user_path(destination)
        suffix = extraction_suffix(destination.name)
        if not suffix or type(index) is not int or index < 0:
            raise blocked_extraction()
        with self._lock:
            if self.encrypted:
                raise PDFOperationError(tr("I PDF protetti sono in sola lettura."))
            if revision != self.path:
                raise PDFOperationError(tr("Il documento è cambiato. Riapri la gestione degli allegati."))
            if (destination.is_relative_to(self._root) or os.path.lexists(destination)
                    or any(same_file(destination, path) for path in (self.source, self.output_path))):
                raise PDFOperationError(tr("Scegli un nome di file nuovo per l’allegato."))
            artifact = self._root / (uuid4().hex + ".extracted")
            temporary = None
            try:
                check_budget(self._root, MAX_STREAM_BYTES)
                size = self.call("extract_attachment", index, artifact, revision, suffix)
                data = read_artifact(artifact, self._root, size)
                if len(data) != size:
                    raise blocked_extraction()
                with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".ape_", suffix=".tmp",
                                                 delete=False) as output:
                    temporary = Path(output.name)
                    output.write(data)
                    output.flush()
                    os.fsync(output.fileno())
                propagate_zone(temporary, zone=max(3, self._zone or 0))
                # Both operations fail if a file appeared since the save dialog.
                if os.name == "nt":
                    os.rename(temporary, destination)
                else:
                    os.link(temporary, destination)
                return destination
            except FileExistsError as exc:
                raise PDFOperationError(tr("Scegli un nome di file nuovo per l’allegato.")) from exc
            except OSError as exc:
                raise PDFOperationError(tr("Impossibile salvare l’allegato nella cartella scelta.")) from exc
            finally:
                artifact.unlink(missing_ok=True)
                if temporary is not None:
                    temporary.unlink(missing_ok=True)

    def insert_pages(self, source, pages, position, revision):
        with self._lock:
            snapshot = self._root / (uuid4().hex + '.pdf')
            try:
                if isinstance(source, BrokerEditor):
                    zone = source._zone
                    source = source.path
                else:
                    source = user_path(source)
                    zone = read_zone(source)
                copy_checked(source, snapshot)
                self._zone = max((z for z in (zone, self._zone) if z is not None), default=None)
                self.call('insert_pages', snapshot, pages, position, revision)
            finally:
                snapshot.unlink(missing_ok=True)

    @staticmethod
    def _copy_image(source, snapshot):
        from .editing.image_signature import MAX_IMAGE_BYTES
        source=user_path(source)
        if not source.is_file() or source.suffix.lower() not in ('.png','.jpg','.jpeg'):
            raise PDFOperationError(tr('Scegli un\'immagine PNG oppure JPEG.'))
        # Bounded copy only. All image parsing happens inside AppContainer.
        with source.open('rb') as incoming, snapshot.open('xb') as output:
            remaining=MAX_IMAGE_BYTES+1
            while remaining:
                chunk=incoming.read(min(1024*1024,remaining))
                if not chunk:break
                output.write(chunk)
                remaining-=len(chunk)
            if not 0<output.tell()<=MAX_IMAGE_BYTES:
                raise PDFOperationError(tr('Immagine firma non valida. Usa un PNG o JPEG fino a 16 MiB e 16 megapixel.'))
        return read_zone(source)

    @staticmethod
    def create_from_images(sources, destination):
        from .security.private_work import work_root
        from .editing.image_signature import MAX_IMAGE_BYTES
        destination = user_path(destination)
        if (not 1 <= len(sources) <= 100 or destination.suffix.lower() != '.pdf'
                or destination.resolve().is_relative_to(work_root())
                or any(same_file(destination, user_path(src)) for src in sources)):
            raise PDFOperationError(tr("Seleziona da 1 a 100 immagini e una destinazione PDF valida."))
        with PrivateDirectory() as work:
            root = Path(work)
            total = 0
            zones = []
            for i, source in enumerate(sources):
                check_budget(root, MAX_IMAGE_BYTES)
                snapshot = root / f"{i}.image"
                zones.append(BrokerEditor._copy_image(source, snapshot))
                total += snapshot.stat().st_size
                if total > 128*1024*1024:
                    raise PDFOperationError(tr("Le immagini superano il limite complessivo di 128 MiB."))
            check_budget(root, 256*1024*1024)
            try:
                result = subprocess.run(sandbox_command('rpc', work, timeout=30000, output_limit=1024),
                    cwd=root, input=rpc_codec.dumps(dict(method='images_pdf', count=len(sources))),
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=32,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            except subprocess.TimeoutExpired as exc:
                raise PDFOperationError(tr("Creazione PDF non riuscita.")) from exc
            if result.returncode:
                raise PDFOperationError(tr("Creazione PDF non riuscita."))
            check_budget(root)
            output = root / 'images.pdf'
            check_pdf(output)
            atomic_copy(output, destination, artifact_root=root,
                        zone=max((z for z in zones if z is not None), default=None))
            return destination

    def edit_picture(self, page, index, rect, angle, source, revision):
        with self._lock:
            asset = self.prepare_signature(source)['asset'] if source else None
            try:
                self.call('edit_picture', page, index, rect, angle, asset, revision)
            finally:
                self.release_signature(asset)

    def prepare_signature(self, source):
        return self._prepare_artwork(source, None)

    def prepare_stamp(self, text, rgb):
        return self._prepare_artwork(None, (text, rgb))

    def _prepare_artwork(self, source, stamp):
        from .editing.image_signature import MAX_IMAGE_BYTES
        from .security.artifacts import read_artifact
        from .localization import tr
        token=uuid4().hex
        snapshot=self._root/(token+'.image')
        asset=self._root/(token+'.signature.pdf')
        raster=self._root/(token+'.rgba')
        with self._lock:
            try:
                check_budget(self._root,3*MAX_IMAGE_BYTES)
                if stamp is None:
                    zone = self._copy_image(source, snapshot)
                    self._zone = max((z for z in (zone, self._zone) if z is not None), default=None)
                    info = self.call('prepare_signature', snapshot, asset, raster)
                else:
                    info = self.call('prepare_stamp', *stamp, asset, raster)
                self.checked_path(asset)
                self.checked_path(raster)
                count=info['width']*info['height']*4
                pixels=read_artifact(raster,self._root,count)
                if len(pixels)!=count:raise ValueError('Invalid signature raster length')
                check_budget(self._root)
                self._signatures.add(asset)
                return dict(info,asset=asset,pixels=pixels)
            except Exception:
                asset.unlink(missing_ok=True)
                raise
            finally:
                snapshot.unlink(missing_ok=True)
                raster.unlink(missing_ok=True)

    def release_signature(self, asset):
        with self._lock:
            if asset in self._signatures:
                self._signatures.remove(asset)
                asset.unlink(missing_ok=True)

    def insert_signature(self, page, asset, rect, revision):
        from .localization import tr
        with self._lock:
            if asset not in self._signatures:
                raise PDFOperationError(tr('Posizione della firma non valida.'))
            self.checked_path(asset)
            return self.call('insert_signature',page,asset,rect,revision)

    def validate_form_design(self,proposals,deleted):
        return self.call('validate_form_design',proposals,deleted)

    def search_ocr_copy(self, result, revision):
        snapshot = self._root / (uuid4().hex + '.pdf')
        try:
            copy_checked(Path(result), snapshot)
            self.call('validate_ocr', snapshot, revision)
            return snapshot
        except Exception:
            snapshot.unlink(missing_ok=True)
            raise

    def apply_ocr(self,result,revision):
        snapshot=self._root/(uuid4().hex+'.pdf')
        try:
            copy_checked(Path(result),snapshot)
            return self.call('apply_ocr',snapshot,revision)
        finally:snapshot.unlink(missing_ok=True)

    def extract(self,pages,destination):
        destination=user_path(destination)
        if any(same_file(destination,path) for path in [self.source,self.output_path,*self._state['revisions']]):
            raise PDFOperationError(tr('Scegli un altro nome per la copia estratta.'))
        artifact=self._root/(uuid4().hex+'.pdf')
        try:
            self.call('extract',pages,artifact)
            self.checked_path(artifact)
            atomic_copy(artifact,destination,artifact_root=self._root,zone=self._zone)
            return destination
        finally:artifact.unlink(missing_ok=True)

    def _save_destination(self,destination):
        if self.encrypted:
            raise PDFOperationError(tr('I PDF protetti non possono essere risalvati con questa versione.'))
        destination=user_path(destination)
        if destination.suffix.lower()!='.pdf' or not destination.parent.is_dir() or destination.resolve().is_relative_to(self._root):
            raise PDFOperationError(tr('Scegli un file PDF esterno alla cartella di lavoro.'))
        return destination

    def save_repaired_metadata_copy(self, destination):
        with self._lock:
            destination = self._save_destination(destination)
            if any(same_file(destination, path) for path in (self.source, self.output_path)):
                raise PDFOperationError(tr("Scegli un altro nome per la copia riparata."))
            artifact = self._root / (uuid4().hex + '.pdf')
            try:
                self.call('write_repaired_metadata_copy', artifact)
                self.checked_path(artifact)
                check_budget(self._root)
                atomic_copy(artifact, destination, artifact_root=self._root, zone=self._zone)
                return destination
            finally:
                artifact.unlink(missing_ok=True)

    def save_as(self,destination):
        destination=self._save_destination(destination)
        self.checked_path(self.path)
        check_budget(self._root)
        atomic_copy(self.path,destination,artifact_root=self._root,zone=self._zone)
        self.output_path=destination
        self._saved_revision=self.path
        self._discard_checkpoint()
        return destination

    def split(self,groups,directory,*,progress=None,cancelled=None):
        """Export the accepted revision into a new directory via sandboxed extract.

        Only broker-generated names are published. No existing file is replaced;
        cancellation/failure removes just the files created by this operation.
        """
        from .documents.pdf_split import validate_groups,part_name
        from .localization import tr
        directory=user_path(directory)
        if not directory.is_dir() or directory.resolve().is_relative_to(self._root):
            raise PDFOperationError(tr('Scegli una cartella di destinazione esistente.'))
        with self._lock:
            if self.encrypted:
                raise PDFOperationError(tr('I PDF protetti sono in sola lettura.'))
            groups=validate_groups(groups,self.metadata().page_count)
            if cancelled and cancelled():return []
            # Fixed folder and filenames avoid long, reserved or hostile source names.
            folder=directory/'PDF_split'
            suffix=1
            while True:
                try:
                    folder.mkdir()
                    break
                except FileExistsError:
                    suffix+=1
                    folder=directory/f'PDF_split_{suffix}'
            outputs=[]
            complete=False
            try:
                for index,pages in enumerate(groups,1):
                    if cancelled and cancelled():return []
                    output=folder/part_name(index)
                    # Track even a failed publication so cleanup is complete.
                    outputs.append(output)
                    self.extract(pages,output)
                    if progress:progress(index)
                if cancelled and cancelled():return []
                complete=True
                return outputs
            except OSError as exc:
                raise PDFOperationError(tr('Salvataggio non riuscito: {0}',exc)) from exc
            finally:
                if not complete:
                    for output in outputs:
                        output.unlink(missing_ok=True)
                    folder.rmdir()

    def _stop(self,graceful=False):
        process,self._process=self._process,None
        if process:
            if graceful and self._lock.acquire(blocking=False):
                try:
                    if process.stdin:
                        process.stdin.close()
                    process.wait(timeout=1)
                except (OSError,subprocess.TimeoutExpired):pass
                finally:self._lock.release()
            if process.poll() is None:
                process.kill()
            try:process.wait(timeout=3)
            except subprocess.TimeoutExpired:pass
            for stream in (process.stdin,process.stdout):
                if stream:
                    try:stream.close()
                    except OSError:pass

    def close(self, *, defer_cleanup=False):
        if self._closed:
            return
        self._closed=True
        self._stop(graceful=True)
        self._discard_checkpoint()
        self._password=None
        if defer_cleanup:
            self._temp.cleanup_in_background()
        else:
            self._temp.cleanup()
