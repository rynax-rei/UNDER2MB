# Under2MB — Multi-format File Compression

A FastAPI-based file compressor for video, audio, images, PDF and Office documents. Choose a target size, keep the original format where possible, and receive a verified download only when the output is actually below the selected limit.

## Supported formats

- Video: MP4, MOV, M4V, MKV, WEBM, AVI
- Audio: MP3
- Images: JPG/JPEG, PNG, WEBP, BMP, TIFF
- PDF
- Office: DOCX, DOCM, PPTX, PPTM, XLSX, XLSM

## Features

- Live upload progress with measured throughput and estimated remaining transfer time, followed by a separate server-side compression status.
- Large JPG, PNG, and WebP images are pre-optimized in the browser before transfer when the browser can safely decode them; the server still verifies the final output size.
- Large video encodes use a bounded three-attempt bitrate/resolution ladder instead of the previous potentially 20-encode loop. CPU-heavy encoding runs outside the async request event loop.
- Large video and MP3 downloads are streamed from temporary files instead of loading the entire compressed output into application memory.
- Health endpoint at `/health` for deployment health checks.
- Capabilities endpoint at `/api/capabilities` listing supported formats, target sizes, and configured upload limit.
- Large video uploads are written to temporary disk storage in 8 MiB chunks. MP3 uploads are streamed in 1 MiB chunks and re-encoded from disk. Compressed video/audio responses are streamed from disk and temporary files are removed after the response completes.
- Images, PDFs, and Office files retain a separate in-memory upload limit; Office ZIP archives are protected against excessive expansion and entry counts. Format-preserving JPG/WebP/PNG/TIFF/BMP processing now attempts progressively smaller image dimensions (and quality where the format supports it) to meet the selected target; PDF optimization can downsample embedded raster images when necessary.

## Runtime architecture and deployment

The Render service defined in `render.yaml` builds `Dockerfile`, whose command starts `uvicorn app:app`. That means the Render upload interface is the FastAPI root route in `app.py`, which serves the embedded `INDEX` page and sends conversions to the same file's `/api/compress` endpoint.

The repository also contains a separate browser-only interface in root `index.html` with `main.js` and `imageCompressor.js`. Those files are not mounted or served by the Render FastAPI container. The similarly named `app (3).py` is not referenced by the Docker command. Keep changes to the Render upload/conversion flow in `app.py` and its tests rather than maintaining a second implementation in these separate entry points.

The automated test workflow is `.github/workflows/tests.yml`. The root-level `deploy.yml` is outside GitHub Actions' required `.github/workflows/` directory and is not an Actions workflow.

## Upload safety limits

- MAX_UPLOAD_MB is the application-level limit for video uploads (default 5120 MB). Video data is streamed to temporary disk storage.
- MAX_BUFFERED_UPLOAD_MB sets the non-video upload cap (default 128 MB). MP3 files respect this cap but are streamed to temporary disk storage before FFmpeg processing; images, PDFs, and Office files are still processed in memory.
- Office archives are additionally limited by MAX_OFFICE_UNCOMPRESSED_MB (default 128 MB total), MAX_OFFICE_MEMBER_MB (default 64 MB per entry), and MAX_OFFICE_ENTRIES (default 10000). Members are copied in chunks, and both declared and actual expansion are checked.
- Image decoding is limited by MAX_IMAGE_PIXELS (default 20,000,000 pixels). The app checks dimensions before loading pixel data and returns HTTP 422 for larger images that require processing; resize them before retrying.
- These are application limits; hosting-provider request, disk, memory, and timeout limits still apply.

## MP3 processing

MP3 uploads are copied to a temporary file in 1 MiB chunks under the `MAX_BUFFERED_UPLOAD_MB` upload cap, then FFmpeg re-encodes from that file. The full source audio is not loaded into Python memory; only an output already below the selected target (maximum 10 MB) is read for the response. Temporary source and encoded files are removed after the request. If none of the supported bitrates reaches the selected target, the API returns HTTP 422 instead of an oversized download.

## Large video uploads

Video uploads are streamed in 8 MiB chunks to temporary disk storage instead of being read entirely into RAM. FFprobe reads the duration, and FFmpeg calculates a target bitrate from the selected size and duration. It then tries lower audio bitrates and resolutions until the output is below the target. Temporary files are deleted automatically after the request finishes.

**Large output targets**
- Video compression offers 500 MB and 1 GB targets in addition to the smaller targets. The encoder calculates a bitrate from the source duration and validates the finished output against the requested byte limit.
- A 500 MB or 1 GB target is a maximum output size, not a promise that every source can be compressed that far without severe quality loss. Very long or complex videos may fail the target check.

**Important limitations**
- Video compression is lossy and may reduce visual/audio quality.
- Not every video can fit under 2 MB. Duration and complexity matter; select 5 MB or 10 MB, or use a shorter clip if compression cannot meet the target.
- Large uploads can still be blocked by the hosting provider, reverse proxy, browser connection, temporary disk capacity, or memory/CPU limits before the application sees them.
- The included Render configuration is on the free plan with a 5 GB application-level video limit. This does not guarantee the hosting platform can accept or process 5 GB requests. Uploads above 20 GB are not supported by the current deployment path. Browser-side image optimization reduces transfer volume for supported images, but video/PDF/Office uploads still depend on the user's network and host ingress. Reliable uploads above 20 GB require direct multipart browser uploads to object storage (for example, S3/R2), persistent object storage, and a separate processing worker with sufficient disk/CPU. This repository does not yet include cloud credentials or a configured object-storage account, so the current Render deployment cannot honestly claim 20 GB+ upload support.
- Temporary processing files are not retained after processing. Do not upload sensitive files to a public instance.
- Upload progress measures transfer to the server; it does not estimate encoding progress. Server-side video encoding can take additional time.


