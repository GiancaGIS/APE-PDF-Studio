<div align="center">
  <img src="src/ape_pdf_studio/assets/app-icon.png" alt="APE PDF Studio icon" width="88" height="88" />
  <h1>APE PDF Studio</h1>

  <p>A desktop PDF reader and editor with local OCR, flexible exports, and explicit saving.</p>
  <p>
    <a href="#quick-start">Quick start</a> &nbsp;·&nbsp;
    <a href="#features">Features</a> &nbsp;·&nbsp;
    <a href="#ocr">OCR</a> &nbsp;·&nbsp;
    <a href="#windows-installer">Windows installer</a> &nbsp;·&nbsp;
    <a href="#keyboard-shortcuts">Shortcuts</a>
  </p>
</div>

![APE PDF Studio: Read. Edit. Make it searchable. Local processing, four interface and OCR languages.](docs/assets/readme-hero.svg)

<p align="center">
  <strong>Windows desktop</strong> &nbsp; / &nbsp;
  <strong>Python 3.14+</strong> &nbsp; / &nbsp;
  <strong>4 interface languages</strong> &nbsp; / &nbsp;
  <strong>Local OCR</strong>
</p>

---

## Features

| A workspace for… | What you can do |
| --- | --- |
| **Reading** | Open multiple PDFs in tabs, navigate with thumbnails and bookmarks, search the whole document, and select or copy text. |
| **Editing** | Rotate, reorder, insert, delete, and extract pages; split PDFs by page, every N pages, or custom ranges; add notes, highlights, and underlines; replace supported existing text spans. |
| **PDF forms** | Fill static AcroForm text, checkboxes, radio groups and choices; save editable fields and undo or redo changes. |
| **Searchable scans** | Recognize Italian, English, Spanish or French with local OCR and an invisible text layer. |
| **Exporting** | Export a compressed PDF with adjustable image quality, save pages as PNG/JPEG or convert the complete PDF to an editable Word document. |
| **Printing** | Preview paper size, scaling, margins, copies, and duplex options, or create a print-ready PDF copy. |
| **Making it yours** | Choose a color theme and an Italian, Spanish, English, or French interface. |

APE PDF Studio uses **PySide6** for the interface, **MuPDF / Qt SVG** for vector rendering, **QtPdf** for search, selection, and compatibility rendering, and **pypdf** for document edits, revisions, and saving.


![APE PDF Studio with three PDF tabs, page thumbnails and the current editing toolbar](images/main_window.png)

![Dark appearance with the same PDF tabs and page thumbnails](images/main_window_2.png)

<details>
<summary>Toolbar and menus</summary>

The menu bar groups commands under **File**, **Edit**, **View**, **Pages**, **Annotate**, **Forms**, **Tools** and **Help**.
The toolbar appears when you open a document. In a narrow window, **Open** and **Edit text** keep their icons and tooltips.
Use the arrow keys to move around each tool grid, **Enter** to run a command and **Esc** to close the grid.

![Current toolbar and document tabs](images/main_tools.png)

| Annotate | Pages | Tools |
| --- | --- | --- |
| ![Text selection, drawing, notes and stamps](images/menu_1.png) | ![Page organization, rotation, extraction and splitting](images/menu_2.png) | ![OCR, images, forms, signature and document tools](images/menu_3.png) |

</details>

## Quick start

Running from source requires **Python 3.14 or later**. If your virtual environment
uses an older interpreter, recreate it with a supported version before installing
dependencies. The standalone packages include their own Python runtime.

### Windows

Run the helper from the project folder:

```powershell
.\run_windows.bat
```

It prepares `.venv-build`, the corrected MuPDF build and the native Windows sandbox, then starts the app. The BAT reuses a dedicated launcher in `build/windows/sandbox-run` when the source files, build script and binary hashes match. Tests and packaging use `build/windows/sandbox` independently. Source builds require **CPython 3.14.11 x64, Visual Studio C++ Build Tools and Windows SDK**. The standalone installer includes the required runtime. For manual setup:

```powershell
py -3.14 -m venv .venv-build
.\build_tools\windows\build_patched_mupdf.ps1 -PythonExe .\.venv-build\Scripts\python.exe
.\.venv-build\Scripts\python.exe -m pip install --find-links .dev-deps/patched-wheels -r requirements-release.txt -e ".[dev]"
.\build_tools\windows\build_windows_sandbox.ps1
.\.venv-build\Scripts\python.exe build_tools/windows/prepare_sandbox_runtime.py
.\.venv-build\Scripts\python.exe -m ape_pdf_studio
```

Once installed in your active Python environment, launch with `ape-pdf-studio` or `python -m ape_pdf_studio`. You can also pass a PDF directly:

```powershell
python -m ape_pdf_studio examples/sample_document.pdf
```

### macOS / Linux

Install Python 3.14 or later with `venv` and a C/C++ toolchain. The helper uses
`python3.14` when available and otherwise uses `python3` to create `.venv`.

```bash
bash run_linux.sh
```

The helper builds the reviewed MuPDF runtime if needed. For a manually created virtual environment, run `bash build_tools/common/prepare_unix.sh .venv/bin/python --runtime-only` before starting `.venv/bin/python -m ape_pdf_studio`. Windows is the verified platform. macOS/Linux behavior and platform-specific resource limits need testing on the target system.

For a Linux `.deb`, AppImage and portable archive or a macOS `.pkg` and app ZIP, follow the
[native build guide](docs/distribution/README.md), which also covers Linux
packaging from Windows through WSL.

### First steps

1. Open one or more PDFs, or drag them into the window.
2. Use **Pages**, **Outline**, and **Search** in the sidebar to navigate.
3. Press **Ctrl+F** to search from the current page or start with the selected text. Drag the magnifying glass to move the floating bar. Use **Enter** or **F3** to move forward, **Shift+Enter** or **Shift+F3** to go back, and **Esc** to close the bar.
4. Drag over text or double-click a word to select it. With the PDF focused, **Ctrl+A** selects the current page's text and **Esc** clears the selection.
5. Right-click for **Copy text**, **Highlight**, or **Underline**, also available in the **Annotate** toolbar grid.
6. Use **Save as** to write your edits. **Save** asks for a destination on the first export, then updates that working copy.

**Ctrl+Alt+F** opens search options. Choose the current page, a range, the entire document or all open PDFs. Refine matches by case, whole words, accents, spacing and end-of-line hyphenation. Enable multiple terms to find any of up to 12 alternatives separated by a semicolon. Notes, bookmarks and form values are optional. The sidebar lists excerpts by page in the active document. Results appear in batches. A partial or interrupted search can be repeated with a narrower scope.

