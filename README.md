# Wang Research Workspace (WJ)

WJ is a local-first workspace for organizing notes, documents, research records, methods, projects and tasks. This source tree contains software and synthetic test inputs, not a populated personal knowledge library.

## Status

Version: 13.0.0-alpha.2. Development source; not a validated Windows distribution. Native Windows packaging and compatibility checks are required before distribution.

## Development and testing

Use an isolated development environment and an empty, disposable workspace. The Windows build targets CPython 3.11.9 x64; see the pinned build requirements. Run source tests using:

    python -m unittest discover -s tests -v
    python app.py --self-test

Run JavaScript and real-browser tests in a synthetic test environment with the appropriate dependencies. Historical compatibility fixtures are only for isolated tests, never for daily use.

## Local workspace and updates

Keep the program and the user-selected workspace in separate directories. Do not commit private documents, knowledge, settings, keys, models, databases or backups. Core functionality is designed for offline use. External services require explicit configuration and permission; optional AI is not necessary for routine records.

Before updating, exit the old program and make a verified backup. Extract a validated new program into a different directory, retain the existing workspace, and check its identity. Recover a compatible backup only into a separate new directory; do not overwrite the current workspace. Do not use historical test fixtures as applications.

Public visibility and third-party redistribution permission are separate. This development README does not grant a software license or authorize redistribution of third-party components.

## Component notices for this source snapshot

This tree references external tools and libraries. It contains no dependency wheels, runtime binaries, fonts, model weights or browser distributions. Product and service names identify compatible interfaces. Their use does not convey ownership or endorsement.

* Python, Node.js, Playwright, Chromium, Tesseract and system fonts are supplied separately. PDF and image processing rely on pypdf (BSD-3-Clause), pypdfium2 (BSD/Apache and PDFium notices) and Pillow (MIT-CMU).
* Windows integration uses pywebview (BSD-3-Clause), pythonnet and clr_loader (MIT), and separately provided WebView2. Build tools include PyInstaller and community hooks with specific licensing exceptions.
* Before any binary redistribution, verify all bundled components, preserve applicable upstream copyright, license and NOTICE texts, and comply with any source-offer obligations. This list is not a binary distribution notice.
