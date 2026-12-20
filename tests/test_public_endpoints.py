import io

from fastapi.testclient import TestClient
from PIL import Image

import app as service


client = TestClient(service.app)


def make_png():
    image = Image.new("RGBA", (24, 24), (20, 80, 160, 180))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_health_endpoint_returns_service_status():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_capabilities_endpoint_describes_image_conversion_and_limits():
    response = client.get("/api/capabilities")

    assert response.status_code == 200
    payload = response.json()
    assert payload["formats"]["image_output_formats"] == ["original", "jpeg", "png", "webp"]
    assert payload["formats"]["pdf_tools"] == ["compress", "merge", "extract"]
    assert payload["target_sizes_mb"] == [0.5, 1, 2, 5, 10, 500, 1024]
    assert payload["max_image_pixels"] == service.MAX_IMAGE_PIXELS
    assert ".png" in payload["formats"]["images"]


def test_home_page_renders_configured_limits_without_template_tokens():
    response = client.get("/")

    assert response.status_code == 200
    assert "Your files," in response.text
    assert "Choose file" in response.text
    assert "__MAXVIDEO_MB__" not in response.text
    assert "__MAXBUFFERED_MB__" not in response.text
    assert "__MAX_IMAGE_PIXELS__" not in response.text


def test_png_to_jpeg_api_returns_matching_filename_mime_and_encoding():
    response = client.post(
        "/api/compress",
        data={"target_mb": "2", "output_format": "jpeg"},
        files={"file": ("portrait.png", make_png(), "image/png")},
    )

    assert response.status_code == 200
    assert response.headers["x-output-filename"] == "portrait.jpg"
    assert response.headers["x-output-size"] == str(len(response.content))
    assert response.headers["content-type"].startswith("image/jpeg")
    with Image.open(io.BytesIO(response.content)) as result:
        assert result.format == "JPEG"


def test_png_output_api_returns_png_extension_and_encoding():
    response = client.post(
        "/api/compress",
        data={"target_mb": "2", "output_format": "png"},
        files={"file": ("portrait.jpg", make_png(), "image/png")},
    )

    assert response.status_code == 200
    assert response.headers["x-output-filename"] == "portrait.png"
    assert response.headers["content-type"].startswith("image/png")
    with Image.open(io.BytesIO(response.content)) as result:
        assert result.format == "PNG"
