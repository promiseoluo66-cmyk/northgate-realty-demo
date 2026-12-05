import io
import urllib.error
from pathlib import Path

from cloudflare.runner import download_release_asset, download_project_media_assets, _probe_project_asset_duration_us


def test_download_uses_signed_redirect_without_forwarding_github_token(tmp_path, monkeypatch):
    class NoRedirectOpener:
        def open(self, request, timeout):
            assert request.headers.get("Authorization") == "Bearer private-token"
            raise urllib.error.HTTPError(
                request.full_url, 302, "Found",
                {"Location": "https://signed-assets.example/video"}, io.BytesIO()
            )

    class DownloadResponse:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, _size=-1):
            if not hasattr(self, "done"):
                self.done = True
                return b"video-bytes"
            return b""

    requested = []
    monkeypatch.setattr(
        "cloudflare.runner.urllib.request.build_opener",
        lambda handler: NoRedirectOpener()
    )

    def fake_urlopen(url, timeout):
        requested.append(url)
        return DownloadResponse()

    monkeypatch.setattr("cloudflare.runner.urllib.request.urlopen", fake_urlopen)
    output = tmp_path / "source.mp4"
    download_release_asset("owner", "repo", 123, "private-token", output)
    assert requested == ["https://signed-assets.example/video"]
    assert output.read_bytes() == b"video-bytes"


import unittest
from cloudflare.runner import _build_initial_project

class CanonicalProjectRunnerTests(unittest.TestCase):
    def test_uploaded_video_becomes_valid_canonical_project(self):
        job = {"job_id": "a" * 32, "input_filename": "sample.mp4",
               "skill": {"default_settings": {"width": 720, "height": 1280}}}
        project = _build_initial_project(
            job, duration_us=4_000_000, fps_num=30, fps_den=1,
            source_width=1920, source_height=1080, size_bytes=4096)
        self.assertEqual(project["revision"], 1)
        self.assertEqual(project["assets"][0]["storage_key"], "input-video")
        self.assertEqual(project["tracks"][0]["clips"][0]["duration_us"], 4_000_000)
        self.assertEqual(project["video_profile"]["height"], 1280)

    def test_initial_project_retains_source_frame_rate(self):
        project = _build_initial_project(
            {"job_id": "b" * 32, "input_filename": "source.mov", "skill": {}},
            duration_us=2_500_000, fps_num=30000, fps_den=1001,
            source_width=1280, source_height=720, size_bytes=2048)
        self.assertEqual(project["video_profile"]["frame_rate"],
                         {"numerator": 30000, "denominator": 1001})


import hashlib
import json
from types import SimpleNamespace

from cloudflare.runner import inspect_render_output


def test_render_receipt_probes_output_and_records_hash_and_review_flags(tmp_path, monkeypatch):
    output = tmp_path / "render.mp4"
    output.write_bytes(b"verified-render-fixture")
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        if command[0] == "ffprobe":
            return SimpleNamespace(stdout=json.dumps({
                "format": {"duration": "4.0"},
                "streams": [
                    {"codec_type": "video", "codec_name": "h264",
                     "width": 720, "height": 1280, "avg_frame_rate": "30/1"},
                    {"codec_type": "audio", "codec_name": "aac"},
                ],
            }), stderr="")
        if "-vf" in command:
            return SimpleNamespace(
                stdout="",
                stderr="black_start:0.000000 black_end:0.600000 "
                       "freeze_start:1.000000 freeze_end:3.200000",
            )
        return SimpleNamespace(
            stdout="",
            stderr="silence_start:0.000000 silence_end:0.700000",
        )

    monkeypatch.setattr("cloudflare.runner.subprocess.run", fake_run)
    receipt = inspect_render_output(output)

    assert receipt["technical_status"] == "passed"
    assert receipt["sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()
    assert receipt["video"] == {"codec": "h264", "width": 720, "height": 1280, "frame_rate": "30/1"}
    assert receipt["review_flags"] == [
        "black_intervals_detected",
        "freeze_intervals_detected",
        "silence_intervals_detected",
    ]
    assert receipt["semantic_visual_assessment"] == "not_evaluated"
    assert receipt["semantic_audio_assessment"] == "not_evaluated"
    assert len(calls) == 3


def test_render_receipt_rejects_output_without_video_stream(tmp_path, monkeypatch):
    output = tmp_path / "audio-only.mp4"
    output.write_bytes(b"not-a-valid-video")
    monkeypatch.setattr(
        "cloudflare.runner.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(
            stdout=json.dumps({"format": {"duration": "2"}, "streams": [
                {"codec_type": "audio", "codec_name": "aac"}
            ]}),
            stderr="",
        ),
    )
    import pytest
    with pytest.raises(ValueError, match="no readable video stream"):
        inspect_render_output(output)

