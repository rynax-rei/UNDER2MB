# Under2MB — Product Roadmap

**North star:** Build a dependable, privacy-conscious document workspace with the practical breadth of a mature PDF utility suite such as iLovePDF, while making file handling, clarity, and privacy first-class product advantages.

This roadmap is deliberately phased. A feature is not complete because a button exists: it must work end to end, handle malformed and oversized inputs safely, have automated coverage, and be documented with honest limitations.

## Current baseline (audited 9 December 2026)

- The deployed Render service starts `uvicorn app:app`; the FastAPI app in `app.py` serves the production UI and API.
- Current public routes: `GET /health`, `GET /api/capabilities`, `GET /`, and `POST /api/compress`.
- Current product is primarily a multi-format file compressor: image compression/conversion, PDF optimization, MP3/video compression, and Office archive repacking.
- PDF functionality includes compression and a verified API-level merge workflow (2–20 inputs, bounded upload size, encrypted/corrupt-file rejection, and output page-count verification). Split, page organization, conversion, OCR, watermark, signing, and redaction are not implemented yet.
- The separate root `index.html` / `main.js` browser-only image compressor is not the deployed Render interface. Avoid maintaining two competing production implementations.
- Existing test suite covers API validation, public endpoints, image conversion, MP3 streaming, and upload safety. CI is configured under `.github/workflows/tests.yml`.
- Repository metadata reports a size of 264 KB. Keep the repository lightweight; do not commit generated binaries, sample personal documents, model files, or dependency caches.

## Product principles

1. **Correctness over checkbox features.** Never advertise a tool until its output is validated.
2. **Privacy by design.** Prefer in-browser processing when practical; otherwise use bounded temporary storage, automatic cleanup, no document-content logging, and clear retention disclosures.
3. **Honest conversions.** DOCX/PPTX/XLSX/PDF conversions can alter layout. Explain limitations and test representative documents.
4. **Safe by default.** Validate file signatures as well as extensions, enforce upload and decompression limits, isolate temporary files, constrain CPU/time/memory, and reject malformed or encrypted files with actionable errors.
5. **One production path.** Keep the deployed FastAPI application as the source of truth until a deliberate migration is tested and deployed.
6. **Accessible and usable.** Responsive layouts, keyboard navigation, clear progress, cancellation where supported, batch handling, and useful recovery messages.
7. **No paid API or recurring infrastructure dependency without explicit approval.**

## Feature parity and expansion matrix

| Area | Planned tools | Acceptance standard |
|---|---|---|
| Core PDF | Merge, split, extract pages, organize/reorder/delete/rotate pages | Correct page order/count/orientation; bookmarks and metadata preserved where feasible |
| PDF optimization | Compress, repair, crop, flatten, metadata editor | Valid output opens; report actual size change; no false success |
| PDF conversion | PDF to/from JPG/PNG, DOCX, XLSX, PPTX | Real format conversion, not extension renaming; disclose fidelity limits |
| Page elements | Watermark, page numbers, headers/footers | Previewable placement; correct page ranges; repeatable output |
| Security | Protect, unlock, permissions, redact, sign | Password handling is safe; redaction removes underlying content; signatures are clearly distinguished from certificate-backed digital signatures |
| Advanced PDF | OCR/searchable PDF, extract text/images, compare, PDF/A, forms, accessibility checks | Language/format support documented; output and extracted data validated |
| Image tools | Compress, resize, convert, crop, rotate, batch optimize | Accurate MIME/extension, transparency handling, dimension and byte-limit enforcement |
| Other formats | Existing audio/video compression and Office repacking; future conversion only where reliable | Resource-bounded processing, verified output codecs/formats, explicit quality/fidelity notes |
| Workspace | Batch queues, drag/drop, recent local session, presets, progress, cancel/retry | Predictable state and recoverable errors; no silent data retention |
| Trust & accessibility | Privacy controls, deletion policy, keyboard support, screen-reader labels, mobile UX | Automated and manual checks; privacy claims match implementation |

## Delivery phases

### Phase 0 — Stabilize the foundation (first)
- Establish a single source of truth for the deployed UI and backend.
- Inspect and document all existing tools, configuration, dependency versions, deployment limits, and CI.
- Add regression coverage for the current compression workflows before changing shared processing code.
- Review upload validation, temporary-file cleanup, path handling, decompression bombs, request limits, and error responses.
- Remove or archive duplicate/obsolete entry points only after proving they are unused.

**Exit gate:** clean test run, reproducible local setup, clear deployment architecture, and no known critical file-handling issue.

### Phase 1 — Core PDF workspace
- Build a PDF tools landing page and reusable upload/job/result flow.
- Implement merge, split/extract, and page organize/rotate/delete.
- Add PDF preview/page thumbnails and page-range validation.
- Implement watermark and page numbering.
- Add unit and API tests for page counts, ordering, rotations, encrypted/corrupt inputs, and output validity.

**Exit gate:** every advertised Phase 1 tool has end-to-end tests and validated downloadable output.

### Phase 2 — Conversion and optimization
- Improve PDF compression with selectable optimization profiles and measured before/after size.
- Add PDF page export to image formats and image-to-PDF.
- Evaluate dependable open-source DOCX/XLSX/PPTX conversion paths; implement only formats that can be supported and tested in the deployment environment.
- Add explicit warnings for layout loss and unsupported embedded content.

**Exit gate:** conversions are genuine, reproducible, and accompanied by documented fidelity constraints.

### Phase 3 — Security and document editing
- Add password protection/unlock with safe credential handling.
- Implement true redaction and verify removed text cannot be recovered from output.
- Add form/annotation flattening and metadata editing.
- Add signature workflows, clearly labelling visual signatures versus cryptographic digital signatures.

**Exit gate:** security operations have adversarial tests and do not overstate protection.

### Phase 4 — Advanced document intelligence
- Add OCR and searchable PDFs, text/image extraction, PDF comparison, PDF/A validation/conversion, forms, and accessibility checks where libraries and infrastructure permit.
- Provide clear supported-language and accuracy notes.

**Exit gate:** each advanced tool has benchmark fixtures, output validation, and documented limitations.

### Phase 5 — Product advantage and scale
- Add batch processing, presets, job progress, cancellation, retries, and a polished mobile-first experience.
- Prefer browser-side processing for suitable operations; keep server-side processing isolated and time/resource bounded.
- Add privacy controls, deletion verification, rate limits, observability that excludes document content, and deployment health checks.
- Implement direct multipart browser uploads to S3-compatible object storage and a separate queue-backed video worker before advertising uploads above 20 GB. Require configured storage credentials, persistent storage, per-job quotas, cleanup, and end-to-end tests.
- Run performance and accessibility reviews.

**Exit gate:** product is reliable under realistic multi-file usage and privacy statements are backed by implementation.

## Engineering workflow

For every change:
1. Inspect the current implementation and tests before editing.
2. Choose one coherent, high-value vertical slice.
3. Add or update tests first where practical.
4. Run targeted tests, then the full suite when feasible.
5. Verify the generated file itself (format, page count, metadata, size, or codec as relevant).
6. Commit only a meaningful, verified change.
7. Update this roadmap and user-facing documentation when status genuinely changes.

## Explicit non-goals

- No empty or cosmetic commits to manufacture a contribution streak.
- No claims of complete iLovePDF parity until the feature matrix is implemented and tested.
- No unsupported conversions hidden behind renamed file extensions.
- No upload of real user documents into tests, logs, or public fixtures.
- No development or contributions to any repository other than `monika14r-m/under2mb` under the current project instruction.
