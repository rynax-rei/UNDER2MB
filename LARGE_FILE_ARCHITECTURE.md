# Large video processing architecture (R2 + worker)

This is the worker-side foundation for source videos larger than the current Render request path can accept. It is deliberately **not enabled in the public UI yet**.

## Intended flow

1. Browser requests a short-lived upload session from the API.
2. API creates an S3-compatible multipart upload in Cloudflare R2 and returns presigned part URLs.
3. Browser uploads chunks directly to R2 (the application server never proxies 20+ GB).
4. API validates and completes the multipart upload, records a job in Redis, and queues it.
5. A separate worker downloads the source to its own disk in bounded chunks, runs FFmpeg, validates the output against the selected 500 MB / 1 GB target, and stores the result in R2.
6. API returns a short-lived presigned download URL. Job metadata expires automatically.

## Worker deployment

Deploy `Dockerfile.worker` as a separate always-on worker service with sufficient ephemeral disk and CPU. Do not run it in the web service.

Required worker environment:

- `REDIS_URL`: private Redis connection URL.
- `R2_ENDPOINT_URL`: account-specific S3 endpoint, e.g. `https://<account-id>.r2.cloudflarestorage.com`.
- `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`: credentials scoped to the target bucket.
- `R2_BUCKET`: private bucket name.
- Optional `UNDER2MB_QUEUE`, `UNDER2MB_JOB_PREFIX`, `MAX_LARGE_VIDEO_BYTES` (default 25 GiB), `MAX_LARGE_VIDEO_OUTPUT_MB` (default 1024), and `LARGE_VIDEO_JOB_TTL_SECONDS`.

## Required before enabling the public upload flow

- Implement authenticated API endpoints for multipart create/sign/complete, job status, and presigned result download. Do not expose anonymous endpoints that let anyone consume R2 storage or worker CPU.
- Add per-user quotas, request throttling, maximum part count, source-size verification, upload expiry/abort cleanup, and strict job ownership checks.
- Configure R2 bucket CORS for the exact production origin and allow only required multipart headers.
- Add an R2 lifecycle rule to expire abandoned `uploads/` and completed `outputs/` objects; retain outputs only for the disclosed download window.
- Add end-to-end tests using a local S3-compatible service and Redis, including interrupted multipart uploads, mismatched ETags, duplicate completion, worker retries, malformed media, and output-size verification.
- Verify actual worker disk budget and FFmpeg runtime against representative 20–25 GiB inputs.

## Important

The existing Render Free deployment remains unchanged and cannot accept 20+ GB requests. Adding a worker image does not itself activate large uploads. The public flow must remain disabled until authentication, API orchestration, storage, Redis, lifecycle cleanup, and deployment are configured and tested.
