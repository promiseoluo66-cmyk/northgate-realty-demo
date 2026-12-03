import hashlib
import shutil

import pytest

from scene3d import Scene3DValidationError, validate_scene3d, render_scene3d


def sample_scene():
    return {
        "schema_version": 1,
        "name": "Camera path test",
        "units": "meters",
        "coordinate_system": "right_handed_z_up",
        "width": 320,
        "height": 180,
        "fps": 12,
        "duration_frames": 12,
        "objects": [
            {"id": "cube-main", "type": "cube", "position": [0, 0, 0],
             "scale": [1, 1, 1], "color": [0.8, 0.2, 0.1, 1]},
            {"id": "sphere-side", "type": "sphere", "position": [2, 0, 0],
             "scale": [0.7, 0.7, 0.7], "color": [0.1, 0.4, 0.9, 1]},
        ],
        "camera_path": [
            {"frame": 1, "position": [0, -8, 3], "target": [0, 0, 0], "up": [0, 0, 1], "fov_deg": 50},
            {"frame": 12, "position": [2, -8, 3], "target": [0, 0, 0], "up": [0, 0, 1], "fov_deg": 50},
        ],
    }


def test_valid_scene_is_normalized_without_mutating_input():
    scene = sample_scene()
    original = __import__("copy").deepcopy(scene)
    normalized = validate_scene3d(scene)
    assert normalized == original
    assert normalized is not scene


@pytest.mark.parametrize("mutate", [
    lambda s: s.update(schema_version=2),
    lambda s: s.update(units="feet"),
    lambda s: s.update(width=99999),
    lambda s: s["objects"].append(dict(s["objects"][0])),
    lambda s: s["camera_path"].append(dict(s["camera_path"][0])),
    lambda s: s["camera_path"][0].update(position=[float("nan"), 0, 0]),
    lambda s: s["camera_path"][0].update(target=[0, -8, 3]),
    lambda s: s["camera_path"][0].update(up=[0, 8, -3]),
    lambda s: s["objects"][0].update(type="arbitrary_script"),
])
def test_invalid_scene_is_rejected(mutate):
    scene = sample_scene()
    mutate(scene)
    with pytest.raises(Scene3DValidationError):
        validate_scene3d(scene)


def test_blender_renders_real_camera_path_frames_and_mp4(tmp_path):
    if not shutil.which("blender") or not shutil.which("ffmpeg"):
        pytest.skip("Blender and FFmpeg are required for the real 3D integration test.")
    output = tmp_path / "camera-path.mp4"
    result = render_scene3d(sample_scene(), output)
    assert output.is_file() and output.stat().st_size > 1000
    assert result["frame_count"] == 12
    assert len(result["frame_sha256"]) == 12
    assert len(set(result["frame_sha256"])) > 1
    assert result["renderer"] == "blender"
    assert result["duration_seconds"] == pytest.approx(1.0, abs=0.1)