from cloudflare.runner import _make_plan
from project_tool_executor import ProjectToolExecutor


def test_manual_studio_plan_is_validated_without_requesting_ai(tmp_path):
    project = _build_initial_project(
        {"job_id": "c" * 32, "input_filename": "source.mp4", "skill": {}},
        duration_us=5_000_000, fps_num=30, fps_den=1,
        source_width=1280, source_height=720, size_bytes=1024)
    executor = ProjectToolExecutor(project, output_dir=tmp_path)
    manual = {
        "mode": "manual",
        "summary": "Set the selected clip to 1.5x speed.",
        "tool_calls": [{
            "name": "clip.set_speed",
            "arguments": {"clip_id": "main-clip", "playback_rate": 1.5}
        }]
    }
    plan, analysis = _make_plan("Apply the selected speed control.", executor, manual,
                                tmp_path / "input-video")
    assert [item["name"] for item in plan["tool_calls"]] == [
        "clip.set_speed"
    ]
    assert analysis["analysis_provider"] == "not_run_manual_registered_operation"
    assert analysis["analysis_status"] == "not_run"


def test_download_project_media_assets_stores_imported_assets_safely(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import json

    calls = []

    def fake_download(owner, repo, asset_id, token, path):
        calls.append((owner, repo, asset_id, token, path.name))
        path.write_bytes(b"imported-video")

    monkeypatch.setattr("cloudflare.runner.download_release_asset", fake_download)
    monkeypatch.setattr(
        "cloudflare.runner.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(stdout=json.dumps({
            "format": {"duration": "3.25"},
            "streams": [{"codec_type": "video"}],
        })),
    )
    project = {"assets": [{
        "id": "media-asset-1",
        "media_type": "video",
        "file_name": "b-roll.mp4",
        "storage_key": "media-asset-1.mp4",
        "size_bytes": 20,
        "release_asset_id": 765,
    }]}
    download_project_media_assets(
        {"job_id": "d" * 32}, project, tmp_path, "owner", "repo", "private-token"
    )
    assert calls == [("owner", "repo", 765, "private-token", "media-asset-1.mp4")]
    assert (tmp_path / "media-asset-1.mp4").read_bytes() == b"imported-video"
    assert project["assets"][0]["duration_us"] == 3_250_000


def test_download_project_media_assets_rejects_storage_path_traversal(tmp_path):
    import pytest

    project = {"assets": [{
        "id": "media-asset-2",
        "media_type": "image",
        "file_name": "image.png",
        "storage_key": "../escape.png",
        "size_bytes": 20,
        "release_asset_id": 766,
    }]}
    with pytest.raises(ValueError, match="unsafe storage key"):
        download_project_media_assets(
            {"job_id": "e" * 32}, project, tmp_path, "owner", "repo", "private-token"
        )



def _executor_with_generated_assets(tmp_path, count=1):
    from cloudflare.runner import _build_initial_project
    from project_tool_executor import ProjectToolExecutor
    project = _build_initial_project(
        {"job_id": "f" * 32, "input_filename": "source.mp4", "skill": {}},
        duration_us=2_000_000, fps_num=30, fps_den=1,
        source_width=640, source_height=360, size_bytes=1024,
    )
    for index in range(count):
        filename = f"generated-{index}.m4a"
        (tmp_path / filename).write_bytes(b"generated-audio")
        project["assets"].append({
            "id": f"generated-{index}", "media_type": "audio",
            "file_name": filename, "storage_key": filename,
            "size_bytes": len(b"generated-audio"), "duration_us": 1_000_000,
            "generated": True,
        })
    return ProjectToolExecutor(project)