## HTTP API reference

### `GET /health`

Returns a small JSON status response for uptime checks:

```json
{"status": "ok"}
```

### `GET /api/capabilities`

Returns the formats and limits currently configured by the running service. Use this endpoint instead of hard-coding upload limits in an external client. The response includes image output formats, supported extensions, target sizes, upload caps, the image pixel budget, and whether video processing requires FFmpeg.

### `POST /api/pdf/merge`

Merge 2–20 PDF files in the order supplied using a multipart form request. Send each source document as a repeated `files` field:

```bash
curl -X POST http://localhost:8000/api/pdf/merge \
  -F "files=@chapter-1.pdf" \
  -F "files=@chapter-2.pdf" \
  --output merged.pdf
```

The endpoint preserves page content and carries links and annotations where supported by PyMuPDF. It rejects non-PDF filenames, malformed or password-protected documents, empty files, more than 20 inputs, and merged documents exceeding 500 pages. Combined input is bounded by `MAX_BUFFERED_UPLOAD_MB` (128 MB by default). The generated PDF is reopened and its page count is verified before it is returned. Responses include `X-Output-Filename`, `X-Output-Size`, and `Cache-Control: no-store`.

### `POST /api/compress`

Send a multipart form request with:

| Field | Type | Accepted values | Default |
|---|---|---|---|
| `file` | File | A supported file with a supported extension | Required |
| `target_mb` | Number | `0.5`, `1`, `2`, `5`, `10`; videos also accept `500`, `1024` | `2` |
| `output_format` | Text | `original`, `jpeg`, `png` (images only) | `original` |

Example: compress an image and convert it to JPEG:

```bash
curl -X POST http://localhost:8000/api/compress \
  -F "file=@photo.png" \
  -F "target_mb=2" \
  -F "output_format=jpeg" \
  --output photo.jpg
```

Successful responses return the file bytes and include `X-Output-Filename`, `X-Output-Size`, and `Content-Disposition` headers. The filename and media type reflect the actual converted format. Responses use `Cache-Control: no-store`.

Common error responses:

- `400`: unsupported target size/output format, empty upload, or conversion requested for a non-image.
- `413`: configured upload or archive-expansion limit exceeded.
- `415`: unsupported file extension.
- `422`: damaged/unsupported input, image pixel limit exceeded, or the result cannot meet the selected target.
- `503`: required media-processing dependency is unavailable.

A successful HTTP response means the file is below the selected target; the API does not intentionally return an oversized result as a successful compression.

## Run locally

Requires Python 3.11+ and FFmpeg/FFprobe installed on the system.

```bash
pip install -r requirements.txt
uvicorn app:app --host 127.0.0.1 --port 8000
```

For Docker:

```bash
docker build -t under2mb .
docker run --rm -p 8000:8000 -e MAX_UPLOAD_MB=5120 under2mb
```

## Run the test suite

Install the development dependencies and run the same test command used by GitHub Actions:

```bash
pip install -r requirements-dev.txt
pytest -q
```

The suite covers API input validation, public health/capabilities routes, upload/download metadata, filename sanitization, image conversion and pixel-budget handling, and format-specific processing behavior. GitHub Actions runs the suite on pushes and pull requests targeting `main`.

## Configuration

- `MAX_UPLOAD_MB`: application-level video upload size limit (default 5120 in Render config).
- `MAX_BUFFERED_UPLOAD_MB`: maximum upload size for non-video formats (default 128); MP3 is disk-streamed under this cap, while images, PDFs, and Office files are processed in memory.
- `MAX_OFFICE_UNCOMPRESSED_MB`, `MAX_OFFICE_MEMBER_MB`, `MAX_OFFICE_ENTRIES`: Office archive expansion and entry-count safeguards (defaults 128 MB, 64 MB, and 10000).
- `MAX_IMAGE_PIXELS`: maximum decoded image pixel count for compression/conversion (default 20,000,000).
- `TARGET_BYTES`: default target size in bytes (default 2097152, or 2 MiB).

The web UI allows targets of 500 KB, 1 MB, 2 MB, 5 MB and 10 MB for supported formats. Video files additionally offer 500 MB and 1 GB output targets. Large output targets are video-only and the API verifies the encoded file is strictly smaller than the selected target.

## Image format conversion

The Render web compressor supports optional image conversion in addition to format-preserving compression:

- PNG to JPG/JPEG (transparent pixels are composited onto a white background because JPEG does not support transparency).
- JPG/JPEG to PNG (the output is a real PNG image, not a renamed JPEG).
- Keep the original image format.

Choose the output format and target size in the Render web interface. Conversion is performed by Pillow, and the resulting file is checked against the selected target before download. JPEG conversion can reduce quality; PNG conversion preserves pixel values and transparency but may need dimension reduction to fit a strict size target. Not every image can fit below 2 MB without significant quality or dimension changes, so the app reports a clear error rather than returning an oversized file.

API-level regression tests verify the actual downloaded image encoding, extension, MIME type, reported byte count, transparency handling, and the 422 failure path when the target cannot be met.
