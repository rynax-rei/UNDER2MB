"""Queue worker for R2-backed large video jobs.

Jobs are JSON objects pushed to Redis list UNDER2MB_QUEUE (default: under2mb:video:queue).
The API must create the job hash and enqueue only after an S3 multipart upload is completed.
"""
import json
import os
import shutil
import tempfile
import time
import traceback
from pathlib import Path

import boto3
import redis

from app import VIDEO_EXTS, compress_video_file

REDIS_URL = os.environ["REDIS_URL"]
R2_ENDPOINT_URL = os.environ["R2_ENDPOINT_URL"]
R2_ACCESS_KEY_ID = os.environ["R2_ACCESS_KEY_ID"]
R2_SECRET_ACCESS_KEY = os.environ["R2_SECRET_ACCESS_KEY"]
R2_BUCKET = os.environ["R2_BUCKET"]
QUEUE_NAME = os.getenv("UNDER2MB_QUEUE", "under2mb:video:queue")
JOB_PREFIX = os.getenv("UNDER2MB_JOB_PREFIX", "under2mb:video:job:")
MAX_SOURCE_BYTES = int(os.getenv("MAX_LARGE_VIDEO_BYTES", str(25 * 1024**3)))
MAX_OUTPUT_MB = int(os.getenv("MAX_LARGE_VIDEO_OUTPUT_MB", "1024"))
JOB_TTL_SECONDS = int(os.getenv("LARGE_VIDEO_JOB_TTL_SECONDS", "86400"))

redis_client = redis.Redis.from_url(REDIS_URL, decode_responses=True)
s3 = boto3.client(
    "s3",
    endpoint_url=R2_ENDPOINT_URL,
    aws_access_key_id=R2_ACCESS_KEY_ID,
    aws_secret_access_key=R2_SECRET_ACCESS_KEY,
    region_name="auto",
)


def process(job: dict) -> None:
    job_id = job["job_id"]
    key = job["source_key"]
    ext = Path(key).suffix.lower()
    target_mb = int(job["target_mb"])
    if ext not in VIDEO_EXTS:
        raise ValueError("Unsupported video extension.")
    if target_mb not in (500, 1024) or target_mb > MAX_OUTPUT_MB:
        raise ValueError("Unsupported or disabled output target.")

    workdir = Path(tempfile.mkdtemp(prefix="under2mb-worker-"))
    source = workdir / ("source" + ext)
    output = workdir / ("compressed" + ext)
    try:
        redis_client.hset(JOB_PREFIX + job_id, mapping={"status": "processing", "updated_at": int(time.time())})
        response = s3.get_object(Bucket=R2_BUCKET, Key=key)
        content_length = int(response.get("ContentLength", 0))
        if content_length <= 0 or content_length > MAX_SOURCE_BYTES:
            raise ValueError("Source file is empty or exceeds the configured large-upload limit.")
        written = 0
        with source.open("wb") as destination:
            body = response["Body"]
            while True:
                chunk = body.read(8 * 1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > MAX_SOURCE_BYTES:
                    raise ValueError("Source file exceeds the configured large-upload limit.")
                destination.write(chunk)
        if written != content_length:
            raise IOError("Downloaded source size did not match object-storage metadata.")

        compress_video_file(source, output, ext, target_mb * 1024 * 1024)
        output_size = output.stat().st_size
        if output_size <= 0 or output_size >= target_mb * 1024 * 1024:
            raise ValueError("Encoded output did not meet the selected size target.")

        output_key = f"outputs/{job_id}/compressed{ext}"
        s3.upload_file(str(output), R2_BUCKET, output_key, ExtraArgs={"ContentType": "application/octet-stream"})
        redis_client.hset(JOB_PREFIX + job_id, mapping={
            "status": "complete", "output_key": output_key,
            "output_size": output_size, "updated_at": int(time.time()),
        })
        redis_client.expire(JOB_PREFIX + job_id, JOB_TTL_SECONDS)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def main() -> None:
    while True:
        item = redis_client.brpop(QUEUE_NAME, timeout=5)
        if not item:
            continue
        _, raw_job = item
        job = json.loads(raw_job)
        job_id = job.get("job_id", "unknown")
        try:
            process(job)
        except Exception as exc:
            redis_client.hset(JOB_PREFIX + job_id, mapping={
                "status": "failed", "error": str(exc)[:500], "updated_at": int(time.time()),
            })
            redis_client.expire(JOB_PREFIX + job_id, JOB_TTL_SECONDS)
            traceback.print_exc()


if __name__ == "__main__":
    main()