def test_generated_media_upload_is_private_and_release_id_is_saved(tmp_path, monkeypatch):
    from cloudflare.runner import persist_generated_project_assets
    executor = _executor_with_generated_assets(tmp_path)
    calls = []

    def fake_upload(owner, repo, release_id, token, path, asset_name=None, content_type="video/mp4"):
        calls.append((owner, repo, release_id, path.name, content_type, asset_name))
        return 98765

    monkeypatch.setattr("cloudflare.runner.upload_release_asset", fake_upload)
    uploaded = persist_generated_project_assets(
        executor, tmp_path, "owner", "repo", 1234, "secret"
    )
    assert uploaded == [98765]
    assert calls[0][:5] == ("owner", "repo", 1234, "generated-0.m4a", "audio/mp4")
    asset = next(item for item in executor.get_project()["assets"] if item["id"] == "generated-0")
    assert asset["release_asset_id"] == 98765


def test_generated_media_upload_failure_cleans_up_and_does_not_attach_dead_ids(tmp_path, monkeypatch):
    import pytest
    from cloudflare.runner import persist_generated_project_assets
    executor = _executor_with_generated_assets(tmp_path, count=2)
    upload_count = {"value": 0}
    deleted = []

    def fake_upload(*args, **kwargs):
        upload_count["value"] += 1
        if upload_count["value"] == 1:
            return 45678
        raise RuntimeError("simulated GitHub upload failure")

    monkeypatch.setattr("cloudflare.runner.upload_release_asset", fake_upload)
    monkeypatch.setattr(
        "cloudflare.runner.delete_release_asset",
        lambda owner, repo, asset_id, token: deleted.append(asset_id),
    )
    with pytest.raises(RuntimeError, match="simulated GitHub upload failure"):
        persist_generated_project_assets(executor, tmp_path, "owner", "repo", 1234, "secret")
    assert deleted == [45678]
    assert all("release_asset_id" not in item for item in executor.get_project()["assets"]
               if item.get("generated"))


def test_project_media_download_includes_generated_assets_in_redo_history(tmp_path, monkeypatch):
    from cloudflare.runner import download_project_media_assets
    downloaded = []

    def fake_download(owner, repo, asset_id, token, path):
        downloaded.append((asset_id, path.name))
        path.write_bytes(b"history-audio")

    monkeypatch.setattr("cloudflare.runner.download_release_asset", fake_download)
    monkeypatch.setattr(
        "cloudflare.runner._probe_project_asset_duration_us",
        lambda path, media_type: 1_000_000,
    )
    project = {"assets": []}
    job = {"history_state": {"undo": [], "redo": [{
        "assets": [{
            "id": "generated-redo", "media_type": "audio",
            "file_name": "redo.m4a", "storage_key": "redo.m4a",
            "size_bytes": 13, "release_asset_id": 76543,
        }]
    }]}}
    download_project_media_assets(job, project, tmp_path, "owner", "repo", "secret")
    assert downloaded == [(76543, "redo.m4a")]
    assert (tmp_path / "redo.m4a").read_bytes() == b"history-audio"


def test_private_release_upload_sends_generated_media_with_mime_type(tmp_path, monkeypatch):
    from cloudflare.runner import upload_release_asset

    media = tmp_path / "freeze-frame.png"
    media.write_bytes(b"png-image-bytes")
    captured = {}

    class ResponseBody:
        def __init__(self, body):
            self.body = body
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self):
            return self.body

    class Response(ResponseBody):
        def __init__(self):
            super().__init__(b'{"id":54321}')

    def fake_urlopen(request, timeout):
        if request.get_method() == "GET":
            captured["visibility_url"] = request.full_url
            return ResponseBody(b'{"private":true}')
        captured["url"] = request.full_url
        captured["method"] = request.get_method()
        captured["headers"] = request.headers
        captured["body"] = request.data
        captured["timeout"] = timeout
        return Response()

    monkeypatch.setattr("cloudflare.runner.urllib.request.urlopen", fake_urlopen)
    asset_id = upload_release_asset(
        "owner", "repo", 1234, "release-token", media,
        asset_name="project-frame-frame-123.png", content_type="image/png",
    )
    assert asset_id == 54321
    assert captured["url"] == (
        "https://uploads.github.com/repos/owner/repo/releases/1234/assets"
        "?name=project-frame-frame-123.png"
    )
    assert captured["method"] == "POST"
    assert captured["headers"]["Authorization"] == "Bearer release-token"
    assert captured["headers"]["Content-type"] == "image/png"
    assert captured["body"] == b"png-image-bytes"


