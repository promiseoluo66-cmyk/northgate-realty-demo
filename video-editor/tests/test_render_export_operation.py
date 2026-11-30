"""Direct executor coverage for the registered render.export operation."""

from pathlib import Path
from unittest.mock import patch

import importlib.util
import json
import shutil
import subprocess

import pytest

from project_tool_executor import (
    ProjectToolExecutionError,
    ProjectToolExecutor,
    ToolConfirmationRequired,
)
from test_project_tool_extensions import make_project


def make_export_executor(tmp_path: Path, *, configured: bool = True) -> ProjectToolExecutor:
    options = {}
    if configured:
        options = {
            "asset_root": tmp_path / "assets",
            "output_dir": tmp_path / "exports",
            "render_timeout_seconds": 17,
        }
    return ProjectToolExecutor(make_project(), **options)


def export_call(filename: str = "final-cut.mp4") -> list[dict]:
    return [{"name": "render.export", "arguments": {"output_filename": filename}}]


def test_render_export_requires_explicit_confirmation(tmp_path):
    executor = make_export_executor(tmp_path)
    before = executor.get_project()

    with pytest.raises(ToolConfirmationRequired):
        executor.execute_batch(export_call())

    assert executor.get_project() == before
    assert executor.revision == 1
    assert not (tmp_path / "exports").exists()


def test_render_export_executes_renderer_and_returns_receipt(tmp_path):
    executor = make_export_executor(tmp_path)
    output_dir = tmp_path / "exports"
    expected_output = output_dir / "final-cut.mp4"
    receipt = {"duration_seconds": 2.0, "width": 720, "height": 1280}

    def fake_render(project, asset_root, destination, *, timeout_seconds, output_settings=None):
        assert project == executor.get_project()
        assert asset_root == (tmp_path / "assets").resolve()
        assert destination == expected_output
        assert timeout_seconds == 17
        assert output_settings is None
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"mock mp4 output")
        return receipt

    with patch("mlt_engine.renderer.render_project", side_effect=fake_render) as renderer:
        result = executor.execute_batch(
            export_call(), expected_revision=1,
            confirmed_tools={"render.export"},
        )

    renderer.assert_called_once()
    assert result["ok"] is True
    assert result["changed"] is False
    assert result["revision"] == 1
    assert result["results"][0]["name"] == "render.export"
    assert result["results"][0]["result"]["render"] == receipt
    assert result["results"][0]["result"]["output_path"] == str(expected_output)
    assert expected_output.read_bytes() == b"mock mp4 output"
    assert executor.get_project()["revision"] == 1


@pytest.mark.parametrize("filename", ["../escape.mp4", "folder/output.mp4", "bad name.mp4", ".mp4", "x.mov"])
def test_render_export_rejects_unsafe_or_non_mp4_filename(tmp_path, filename):
    executor = make_export_executor(tmp_path)

    with pytest.raises(ProjectToolExecutionError, match="safe MP4 basename"):
        executor.execute_batch(
            export_call(filename), confirmed_tools={"render.export"}
        )

    assert executor.revision == 1
    assert not (tmp_path / "escape.mp4").exists()


def test_render_export_fails_closed_when_renderer_is_not_configured(tmp_path):
    executor = make_export_executor(tmp_path, configured=False)

    with pytest.raises(ProjectToolExecutionError, match="not configured"):
        executor.execute_batch(
            export_call(), confirmed_tools={"render.export"}
        )

    assert executor.revision == 1


def test_render_export_refuses_to_overwrite_existing_output(tmp_path):
    executor = make_export_executor(tmp_path)
    output = tmp_path / "exports" / "final-cut.mp4"
    output.parent.mkdir(parents=True)
    output.write_bytes(b"keep existing file")

    with pytest.raises(ProjectToolExecutionError, match="Refusing to overwrite"):
        executor.execute_batch(
            export_call(), confirmed_tools={"render.export"}
        )

    assert output.read_bytes() == b"keep existing file"
    assert executor.revision == 1


def test_render_export_renderer_failure_does_not_mutate_project(tmp_path):
    executor = make_export_executor(tmp_path)
    before = executor.get_project()

    with patch("mlt_engine.renderer.render_project", side_effect=RuntimeError("render failed")):
        with pytest.raises(RuntimeError, match="render failed"):
            executor.execute_batch(
                export_call(), expected_revision=1,
                confirmed_tools={"render.export"},
            )

    assert executor.get_project() == before
    assert executor.revision == 1


@pytest.mark.skipif(
    importlib.util.find_spec("mlt7") is None
    or not shutil.which("ffmpeg")
    or not shutil.which("ffprobe"),
    reason="The system MLT Python binding and FFmpeg tools are required",
)
def test_render_export_runs_real_mlt_renderer_and_produces_probeable_mp4(tmp_path):
    asset_root = tmp_path / "assets"
    source = asset_root / "private" / "source.mp4"
    source.parent.mkdir(parents=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc=size=320x240:rate=24:duration=2",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source),
        ],
        check=True, capture_output=True,
    )

    project = make_project()
    project["video_profile"] = {
        "width": 320,
        "height": 240,
        "frame_rate": {"numerator": 24, "denominator": 1},
    }
    project["assets"][0]["duration_us"] = 2_000_000
    executor = ProjectToolExecutor(
        project, asset_root=asset_root, output_dir=tmp_path / "exports",
        render_timeout_seconds=60,
    )

    result = executor.execute_batch(
        [{"name": "render.export", "arguments": {
            "output_filename": "integration.mp4",
            "width": 640, "height": 360,
            "fps_numerator": 24, "fps_denominator": 1,
            "quality": "high",
        }}],
        expected_revision=1,
        confirmed_tools={"render.export"},
    )
    output = Path(result["results"][0]["result"]["output_path"])
    probe = json.loads(subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries",
            "stream=codec_type,codec_name,width,height,avg_frame_rate", "-of", "json", str(output),
        ],
        check=True, capture_output=True, text=True,
    ).stdout)

    assert output.is_file()
    assert output.stat().st_size > 1000
    video = next(stream for stream in probe["streams"] if stream["codec_type"] == "video")
    assert (video["width"], video["height"]) == (640, 360)
    assert video["avg_frame_rate"] == "24/1"
    assert video["codec_name"] == "mpeg4"
    assert executor.revision == 1

def test_render_export_accepts_and_passes_supported_output_settings(tmp_path):
    executor = make_export_executor(tmp_path)
    output_dir = tmp_path / "exports"
    expected_output = output_dir / "configured.mp4"
    settings = {
        "width": 640,
        "height": 360,
        "fps_numerator": 24,
        "fps_denominator": 1,
        "quality": "high",
    }

    def fake_render(project, asset_root, destination, *, timeout_seconds, output_settings):
        assert destination == expected_output
        assert output_settings == settings
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"configured mock mp4")
        return {"width": 640, "height": 360, "fps": "24/1", "quality": "high"}

    with patch("mlt_engine.renderer.render_project", side_effect=fake_render) as renderer:
        result = executor.execute_batch(
            [{"name": "render.export", "arguments": {
                "output_filename": "configured.mp4", **settings
            }}],
            expected_revision=1,
            confirmed_tools={"render.export"},
        )

    renderer.assert_called_once()
    assert result["changed"] is False
    assert executor.revision == 1
    assert result["results"][0]["result"]["render"]["width"] == 640

