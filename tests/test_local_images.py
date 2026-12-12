"""Regressions for the local image provider and pixel-preserving edits."""

import io
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image
import pytest

from services import gemini_service, local_image_service as local


def fake_pipeline(monkeypatch):
    pipeline = Mock(return_value=SimpleNamespace(
        images=[Image.new("RGB", (512, 512), "red")], nsfw_content_detected=[False],
    ))
    monkeypatch.setattr(local, "_get_pipeline", lambda: pipeline)
    return pipeline


def test_first_scene_uses_complete_mask(monkeypatch):
    pipeline = fake_pipeline(monkeypatch)
    output = local.generate_image("Two classmates at a beach")
    mask = pipeline.call_args.kwargs["mask_image"]
    assert mask.getextrema() == (255, 255)
    assert Image.open(io.BytesIO(output)).size == (512, 512)


def test_edit_keeps_original_pixels_outside_region(monkeypatch, tmp_path):
    pipeline = fake_pipeline(monkeypatch)
    original = Image.new("RGB", (800, 600), "blue")
    source = tmp_path / "scene.png"
    original.save(source)
    output = Image.open(io.BytesIO(local.generate_image(
        "Floral blouse on woman at left", str(source), [[0.1, 0.25, 0.4, 0.75]],
    )))
    assert output.size == original.size
    assert output.getpixel((200, 300)) == (255, 0, 0)
    assert output.getpixel((500, 300)) == original.getpixel((500, 300))
    assert output.getpixel((0, 0)) == original.getpixel((0, 0))
    assert pipeline.call_args.kwargs["image"].size == (512, 512)


@pytest.mark.parametrize("regions", [None, [], [[0, 1, 0, 0]], [[float("nan"), 0, 1, 1]]])
def test_invalid_localization_fails_without_model_inference(monkeypatch, tmp_path, regions):
    pipeline = fake_pipeline(monkeypatch)
    source = tmp_path / "scene.png"
    Image.new("RGB", (512, 512)).save(source)
    with pytest.raises(ValueError):
        local.generate_image("Floral blouse", str(source), regions)
    pipeline.assert_not_called()


def test_local_provider_uses_text_model_for_visual_edit_plan(monkeypatch, tmp_path):
    source = tmp_path / "scene.png"
    Image.new("RGB", (16, 16), "blue").save(source)
    response = SimpleNamespace(text='{"prompt":"Floral blouse on the left woman","edit_regions":[[0.1,0.4,0.4,0.8]]}')
    generate = Mock(return_value=response)
    monkeypatch.setattr(gemini_service, "_get_client", lambda: SimpleNamespace(models=SimpleNamespace(generate_content=generate)))
    monkeypatch.setattr(gemini_service, "IMAGE_BACKEND", "local")
    local_generate = Mock(return_value=b"local png")
    monkeypatch.setattr(local, "generate_image", local_generate)
    output = gemini_service._generate_image_from_prompt("請把左邊上衣改成花色", str(source))
    assert output == b"local png"
    assert generate.call_args.kwargs["model"] == gemini_service.MODEL
    image_part = generate.call_args.kwargs["contents"][0].parts[0].inline_data
    assert image_part.mime_type == "image/jpeg"
    assert Image.open(io.BytesIO(image_part.data)).size == (16, 16)
    assert local_generate.call_args.args == (
        "Floral blouse on the left woman", str(source), [[0.1, 0.4, 0.4, 0.8]],
    )


def test_gemini_thousand_scale_coordinates_keep_the_intended_region():
    mask = local._edit_mask((100, 100), [[100, 200, 400, 700]])
    assert mask.getpixel((20, 30)) == 255
    assert mask.getpixel((50, 30)) == 0


def test_reversed_rectangle_corners_are_normalized():
    mask = local._edit_mask((100, 100), [[0.4, 0.7, 0.1, 0.2]])
    assert mask.getpixel((20, 30)) == 255
    assert mask.getpixel((50, 30)) == 0