def test_runner_callback_sends_project_and_undo_redo_checkpoint(monkeypatch):
    from cloudflare.runner import callback

    captured = {}

    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self):
            return b'{"ok":true,"project_revision":8}'

    def fake_urlopen(request, timeout):
        import json
        captured["url"] = request.full_url
        captured["secret"] = request.get_header("X-callback-secret")
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return Response()

    monkeypatch.setattr("cloudflare.runner.urllib.request.urlopen", fake_urlopen)
    project = {
        "revision": 8,
        "assets": [{
            "id": "generated-frame", "media_type": "image",
            "storage_key": "frame.png", "release_asset_id": 54321,
        }],
    }
    history = {"undo": [{"revision": 7, "assets": []}], "redo": []}
    callback(
        "https://worker.example", "callback-secret", "a" * 32,
        "running", "Generated media checkpoint saved.",
        project_json=project, project_revision=8, history_state=history,
    )
    assert captured["url"] == "https://worker.example/api/internal/jobs/" + "a" * 32
    assert captured["secret"] == "callback-secret"
    assert captured["body"]["project_json"]["assets"][0]["release_asset_id"] == 54321
    assert captured["body"]["project_revision"] == 8
    assert captured["body"]["history_state"] == history



def test_release_upload_refuses_public_storage_repository(tmp_path, monkeypatch):
    import pytest
    from cloudflare.runner import upload_release_asset

    media = tmp_path / "frame.png"
    media.write_bytes(b"png")
    calls = []

    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self):
            return b'{"private":false}'

    def fake_urlopen(request, timeout):
        calls.append(request.get_method())
        return Response()

    monkeypatch.setattr("cloudflare.runner.urllib.request.urlopen", fake_urlopen)
    with pytest.raises(ValueError, match="must be a private GitHub repository"):
        upload_release_asset("owner", "public-repo", 1234, "token", media, content_type="image/png")
    assert calls == ["GET"]


def test_generated_media_upload_enforces_project_storage_limit_before_upload(tmp_path, monkeypatch):
    import pytest
    from cloudflare.runner import MAX_PROJECT_MEDIA_BYTES, persist_generated_project_assets

    executor = _executor_with_generated_assets(tmp_path)
    project = executor.get_project()
    generated = next(item for item in project["assets"] if item.get("generated"))
    generated["size_bytes"] = MAX_PROJECT_MEDIA_BYTES + 1
    executor._project = project
    uploads = []
    monkeypatch.setattr(
        "cloudflare.runner.upload_release_asset",
        lambda *args, **kwargs: uploads.append(args) or 1,
    )
    with pytest.raises(ValueError, match="limited to 200 MB"):
        persist_generated_project_assets(executor, tmp_path, "owner", "repo", 1234, "token")
    assert uploads == []
    assert all("release_asset_id" not in item for item in executor.get_project()["assets"]
               if item.get("generated"))