For scans, the OCR button offers local recognition on a temporary copy. Closing search or changing the PDF revision discards the copy. Use the regular [OCR](#ocr) command to make recognized text selectable and save it. After search completes, the options menu can extract matching pages from the current PDF or add highlights to text matches with confirmation. **Ctrl+Z** undoes the highlights together.

Opening PDFs from File Explorer, **Open with**, or command-line file arguments reuses the application's existing window for the current user/session. Each new document opens in a tab; reopening the same file selects its existing tab and retains unsaved edits. Launching the app without a file brings the existing window forward. Requests received during document loading or a modal dialog wait their turn, and opening several files together does not create additional application windows. The local channel accepts only bounded lists of absolute PDF paths; documents still pass through the usual security checks and sandbox. The CLI and private PDF workers remain separate processes.

## Appearance and language

The interface starts in **Italian**. To switch to English on first launch, open **Strumenti → Preferenze…**, choose **English**, and click **Applica** or **OK**. Restart the program to apply the language.

With English selected, use **Tools → Preferences…** or **Ctrl+,** to choose **Italiano**, **Español**, **English**, or **Français**. The preference is saved for the current user and takes effect at the next start. **Cancel** discards a selection that has not been applied.

Menus, dialogs, messages, and progress text follow the selected language. PDF text, notes, and metadata keep their contents. Interface and OCR support the same four languages: Italian, English, Spanish and French. OCR recognition language is selected independently of the interface language. The translations are included in the application and installer and work offline.

Color themes apply immediately. Choose blue, teal, sage green, graphite gray, or violet; preview a theme before applying it, or reset to the default blue.

## Checking for updates

Use **Help → Check for updates…** (**Aiuto → Verifica aggiornamenti…** in Italian). The app queries the [official GitHub latest-release API](https://docs.github.com/en/rest/releases/releases#get-the-latest-release) for `GiancaGIS/APE-PDF-Studio`, compares stable `major.minor.patch` versions numerically, and offers a button to open a newer release in your browser.

At every application launch, a background check starts after the window opens. When a newer stable version is available, a toast shows its version and a button to open the GitHub release. The toast stays for 15 seconds, pauses while hovered, and can be dismissed. It appears again on subsequent launches until the application is updated. Startup checks stay silent when there is no update or the request fails; the Help dialog provides detailed results and a manual retry.

Installed Windows copies can opt in to **Offer automatic update installation** in **Settings**. The app checks the installer size and SHA-256 against the GitHub release and requires a valid Authenticode signature from the same certificate as the running app. After you confirm, the app goes through its usual save and close prompts. Once the app has exited, setup installs the update in the current installation scope and Windows can ask for administrator approval. Use the GitHub release page for unsigned builds, certificate changes and other platforms.

Checks run asynchronously, with a 12-second deadline and a 1 MiB response limit. Startup and manual checks share the same client and do not duplicate an in-flight request. They use HTTPS with certificate validation, reject redirects, and send no PDF contents, paths, passwords, or GitHub tokens. GitHub receives the normal network request, including your IP address and the application's version in its User-Agent. A missing public release, request limit, invalid response, or connection failure is reported separately from an up-to-date result in the Help dialog. Drafts and prereleases are excluded. Tags must use `1.2.3` or `v1.2.3`, optionally with SemVer build metadata; publishing a Git tag alone does not create a release.

## Windows installer

The standalone installer includes Python, Qt, and the application dependencies. The destination PC does **not** need a Python installation.

On the build machine, install the **Python x64 version pinned in requirements-release.txt**, **Inno Setup 7.1.1+**, and **Visual Studio / Build Tools** with **Desktop development with C++** and a **Windows SDK**, then run:

```powershell
.\build_tools\windows\build_installer.bat
```

Build tools follow the OpenScan Studio layout under `build_tools/`. The BAT
prepares/checks `.venv-build`, preserves its exit code and records progress in
`build/windows-build.log`. Use `-PrepareOnly` for environment preparation,
`-BundleOnly` for the standalone folder, or
`.\.venv-build\Scripts\python.exe scripts/build.py --help` for options. The
older `scripts/build_installer.bat` command remains a compatibility forwarder.
See the [build and distribution guide](docs/distribution/README.md).

| Installation mode | Permissions | Default folder |
| --- | --- | --- |
| **Current user** | No administrator rights required | `%LOCALAPPDATA%\Programs\APE PDF Studio` |
| **All users** | Administrator elevation required | `%ProgramFiles%\APE PDF Studio` |

Both modes show the license and let you choose an installation folder. The wizard creates a Start menu shortcut and optionally a desktop shortcut.

Select **Associate PDF files with APE PDF Studio** to register the application in **Open with** and **Default apps**, either for the current user or for all users. At the end of setup, you can open Windows Settings to confirm APE PDF Studio as your default PDF application. Windows 10 opens the general Default apps page; updated Windows 11 opens the application's page. The existing PDF default stays in place until you make that choice. Uninstall removes APE's registration without deleting other PDF applications' associations.

The installer also offers two independent, optional integrations for **Windows x64**:

- **PDF thumbnails:** the first page appears in File Explorer's thumbnail views.
- **PDF preview pane:** preview the document and browse pages with the arrow buttons, arrow/Page Up/Page Down keys, Home/End, or mouse wheel. The page fits the pane when it is resized.

These options work independently of the default PDF reader. Selecting them replaces the PDF providers in the selected installation scope; uninstall restores the previous registrations if APE still owns those slots. Providers selected by other applications after APE are preserved. No Explorer display preferences are changed: enable thumbnail views and the preview pane (**Alt+P**) in File Explorer if needed. Close and reopen Explorer after installation; a restart may be required if Windows has the DLL loaded during an update or uninstall.

Rendering uses an isolated helper with a 15-second deadline and a 768 MiB memory limit. Password-protected, malformed, oversized, or policy-blocked PDFs fall back to an icon or an unavailable-preview message. The preview does not run PDF actions or open links. The native shell handlers are x64 only and are not installed on Windows ARM64.

Build output:

```text
dist/APEPDFStudio/                         Application, worker and shell DLL
dist/installer/APEPDFStudio-<version>-Setup-x64.exe
build/windows/smoke-report.json            Compiled application checks
```

Distribute the complete standalone folder, including `APEPDFStudio.exe`, `APEPDFWorker.exe`, `ape-pdf-cli.exe`, `APEPDFShell.dll`, `_internal/`, `licenses/` and the legal documents. Provide the matching source archives with it. The installer targets Windows x64, Windows 10 1809 or later. See the [full Windows installer guide (Italian)](docs/windows-installer.md) for build options, custom licenses, silent installation, and release checks.

The application icon is included in the window, executables, installer, and shortcuts. Its editable source is [`app-icon.svg`](src/ape_pdf_studio/assets/app-icon.svg). After changing it, regenerate the PNG and ICO before building:

```powershell
.\.venv-build\Scripts\python.exe .\build_tools\branding\generate_app_icon.py
```

## Page organization and editing

- **Pages → Organize pages** shows a thumbnail grid. Select ranges with Shift or individual pages with Ctrl. Drag a page or selection onto the left half of a thumbnail to place it before that page, or onto the right half to place it after. A line marks the insertion point. Press Esc to cancel the drag.
- Rotate, duplicate, delete or extract the selection, drop a PDF into the grid, or copy or move pages to the end of another editable tab. Each affected document has its own undo history. Save both documents after a move.
- **Pages → Number pages** adds a starting number, optionally followed by the last number, in one of six header or footer positions. The numbers are static page content. Apply them after organizing the pages.
- **Pages → Manage bookmarks** adds, renames, nests, reorders or removes entries. Saving the outline recreates page destinations at the top of each page and discards custom zoom and styles.
- **File → Create PDF from images** takes up to 100 PNG or JPEG files. Drag them into order before saving. Each image fits one portrait or landscape A4 page. Limits are 16 MiB and 16 megapixels per image, 128 MiB and 64 megapixels overall.
- **Edit → Insert image** places an image on the document. Drag to reposition, resize with the bottom right corner and confirm. **Edit image** selects an individual image on the current page for movement, resizing, rotation, replacement or removal. It supports direct raster image objects. Inline images, vector artwork and images nested in PDF forms are outside this tool's scope. Clipping in the original PDF can affect the result. Removing an image is not secure redaction.
- **Annotate → Insert stamp** offers six presets, custom text, color, today's date or a PNG/JPEG stamp. A transparent PNG retains its transparency. Stamps become static page content when confirmed.
- Click the page number, enter a destination, and press **Enter**. Leaving the field also confirms it; **Esc** cancels the typed value.
- Rotate pages by ±90° from **Pages → Current page** or the thumbnail context menu.
- Delete a page with confirmation while keeping at least one page in the document.
- Move a page up or down one position from **Pages → Current page**.
- Insert another PDF after the current page.
- Add a note with **Ctrl+M** and click the page to place it. Click its yellow marker to open the note or drag it to reposition it on the same page. **Esc** cancels a drag. **Ctrl+Z** undoes a completed move. Locked notes and notes in read-only documents stay in place.
- Highlight or underline selected text.
- **Edit text** starts in **Correction** mode for small changes such as fixing a date or an amount. Switch to **Paragraph** to wrap text within its column. Font substitution can change the appearance. Scans require OCR.
- Extract ranges such as `1,3-5`.
- Export the current page as an image from **File → Export** or its thumbnail context menu.
- Undo and redo page edits and annotations.

## Measuring a PDF

Choose **Tools → Measure** or press **Ctrl+Shift+M**. At 1:1, the ruler uses the physical dimensions of the cropped PDF page, including its rotation and user unit. For example, half the width of a portrait A4 page is 10.5 cm. Zooming in helps place the endpoints more precisely. A paper print matches these dimensions when printed at actual size, without fit-to-page scaling.

- Drag or click two points for **Distance** or **Rectangle**. Hold **Shift** to constrain the direction or draw a square. Use the 3× magnifier to position the pointer.
- Click successive vertices for an open **Path length**, a closed **Perimeter** or an **Area**. Double-click or press **Enter** to finish. **Backspace** removes the last vertex and **Esc** cancels the current drawing.
- For **Angle**, click three points with the vertex second.
- Select millimetres, centimetres, metres or inches. Choose a scale preset or set a custom factor. **Calibrate** lets you mark a known length and enter its real value in the selected unit. The scale updates temporary measurements on that page only. A 5 cm line at 1:100 represents 5 m. Scans may be stretched or skewed, so verify a second known distance before relying on a calibration.

Use the temporary measurements list to revisit a result. **Ctrl+C** copies the selected value and **Delete** removes it. Closing the tool hides temporary results. Changing the document revision or closing the PDF clears them. To retain measurements, confirm **Add measurements to PDF** and save the document. This adds printable stamp annotations with fixed labels. **Ctrl+Z** undoes the batch. Read-only documents support temporary measurements only.

## OCR

Open a scanned PDF and choose **Tools → Recognize text (OCR)…**.

| Option | Choices |
| --- | --- |
| **Recognition language** | Italian, English, Spanish or French; Italian and English (default), Spanish and English, or French and English |
| **Pages** | All pages, current page, or a range such as `1,3-5` |
| **Resolution** | 300 dpi for quality; 150 dpi for speed |

OCR adds an **invisible, searchable, selectable, and copyable text layer**. It keeps the original page image, dimensions, rotations, crop boxes, notes, links, attachments, bookmarks, and metadata. Pages already containing text are skipped, including pages that also contain a scan; existing OCR is not overwritten.

Recognition runs locally with PyMuPDF's integrated OCR engine. On first use, **Download missing language data on first use** downloads up to **7 MB** of models from the official [Tesseract tessdata_fast project](https://github.com/tesseract-ocr/tessdata_fast/tree/4.1.0), verifies their SHA-256 hashes, and stores them in the application data folder. Only models are downloaded; your PDF is not uploaded. OCR works offline after that download. The models are distributed under Apache-2.0.

On Windows, downloaded models are stored in `%LOCALAPPDATA%\GiancaGIS\APE PDF Studio\ocr\tessdata`: `ita.traineddata` for Italian, `eng.traineddata` for English, `spa.traineddata` for Spanish and `fra.traineddata` for French. Only models required by the selected OCR language are downloaded; the initial download is at most 7 MB per selection.

To use existing models, set `TESSDATA_PREFIX` to a folder containing the `.traineddata` files for the selected languages before starting the app. Standard Tesseract folders on Windows, macOS, and Linux are also checked. If models are missing and downloads are disabled, the app reports an error and leaves the document unchanged. No additional Python dependency is needed: [PyMuPDF includes integrated OCR support](https://pymupdf.readthedocs.io/en/latest/installation.html#enabling-integrated-ocr-support).

The worker provides progress and **Cancel**, a memory limit where supported, a three-minute limit per page, and working images of up to 16 megapixels. Resolution is reduced for large pages and reported afterward. Complete or cancel OCR before closing the affected tab or the application.

Results are applied only after the entire operation succeeds, as **one undoable edit**. Use **Ctrl+Z** to undo, **Ctrl+Y** to redo, and **Save** or **Save as** to keep the recognized text. Errors and cancellation do not apply partial results. Protected PDFs remain read-only; signature and PDF/A notices behave as they do for other edits.

Recognition quality depends on scan clarity and orientation. Blank pages and pages with no recognized words are reported in the summary. OCR does not automatically deskew or rotate scans and does not rebuild a Word-style layout.

## Exporting compressed PDFs, images and Word documents

### Compressed PDF

**File → Export → Export compressed PDF** creates a separate copy of the current
revision, including pending form, text and drawing edits. The compression slider
ranges from **0 (lossless optimization)** to **100 (smaller images)**; the default
is **40**, targeting 228 dpi and JPEG quality 85. Higher settings gradually reach
120 dpi and quality 70. Images are downsampled only above 125% of the target DPI;
bitonal images retain their original pixels and resolution.

Text and vector graphics are not rasterized. Forms, annotations, bookmarks and
metadata are retained. Rewriting a PDF can invalidate digital signatures and
PDF/A compliance; the settings dialog displays this warning. Compression runs
locally in the isolated worker and can be cancelled. The result shows the original
and exported sizes and the saving percentage. Already optimized PDFs may not
shrink: the smallest of the original, lossless and image-compressed versions is
exported, so the copy never grows. The original and revision history remain
unchanged, edits are not marked as saved, and failure/cancellation preserves an
existing destination. Encrypted documents remain read-only.

### Page images

**Export page as image** offers PNG/JPEG format and resolution choices. It exports the selected page at its PDF dimensions, independent of zoom, with a white background and annotations. Images exceeding **40 megapixels** require a lower resolution.

### Word documents

**File → Export → Export entire PDF to Word** converts every page of the current revision, including unsaved changes. Extracted text stays editable; pages without text are included as images, without OCR. Microsoft Word and online conversion services are not required.

Word layout is reconstructed. Check the result, especially for columns, tables, and complex documents. Interactive forms and digital signatures do not become equivalent Word objects. Pages exceeding Word's **55.8 cm** dimension limit are rejected with a message. Cancellation and errors preserve a pre-existing destination file. Exports leave the PDF unchanged and do not mark its edits as saved.

## Printing

Choose **File → Print…**, click the printer button, or press **Ctrl+P / ⌘P**. APE's print dialog places options on the left and a sheet preview on the right. Physical printing uses the installed system drivers.

- Select a printer, supported paper size, orientation, and duplex mode. Duplex is disabled when unsupported.
- Choose **Color**, **Grayscale**, **Pure black and white**, or **Simulated black using color**. Grayscale and black and white work even when the driver has no grayscale setting. Adjust brightness and contrast in the live preview. In black and white, raise the threshold to turn more shades black. **Reset colors** restores the destination’s default mode and neutral adjustments.
- **Simulated black using color** gives black and neutral grays a slight blue tint. In this mode, brightness and contrast affect only neutral tones. Other colors and paper white stay unchanged. This experimental mode requests color printing. The driver and printer decide which inks to use and may still consume black ink.
- Print all pages, the current page, a custom range, or the current view. Filter odd/even pages, reverse order, set copies, and collate. Preview navigation follows the actual copy order.
- Fit to margins, shrink oversized pages, print at actual size, or set a custom scale from **10% to 1000%**. Auto-rotate and center content; effective scale and paper size are shown below the preview. The dashed margin border is a guide and is not printed.
- Include printable PDF annotations, or exclude comments while retaining form fields. Vector printing is preferred where supported. Complex images, effects and pages with transparency under color adjustments use compatibility rendering. **Print as images** explicitly rasterizes at 150, 300, or 600 dpi. Large sheets are rasterized only where they intersect the paper, in tiles of up to 1024 × 1024 pixels.
- **Save to PDF** creates a print-ready copy using the chosen size and scale, including unsaved edits. It does not change the open document or mark it as saved. Replacing an existing file requires confirmation; cancellation and errors preserve it.
- Progress, interruption, and completion notifications are provided. For a physical printer, completion confirms delivery to the driver, not that the pages have left the printer. Interruption cannot withdraw sheets already in the print queue.

The print copy is a rendered document. It does not retain digital signatures, PDF/A identification, links, or searchable text from vector paths. Use **Save / Save as** to retain the PDF's document structures. **Current view** refers to the visible part of the selected page, not an entire multipage viewport. Ignoring margins changes positioning but cannot remove the printer's physical limits. Physical printing and macOS behavior need testing on the target device; automated checks use PDF output only.

## Saving, metadata, and document validity

### Saving and working copies

The desktop app keeps one private recovery PDF per modified, unencrypted tab. It records the last applied revision, excluding unfinished drafts. Saving, undoing back to the saved revision or closing the document normally removes the recovery file. After an interruption the next launch offers to save a new copy, discard the recovery file or defer the choice. Copies expire 24 hours after their last update and are cleaned up at startup. They use the local account's private temporary storage. No password or original path is written alongside them.

The original stays unchanged while you edit. Private copies and revisions live in a temporary folder until the tab closes.

**Save as** can target the original file, but overwriting requires confirmation and history retains the previous revision. Writes use a temporary file in the destination folder followed by `os.replace`. You cannot export over a file belonging to another open tab, or extract pages over the current document.

Choose **Pages → Split PDF**. Choose one file per page, every N pages (including the final shorter group), or custom groups such as `1-3; 4,6; 5,7-10`. Custom groups must include every page exactly once. Preview the files and select a destination folder: the current revision, including applied form values and edits, is exported into a new `PDF_split` subfolder with numbered files. Existing folders receive a numeric suffix; existing PDFs are never overwritten. Cancellation or a failed export removes the files created by that split. The original document and its undo history remain intact. PDF parsing continues in the isolated worker, and Windows Internet provenance is retained.

Choose **Pages → Insert blank page** or use the thumbnail context menu. Insert before or after any page, using that page's displayed dimensions or A4 portrait/landscape. The new page becomes the current page. Forms, bookmarks and metadata are retained; insertion supports undo/redo.

**Tools → Add watermark** adds centered text to every page, including scanned pages. Choose text, color, size, opacity and rotation; long text scales to fit. The preview is illustrative. The watermark becomes static page content and can be undone during the editing session. PDF processing and validation run in the sandbox while the interface remains responsive.

**Annotate → Draw** opens a secondary toolbar with **Pen**, **Pencil**, **Highlighter**, **Eraser** and **Select drawings**. Each brush remembers its own color, thickness and opacity for that tab. Open its dropdown or **Style** for a 30-color palette, custom colors, a live stroke preview and thickness/opacity sliders. Pencil starts thin and translucent; highlighter starts wide and translucent. The eraser has an adjustable diameter in points and a visible footprint on the page.

Drawing and **partial erasing happen locally in real time**, without synchronous PDF-worker calls during pointer gestures. The eraser cuts only the crossed sections of editable Ink, including between sampled points and across fast pointer movements; surviving fragments keep their appearance. Text, images, page backgrounds, notes and form widgets stay intact. **Ctrl+Z / Ctrl+Y** undo/redo one draft gesture; **Esc** cancels an unfinished gesture. **Select drawings** and **Delete drawing** (or Delete) remain available for removing a whole annotation.

**Done**, saving, or another document edit commits the draft changes atomically as standard, printable PDF Ink annotations. Saving/closing handles pending edits; a failed commit keeps them available. Saved strokes remain editable after reopening, including supported Ink annotations from other viewers. Partial edits preserve the original annotation's identity, title and comment. Existing flattened drawings and scanned handwriting are page content and cannot be erased as Ink. Encrypted documents remain read-only. Editing of unusually complex annotations is bounded (2000 annotations / 20000 points per revision); a notice reports when some drawings cannot be edited. They remain rendered and preserved. Pen gestures accept up to 8000 sampled points, draft batches and retained undo geometry are bounded, and revision history supports undo after commit.

**Tools → Add signature from image…** imports a PNG or JPEG signature and previews it directly on the page. Drag to position it, use its bottom-right handle to resize proportionally, or set the width in millimeters. Click another page to place it there. **Insert signature**, Enter, saving, or switching to another editing tool commits the image as static, printable page content; Escape or **Cancel** discards the draft. Undo/redo applies to committed insertions during the current editing session. The saved image is embedded in the PDF, without a removable signature annotation or a dependency on the original image file. This is a visual signature, not a cryptographic digital signature or certificate. Transparent PNG backgrounds are preserved; JPEG backgrounds remain opaque. Existing forms, annotations, text, bookmarks and metadata are retained. Signature/PDF-A warnings and the read-only policy for encrypted PDFs still apply.

Signature images are copied privately and decoded only in the PDF sandbox, with a 16 MiB input limit, 16 megapixels and a maximum source side of 8192 pixels. Extremely narrow images (aspect ratio over 100:1) are rejected. The embedded raster is reduced to at most 2048 pixels per side. The GUI receives a bounded raw-pixel preview, without decoding the original image. Original images and PDFs are unchanged until an explicit PDF save, and signature assets are removed from the private workspace when applied or cancelled.

![A synthetic image signature positioned on the PDF page, with a resize handle, width control and Insert signature button](images/image_signature.png)

**Edit text** opens a floating toolbar on the PDF page. Hover over text to see its bounds, click to place the cursor, double-click a word or drag to select characters. Alt+Up and Alt+Down move between boxes. **Correction** keeps the edit within one text span. If there is too little space, **Try paragraph reflow** carries the draft into the surrounding paragraph. Switch back before making further changes to return to the original draft.

The preview updates after a short pause. Hold the eye button to compare it with the original. Check the preview when a substitute font is indicated. **Format** controls font family, style, color and size. Select characters first to format just that range. With no selection, the controls apply to the whole box. Paragraph mode adds alignment and width. On narrow screens the size and style controls move into **Format**.

Use **New text** in an empty area. The **More options** menu includes **Delete block** and **Exit editing**. Deleting a block removes the entire selected span or paragraph. Use Backspace or Delete to remove individual characters. Applied changes support undo and redo.

Enter inserts a line break in paragraphs. Ctrl+Enter applies the draft, or use Enter in single-span mode. Escape discards the draft. Save, print and export wait for the accepted revision while the viewer stays responsive. If an edit fails, the draft stays open with the reason.

Reflow supports horizontal Latin and CJK text, up to 16,000 characters per paragraph. Width and height are bounded by nearby content and the page. The worker checks glyphs, painting order and graphics before publishing a revision. Selected text with ambiguous overlaps, structural tags, layers or linked text markup can be unavailable for editing. Scans require OCR. Try the [paragraph example](examples/riflusso_paragrafi.pdf) and the [Chinese and Japanese example](examples/complex_cjk.pdf).

![Editing a paragraph directly on the PDF page with automatic line wrapping and alignment controls](images/paragraph_reflow.png)

Closing an edited document offers **Save**, **Discard**, and **Cancel**. Temporary revisions are not retained after closing. Encrypted PDFs are opened read-only; editing and export are disabled. The app requests a password only when one is required to read the document. PDFs protected only against modification (an owner password with an empty opening/user password) open directly without a password prompt and retain their protection.

### Metadata

Open **Document properties → Metadata**, edit fields, and select **Apply changes**. This updates the working copy; use **Save** or **Save as** to keep it. Closing the panel without applying discards the entered values. Leave a field empty to remove it; separate multiple authors with `;`.

Edited fields are updated in the Info dictionary and any existing XMP package. Title and subject translations, additional XMP fields, and PDF/A identification are preserved unless the relevant field is explicitly removed. When Info and XMP differ, the panel reports it and shows Info values; only edited fields are synchronized. Without XMP, changes stay in the Info dictionary.

Dates, producer information, and technical or custom fields are read-only in **Document**. **XMP** shows the complete XML package. Protected PDFs and unreadable XMP metadata can be inspected but not modified. Metadata edits can also invalidate signatures and require PDF/A compliance to be checked again.

### Digital signatures and PDF/A

A banner appears when the original contains signature data or a recognized PDF/A declaration. **File → Document properties** (**Ctrl+I**) and **Details** show the declared PDF/A level and each signature's field, signer, date, and reason. Empty signature fields are distinguished from populated ones.

Detection does **not** validate certificates, cryptographic integrity, or timestamps. PDF/A identification comes from XMP and does **not** certify compliance; use a dedicated validator such as [veraPDF](https://docs.verapdf.org/validation/). The banner therefore distinguishes declared standards from unverified validity.

After edits, the banner notes that signatures and declarations belong to the original and that compliance needs rechecking, even after saving. Undoing all changes restores the original notice. Page reconstruction can affect internal links, bookmarks, forms, and other complex structures; edits invalidate digital signatures. Use working copies for critical documents. Digital signing and secure redaction are not included.

## Fillable PDF forms

### Prepare a form from a flat PDF

Use **Forms → Prepare form…** (**Moduli → Prepara modulo…** in Italian). A review panel opens beside the page. Enter the pages to analyze (for example `1,3-5`, at most 50 per operation), then select **Detect fields**. For just the current page, choose **Forms → Detect fields on this page**. The detector suggests text fields and checkboxes using empty rectangles, underlines and nearby text. Scanned pages also use bounded image analysis. Optional local OCR reads labels using the same recognition language choices as document OCR, selected in **Label OCR language**, with already installed models. No document is uploaded and this feature does not download models. Without models, geometric detection still works and fields receive editable generic names.

Suggestions are highlighted directly on the page. Select a box to edit its unique name, label, type, multiline setting and dimensions. Drag a box to move it, or drag its lower-right handle to resize it. Choose **Draw text field** or **Draw checkbox** and drag on the page to add a missed field. Delete a suggestion with the panel button or **Delete** while the page is focused. **Esc** cancels an unfinished drawing. Blank table cells and decorative boxes can be false positives: review every suggestion.

Select **Create fields…** and confirm to create standard, script-free AcroForm fields as one undoable edit. Close preparation, fill fields directly on the page, then **Save / Save as**. Closing preparation with uncreated suggestions asks whether to discard them. Existing fields and values, metadata and document structures are preserved; duplicate names, substantially overlapping boxes and stale revisions are rejected. Protected PDFs retain the read-only policy. Detection suggests text fields and checkboxes; choices can be configured manually. Radio groups and automatic calculations are not inferred.

Try the flat [digital example](examples/modulo_da_preparare.pdf) and [scanned example](examples/modulo_da_preparare_scansione.pdf). Both intentionally start without interactive fields and can be regenerated with `python scripts/examples/generate_form_preparation_example.py`.

Analysis runs in a separate, cancellable worker with a 90-second deadline and a mandatory 768 MiB process memory limit. On Windows it uses AppContainer without network access. Raster analysis is limited to 4 million pixels per page, and the result protocol is bounded to 2 MB. Suggestions alone do not modify the PDF; creation uses the existing checked revision and atomic save workflow.

### Modify existing fields

Open **Forms → Prepare form…** to select an existing field directly on the page or in the panel. Change its type to **Text**, **Checkbox**, **Dropdown** or **Choice list**; edit its name, label, multiline, required/read-only settings and geometry. For choices, enter one option per line, either `value` or `value | display label`. Existing export values and labels are retained unless edited. Radio groups already present can retain their type or be converted to another supported type; creating new radio groups is not supported. Signature fields and action buttons are excluded, and encrypted documents remain read-only.

Repeated widgets share a field: changes to name, type and other properties apply to every instance, while movement and resizing affect the selected widget. Rename only the final component of a hierarchical name. **Delete field** removes all its instances. **Apply changes…** previews an explicit confirmation and commits editing, deletion and additions as one undoable operation. Changing type resets the field's current and default values; removing choice options drops selections that are no longer valid. Unrelated values and document structures are retained. Close preparation to fill the revised form on the page, then **Save / Save as**. Closing with pending edits asks whether to discard them.

### Fill existing forms

Open [`examples/modulo_compilabile.pdf`](examples/modulo_compilabile.pdf) to try text fields, multiline notes, a checkbox, a radio group, a dropdown, multiple selections and a read-only reference. It also includes two explicit links for testing the permission dialogs. Generate it again with `python scripts/examples/generate_form_example.py`; the sample contains no scripts or automatic submission.

Click a highlighted field and fill it **directly on the PDF page**. Checkboxes and individual radio buttons respond to clicks; text, choices and lists use controls positioned inside the field. **Fill form** in the banner or **Forms** menu, or **Ctrl+Shift+F** (**Compila modulo** in Italian), focuses the first available field. **Tab / Shift+Tab** move between fields, including those on other pages. **Enter** confirms a single-line field; **Ctrl+Enter** confirms multiline notes. **Esc** discards the active field's pending changes.

Leaving a field applies its value to the working copy as one undoable change. Use **Save / Save as** to write the PDF; saving also includes the currently focused field, and fields remain editable in compatible readers. Controls follow zoom, scrolling and viewport size. Invalid values or write failures retain the draft and prevent saving or closing until corrected or cancelled with Esc. **Ctrl+Z / Ctrl+Y** undo and redo applied field values; the original is preserved until you explicitly overwrite it.

![Filling the sample AcroForm directly on the page, with text fields, choices, radio buttons, a checkbox and an active multiline note](images/form_filling.png)

This supports static **AcroForm** fields, with a limit of 500 fields and 32,768 characters per value, subject to each field's own text limit. Field names may be hierarchical; repeated widgets share their value. Required-field flags are retained, and partial forms may still be saved. Read-only fields, signature fields and action buttons cannot be edited. Encrypted PDFs retain the application's existing read-only policy. XFA, JavaScript calculations/validation and automatic submission remain unsupported and subject to the preventive security check. Editing a signed or PDF/A-declared document can invalidate signatures or compliance. Page reconstruction can affect complex form structures; inspect the saved working copy after page edits.

Implementation follows the [pypdf form API](https://pypdf.readthedocs.io/en/stable/user/forms.html), preserving AcroForm structures and generating field appearances with `auto_regenerate=False`.

## Security checks and resource limits

The preventive check is always enabled, including in the CLI. The broker creates a size-bounded private snapshot; the isolated worker checks those same bytes before rendering or editing them. The main process does not interpret the PDF. Passwords are sent through standard input and do not appear in command-line arguments. Source workers ignore `PYTHONPATH` and the current directory when importing modules; compiled workers use their bundled code.

Structural analysis visits the catalog, pages, annotations, forms, references, and xref objects, including compressed objects. It does not execute JavaScript, PDF actions, or attachments. Embedded JavaScript alone does not block opening: the document banner reports that script execution is disabled. MuPDF documents explicitly disable their JavaScript runtime, and disposable Qt rendering/print copies remove script actions and JavaScript name trees before loading. Script-based form calculations, validation and buttons are unsupported. Script definitions remain in original and saved editable PDFs; another viewer applies its own execution policy. APE does not modify the original or enable scripts through its link confirmation controls.

Other blocked findings, including file/program launch, external data submission/import, unsupported actions, XFA and active multimedia, still prevent opening. A blocked file contains unsupported content or failed a check; **blocking does not prove the presence of malware**.

User-selected cloud and Personal Vault paths retain their accessible Windows spelling instead of being replaced by internal volume paths. The broker copies only the selected PDF into its private session; the sandbox receives no access to the source folder. File identity checks still prevent exporting over another open document through an alias. The Vault must be unlocked and the selected file accessible to Windows.

Generated edit revisions are checked before entering the undo history or renderer. This also enforces the page limit on merged documents. Stream checks inspect the stored bytes as well as any declared length; pypdf removes the `/Length` key during parsing. See the [security review](docs/security-review.md) for verification scope, dependency findings, and remaining risks.

Embedded attachments are reported and cannot be opened. HTTP/HTTPS/email links start disabled: use **Enable links…** in the document banner, or click an explicit link and confirm enabling it for that tab. Each opening then shows the exact destination and asks for confirmation, with **No** selected by default. Permission expires when the tab closes, does not affect other documents, and can be revoked with **Disable links**. Only explicit link annotations are handled. PDFs containing file:// or relative links can open for reading; a banner reports those links as disabled. Such links are excluded from all user activation paths and stripped from disposable PDFium display/print copies. Original files and editable saved revisions retain their links. Automatic actions and scripts are never executed; file/program launch actions, custom-protocol actions and form submission still block opening. The app rejects malformed addresses, credentials in web URLs, and email attachment parameters. Your browser or email application may contact external services after confirmation. PDF data is never automatically submitted.

Use **Tools → PDF attachments…** or the document banner to list, add, extract or remove embedded files in editable PDFs. Each new file can be up to 32 MiB, subject to the 256 MiB document limit. The dialog shows the size stored in the PDF, which can differ from the original size. Removing an entry also removes its associated page attachment icons. Close the dialog to undo or redo edits and use **Save as** to keep the original. Changes can invalidate digital signatures or PDF/A compliance.

Select one attachment and click **Extract…**. Each extraction requires confirmation, with **No** selected by default. Choose a new filename with the original extension. Extraction leaves the PDF and its undo history unchanged. Windows exports require a destination that supports the security zone marker.

Only PDF, UTF-8 TXT, PNG and JPEG files are eligible. The worker checks the selected entry and its decoded content before export. Empty files, files over 32 MiB after decoding, images over 16 megapixels or 8192 pixels per side, encrypted PDFs and PDFs with security findings are rejected. Executables, scripts, archives, Office documents and all other formats remain blocked even after confirmation. These checks cannot guarantee that an attachment is harmless. Only extract files from a source you trust.

APE never opens or executes attachments. Files you keep are embedded without disinfection and may be accessible in other viewers. Removing an attachment is not a forensic sanitization of every copy of its data. Signed, PDF/A-declared, and encrypted documents must also pass the check. Encrypted PDFs are checked after successful authentication, using an empty password when the document permits opening without one.

**On Windows, PDF processing uses AppContainer.** Rendering, search, editing, forms, printing preparation and conversions run in workers without network capabilities or child processes, with access to their own private workspace and approved code. The GUI receives validated pixels, drawing commands and typed data. Explorer's adapter acts as a medium-integrity broker for its AppContainer child; low-integrity hosts that cannot create the sandbox fail closed. This changes APE's preview-host registration and requires the updated installer.

**This is not antivirus software or a guarantee against unknown exploits.** Memory limits apply per worker; disk quotas are preventive/periodic checks. Private session cleanup and Windows Internet-zone propagation protect temporary and derived files. Other platforms do not receive the Windows OS sandbox. See [security architecture, dependency recipe, test limits and signing procedure](docs/security-hardening.md). Signed releases require a code-signing certificate; development builds remain unsigned.

## Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| `Ctrl+O` | Open PDF |
| `Ctrl+W` | Close tab |
| `Ctrl+S` | Save |
| `Ctrl+Shift+S` | Save as |
| `Ctrl+Shift+M` | Toggle measurement tools |
| `Ctrl+F` | Find text |
| `Ctrl+Alt+F` | Open search options |
| `F3` / `Shift+F3` | Next / previous search result |
| `F3` / `Shift+F3` | Next / previous result |
| `Ctrl+C` | Copy selected PDF text |
| `Ctrl+A` | Select page text, when the PDF is focused |
| `Esc` | Clear PDF selection |
| `PgUp` / `PgDown` | Previous / next page |
| `Ctrl++` / `Ctrl+-` | Zoom in / out |
| `Ctrl + wheel` / `⌘ + wheel` on macOS | Zoom around the pointer |
| `Ctrl+I` | Document properties, signatures, and PDF/A identification |
| `Ctrl+,` / `⌘+,` on macOS | Appearance and language settings |
| `Ctrl+R` | Rotate page +90° |
| `Ctrl+Shift+Delete` | Delete page with confirmation |
| `Ctrl+M` | Add note |
| `Ctrl+E` | Extract pages |
| `Ctrl+Z` / `Ctrl+Y` | Undo / redo |

Page deletion uses **Ctrl+Shift+Delete**, leaving the regular **Delete** key available in text fields.

## Command-line interface

The CLI reads the language saved in **Tools → Preferences…** each time it starts. Click **Apply** or **OK** in the GUI, then run the next command in the same terminal. Help, results and application errors use the saved language. Command names, flags and values such as `up` and `down` stay the same in all four languages.

```powershell
ape-pdf-cli examples/sample_document.pdf info
ape-pdf-cli examples/sample_document.pdf rotate 1 -o rotated.pdf
ape-pdf-cli examples/sample_document.pdf extract "1,3-4" -o selection.pdf
ape-pdf-cli examples/sample_document.pdf note 1 "Review this page" -o with_note.pdf
```

The CLI uses QtCore to read settings without starting a graphical session. If no language has been saved, it uses `APE_UI_LANGUAGE` (or the legacy `APEX_UI_LANGUAGE`) and defaults to Italian.

The current product and launcher names are **APE PDF Studio**, `ape-pdf-studio`, `ape-pdf-cli`, and `python -m ape_pdf_studio`. The application package is `ape_pdf_studio`.
The rename preserves saved settings, recent documents, and previously downloaded OCR models.

## Development and verification

Windows packages compile all application Python modules into native `.pyd` extensions using Cython and MSVC, then package the GUI, CLI and private worker with PyInstaller. Source development remains editable. The tiny executable entry points and a standalone integrity bootstrap are retained inside the EXEs so that verification runs before importing application extensions.

Each EXE pins the SHA-256 of a manifest covering APE's compiled modules, icons, translations and native sandbox/Explorer helpers. Startup rejects modified, missing or added files in the application namespace. The broker also rechecks its native helpers before launching isolated work. The installer marks APE's modules/resources and manifest read-only to discourage accidental edits; upgrades and uninstall handle those attributes. Third-party libraries remain replaceable under their own licenses, and rebuilding modified application sources produces a new matching manifest. These are damage/basic tamper checks, not encryption, DRM, or protection against an administrator who can replace the EXEs and their embedded verifier. Authenticode signing remains the authenticated release mechanism and requires your own code-signing certificate.

```powershell
python -m pip install -e ".[dev]"
python -m pytest -q
```

The suite covers the PDF engine, CLI, and real Qt interactions: search, mouse/keyboard selection, clipboard, context menus, annotations on rotated/cropped pages, long-document thumbnails, and tiled rendering compared with full-page output. It also checks HiDPI and rapid zoom, stale-image removal, wheel zoom, page navigation during updates, themes and persistent preferences, active-content blocking (including encrypted and compressed content), scanner failures, destination protection, and security notices.

To refresh the README screenshots from a prepared Windows development environment, run `./.venv-build/Scripts/python.exe scripts/qa/capture_readme_images.py`. It captures the real English interface with the included sample PDFs, uses temporary settings, and verifies that the samples remain unchanged. PDF contents keep their original language; the pictured signature and entered form data are synthetic.

Document tests cover PDF/A metadata and signature structures, Info/XMP synchronization with preservation of translations/attachments/bookmarks, saving, undo/redo, closing, PNG/JPEG export, and DOCX conversion with scans, blank pages, and cancellation. Signature fixtures are synthetic detection structures without cryptographic validity. GUI tests require PySide6 and use Qt's `offscreen` platform and isolated preferences.

This version has been checked on **Windows with Python 3.14, PySide6 6.12.1, pypdf 7.4.2, and pdf2docx 0.5.13**. Automated visual checks do not replace testing on your own display and documents.

OCR tests include real Italian, English, Spanish and French scans, bilingual recognition, visual and structural preservation, rotations/crops/UserUnit, Qt search and clipboard, saving and undo/redo, worker cancellation, and download verification. Set `TESSDATA_PREFIX` to the relevant models or place them in `.dev-deps/tessdata/` to enable actual recognition tests. Those tests are skipped if the required models are missing and never download models from the network.

The [complex Chinese/Japanese sample](examples/complex_cjk.pdf) exercises embedded CJK fonts, mixed layouts, images, transparency, rotated/cropped pages, forms, annotations, layers and Unicode metadata. [Compatibility results and repeatable checks](docs/cjk-compatibility.md) distinguish working reading/search/copy/save from the current CJK appearance-font limitation in Helvetica form fields. Chinese/Japanese OCR models are not currently offered.

The [Windows sandbox boundary suite](docs/security-hardening.md#verifiche-continuative-e-limiti) adds 63 cases with real AppContainer workers, live loopback controls, concurrent document isolation, inherited-handle checks, resource quotas, process termination and hostile artifacts/RPC. CI publishes a dedicated JUnit report. A test-only native probe is built with the sandbox tools and is not shipped with the app.

### Project layout

```text
src/
  ape_pdf_studio/          Application package and module launcher
    app.py                Application entry point
    assets/               Editable app icon: SVG, PNG, and Windows ICO
    locales/              English, Spanish, and French message catalogs
    core/
      broker_editor.py    GUI and CLI access to isolated editor sessions
      editor.py           Revisions, annotations, and atomic saving
      cli.py              Command-line interface
      localization.py     Shared message catalogs
      documents/          Metadata, signatures, attachments, OCR, conversion and recovery
      editing/            Text, paragraphs, images, ink and page operations
      forms/              Field detection, design, appearance and form filling
      security/           PDF policy, static runtime, sandbox and private workspaces
      workers/            Worker launchers, IPC protocols and isolated rendering
    ui/
      main_window.py      Commands, tabs, opening, and saving
      language.py         Language setup and Qt translations
      exports.py          PNG/JPEG rendering and Word export worker
      icons.py            Application and vector toolbar icons
      theme.py            Shared interface themes
      dialogs/            Document tools, properties, settings and licenses
      drawing/            Freehand drawing, eraser and tool controls
      forms/              On-page form filling and field designer
      printing/           Print controls, preview and cancellable jobs
      updates/            Release checks, confirmation and installation
      viewer/             Tabs, navigation, rendering, thumbnails and inline text editing
scripts/                  Build entry points and dependency inspection
  examples/               Synthetic sample PDF generators
  qa/                     Diagnostics, screenshots and bounded fuzzing
build_tools/              Windows, Linux and macOS builds, tooling and checks
docs/distribution/       Build, signing and distribution guide
run_windows.bat           Windows source startup
run_linux.sh              Linux source startup
run_mac.command           macOS source startup
docs/assets/              README cover artwork
```

## References and licenses

**APE PDF Studio is licensed under GNU AGPLv3 only**, copyright © 2027
**GiancaGIS**. You may use, modify and redistribute it under the terms of the
[full license](LICENSE), including the applicable source-sharing obligations.
Third-party libraries retain their own licenses; see
[third-party notices](THIRD_PARTY_NOTICES.md) and [copyright notices](NOTICE).

Windows releases include full license texts and an inventory of their exact
dependencies. Open **Help → Licenses and source code** to read them in the app.
For Windows and Linux, the release tag provides the application source through GitHub's
**Source code (zip)**. The same page provides matching dependency sources and
SHA-256 checksums. See [source and rebuild instructions](SOURCE_CODE.md) and
the [build and distribution guide](docs/distribution/README.md#windows).

- [QtPdf](https://doc.qt.io/qtforpython-6/PySide6/QtPdf/index.html)
- [QPdfView](https://doc.qt.io/qtforpython-6/PySide6/QtPdfWidgets/QPdfView.html)
- [pypdf](https://pypdf.readthedocs.io/)
- [pdf2docx](https://pdf2docx.readthedocs.io/en/latest/quickstart.convert.html)
- [python-docx](https://python-docx.readthedocs.io/)
- [PyMuPDF](https://pymupdf.readthedocs.io/)
- [Project license](LICENSE)


## Disclaimer

The software is distributed on an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