def test_generated_video_proxy_upload_uses_video_mime_and_saves_release_id(tmp_path, monkeypatch):
    from cloudflare.runner import persist_generated_project_assets
    from project_tool_executor import ProjectToolExecutor

    project_executor = _executor_with_generated_assets(tmp_path)
    proxy_path = tmp_path / "proxy-generated.mp4"
    proxy_path.write_bytes(b"generated-proxy-video")
    project = project_executor.get_project()
    project["assets"].append({
        "id": "proxy-generated", "media_type": "video",
        "file_name": proxy_path.name, "storage_key": proxy_path.name,
        "size_bytes": proxy_path.stat().st_size, "duration_us": 2_000_000,
        "generated": True, "proxy_for_media_id": "source-video",
    })
    executor = ProjectToolExecutor(project)
    uploads = []

    def fake_upload(owner, repo, release_id, token, path, asset_name=None, content_type="video/mp4"):
        uploads.append((path.name, content_type))
        return 765432 if path.name == "proxy-generated.mp4" else 98765

    monkeypatch.setattr("cloudflare.runner.upload_release_asset", fake_upload)
    uploaded = persist_generated_project_assets(
        executor, tmp_path, "owner", "repo", 1234, "secret"
    )
    assert uploaded == [98765, 765432]
    assert ("proxy-generated.mp4", "video/mp4") in uploads
    proxy = next(item for item in executor.get_project()["assets"] if item["id"] == "proxy-generated")
    assert proxy["release_asset_id"] == 765432


def test_beat_analysis_plan_detection_is_fail_closed_for_other_plan_shapes():
    from cloudflare.runner import is_beat_analysis_plan

    assert is_beat_analysis_plan({
        "mode": "manual",
        "tool_calls": [{"name": "audio.detect_beats", "arguments": {}}],
    })
    for pending in (None, {}, {"mode": "manual", "tool_calls": []},
                    {"mode": "manual", "tool_calls": [{"name": "timeline.add_marker"}]}):
        assert not is_beat_analysis_plan(pending)


def test_runner_recognises_only_single_read_only_analysis_jobs():
    from cloudflare.runner import is_read_only_analysis_plan

    for name in (
        "transcript.review_silence", "transcript.search", "transcript.propose_cut",
        "audio.detect_beats",
    ):
        assert is_read_only_analysis_plan({
            "mode": "manual", "tool_calls": [{"name": name, "arguments": {}}],
        })
    assert not is_read_only_analysis_plan({
        "mode": "manual",
        "tool_calls": [
            {"name": "transcript.search", "arguments": {}},
            {"name": "text.update_clip", "arguments": {}},
        ],
    })
    assert not is_read_only_analysis_plan({
        "mode": "manual",
        "tool_calls": [{"name": "transcript.update_words", "arguments": {}}],
    })


def test_transcript_search_and_cut_preview_are_read_only_analysis_plans():
    from cloudflare.runner import is_read_only_analysis_plan

    for name in ("transcript.review_silence", "transcript.search", "transcript.propose_cut", "audio.detect_beats"):
        assert is_read_only_analysis_plan({
            "mode": "manual",
            "tool_calls": [{"name": name, "arguments": {}}],
        }), name
    assert not is_read_only_analysis_plan({
        "mode": "manual",
        "tool_calls": [
            {"name": "transcript.search", "arguments": {}},
            {"name": "transcript.propose_cut", "arguments": {}},
        ],
    })
    assert not is_read_only_analysis_plan({
        "mode": "manual",
        "tool_calls": [{"name": "timeline.move_clip", "arguments": {}}],
    })

def test_inspect_audio_export_requires_verified_audio_only_stream(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import json
    from cloudflare.runner import inspect_audio_export
    output = tmp_path / "mix.m4a"
    output.write_bytes(b"audio-export")
    monkeypatch.setattr(
        "cloudflare.runner.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(stdout=json.dumps({
            "format": {"duration": "3.5"},
            "streams": [{"codec_type": "audio", "codec_name": "aac",
                        "sample_rate": "48000", "channels": 2}]
        }))
    )
    receipt = inspect_audio_export(output)
    assert receipt["duration_seconds"] == 3.5
    assert receipt["codec"] == "aac"
    assert receipt["channels"] == 2
    import hashlib
    assert receipt["technical_status"] == "passed"
    assert receipt["file_size_bytes"] == len(b"audio-export")
    assert receipt["sha256"] == hashlib.sha256(b"audio-export").hexdigest()
    assert receipt["audio"] == {"codec": "aac", "sample_rate": 48000, "channels": 2}
    assert receipt["semantic_audio_assessment"] == "not_evaluated"
    assert "waveform/silence analysis" in receipt["limitations"][0]


def test_audio_project_export_renders_mix_encodes_and_uploads_private_audio(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    from cloudflare.runner import _run_export_job

    project = {"id": "audio-project", "revision": 3, "assets": [], "tracks": []}
    class Executor:
        revision = 3
        def get_project(self):
            return project
        def get_history_state(self):
            return {"undo": [], "redo": []}

    def fake_render(document, asset_root, destination, *, timeout_seconds):
        assert document is project
        destination.write_bytes(b"temporary mixed project video")
        return {"audio": "mixed", "width": 320, "height": 240}

    commands = []
    def fake_run(command, **kwargs):
        commands.append(command)
        if command[0] == "ffmpeg":
            Path(command[-1]).write_bytes(b"encoded m4a audio")
            return SimpleNamespace(stdout="", stderr="")
        return SimpleNamespace(stdout=json.dumps({
            "format": {"duration": "3.0"},
            "streams": [{"codec_type": "audio", "codec_name": "aac",
                         "sample_rate": "48000", "channels": 2}]
        }), stderr="")

    uploads = []
    def fake_upload(owner, repo, release_id, token, path, asset_name=None, content_type="video/mp4"):
        uploads.append((path.name, asset_name, content_type, path.read_bytes()))
        return 4321

    callbacks = []
    monkeypatch.setattr("mlt_engine.renderer.render_project", fake_render)
    monkeypatch.setattr("cloudflare.runner.subprocess.run", fake_run)
    monkeypatch.setattr("cloudflare.runner.upload_release_asset", fake_upload)
    monkeypatch.setattr("cloudflare.runner.callback", lambda *args, **kwargs: callbacks.append((args, kwargs)))

    job = {
        "job_id": "a" * 32, "parent_job_id": "b" * 32, "job_type": "export",
        "export_type": "audio", "export_settings": {"format": "m4a"},
        "output_filename": "project-export-" + "a" * 32 + ".m4a",
        "release_id": 55
    }
    result = _run_export_job(
        job, Executor(), tmp_path, "https://worker.test", "callback-secret",
        "owner", "private-media", "github-secret"
    )
    assert result == 0
    assert uploads == [(
        job["output_filename"], job["output_filename"], "audio/mp4", b"encoded m4a audio"
    )]
    assert not (tmp_path / ("audio-mix-" + job["job_id"] + ".mp4")).exists()
    assert callbacks[-1][0][3] == "completed"
    assert callbacks[-1][1]["progress_percent"] == 100
    quality = callbacks[-1][1]["quality_receipt"]
    assert quality["media_type"] == "audio"
    assert quality["audio"] == {"codec": "aac", "sample_rate": 48000, "channels": 2}
    assert quality["semantic_audio_assessment"] == "not_evaluated"
    assert len(commands) == 2

def test_video_export_removes_private_asset_when_completion_callback_fails(tmp_path, monkeypatch):
    import pytest
    from cloudflare.runner import _run_export_job

    project = {"id": "cleanup-project", "revision": 2, "assets": [], "tracks": []}
    output = tmp_path / ("project-export-" + "a" * 32 + ".mp4")
    class Executor:
        revision = 2
        def get_project(self):
            return project
        def get_history_state(self):
            return {"undo": [], "redo": []}
        def execute_batch(self, *args, **kwargs):
            output.write_bytes(b"verified mp4 bytes")
            return {"ok": True, "results": [{"result": {"output_path": str(output)}}]}

    monkeypatch.setattr("cloudflare.runner.inspect_render_output", lambda path: {"technical_status": "passed"})
    monkeypatch.setattr("cloudflare.runner.upload_release_asset", lambda *args, **kwargs: 9876)
    deleted = []
    monkeypatch.setattr("cloudflare.runner.delete_release_asset", lambda *args: deleted.append(args[2]))
    completion_payloads = []
    def fail_completion(*args, **kwargs):
        if args[3] == "completed":
            completion_payloads.append(kwargs)
            raise RuntimeError("Worker completion callback unavailable")
    monkeypatch.setattr("cloudflare.runner.callback", fail_completion)

    job = {
        "job_id": "a" * 32, "parent_job_id": "b" * 32, "job_type": "export",
        "export_type": "video", "export_settings": {"quality": "high"},
        "output_filename": "project-export-" + "a" * 32 + ".mp4",
        "release_id": 55
    }
    with pytest.raises(RuntimeError, match="callback unavailable"):
        _run_export_job(
            job, Executor(), tmp_path, "https://worker.test", "callback-secret",
            "owner", "private-media", "github-secret"
        )
    assert deleted == [9876]
    assert completion_payloads[0]["quality_receipt"]["media_type"] == "video"
    assert not output.exists()
    assert not (tmp_path / "export-report.json").exists()

def test_real_mlt_project_audio_mix_exports_as_audio_only_m4a(tmp_path, monkeypatch):
    import importlib.util
    import json
    import shutil
    import subprocess
    import pytest
    from cloudflare.runner import _build_initial_project, _run_export_job, inspect_audio_export
    from project_tool_executor import ProjectToolExecutor

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg and ffprobe are required for the real audio export integration test.")
    if importlib.util.find_spec("mlt7") is None:
        pytest.skip("MLT Python bindings are not installed.")

    source = tmp_path / "input-video.mp4"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=2",
         "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2",
         "-c:v", "mpeg4", "-q:v", "3", "-c:a", "aac", "-b:a", "128k",
         "-shortest", str(source)],
        check=True, capture_output=True, text=True, timeout=60,
    )
    project = _build_initial_project(
        {"job_id": "audio-integration", "input_filename": "source.mp4", "skill": {}},
        duration_us=2_000_000, fps_num=25, fps_den=1,
        source_width=320, source_height=240, size_bytes=source.stat().st_size,
    )
    project["assets"][0]["storage_key"] = source.name
    project["video_profile"]["width"] = 320
    project["video_profile"]["height"] = 240
    executor = ProjectToolExecutor(
        project, asset_root=tmp_path, output_dir=tmp_path,
        render_timeout_seconds=1200,
    )

    uploaded = []
    monkeypatch.setattr("cloudflare.runner.upload_release_asset",
                        lambda owner, repo, release_id, token, path, asset_name=None, content_type="video/mp4":
                        uploaded.append((path, asset_name, content_type)) or 54321)
    callbacks = []
    monkeypatch.setattr("cloudflare.runner.callback",
                        lambda *args, **kwargs: callbacks.append((args, kwargs)))
    job_id = "a" * 32
    job = {
        "job_id": job_id, "parent_job_id": "b" * 32, "job_type": "export",
        "export_type": "audio", "export_settings": {"format": "m4a"},
        "output_filename": "project-export-" + job_id + ".m4a",
        "release_id": 55,
    }
    assert _run_export_job(
        job, executor, tmp_path, "https://worker.test", "callback-secret",
        "owner", "private-media", "github-secret",
    ) == 0

    output_path, asset_name, content_type = uploaded[0]
    receipt = inspect_audio_export(output_path)
    assert asset_name == job["output_filename"]
    assert content_type == "audio/mp4"
    assert receipt["codec"] == "aac"
    assert receipt["duration_seconds"] > 1.5
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type",
         "-of", "json", str(output_path)],
        check=True, capture_output=True, text=True, timeout=30,
    )
    streams = json.loads(probe.stdout)["streams"]
    assert [item["codec_type"] for item in streams] == ["audio"]
    assert callbacks[-1][0][3] == "completed"



def test_project_render_receipt_is_attached_only_after_output_verification():
    from pathlib import Path
    runner_source = Path(__file__).parents[1] / "cloudflare" / "runner.py"
    source = runner_source.read_text(encoding="utf-8")
    running_marker = source.index('"Edit applied and saved as revision "')
    running_end = source.index("export_plan = {", running_marker)
    assert "quality_receipt=" not in source[running_marker:running_end]
    verified_output = source.index("render_receipt = inspect_render_output(output_path)")
    completion_receipt = source.index('quality_receipt={"media_type":"video", **render_receipt}')
    assert verified_output < completion_receipt
    assert completion_receipt < source.index("print(json.dumps(report));", completion_receipt)
