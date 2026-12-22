"""Stale-face regression tests.

The running emo process loads faces.json once at startup; bt_server
(face_mgmt) rewrites that file on DELETE/RENAME/ROLLBACK. identify() must
pick up the new file without a process restart.
"""
import json
import sys
import types

import pytest

# face_memory imports cv2/numpy at module level; the reload logic under test
# needs neither the camera models nor OpenCV. Stub cv2 if unavailable so the
# suite runs on dev/CI boxes without Pi-only packages.
sys.modules.setdefault("cv2", types.ModuleType("cv2"))
try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:  # pragma: no cover - CI installs numpy
    HAS_NUMPY = False
    sys.modules.setdefault("numpy", types.ModuleType("numpy"))

import face_memory
from face_memory import FaceMemory


def _mem(tmp_path, monkeypatch, db):
    db_file = tmp_path / "faces.json"
    db_file.write_text(json.dumps(db), encoding="utf-8")
    monkeypatch.setattr(face_memory, "DB", db_file)
    mem = object.__new__(FaceMemory)  # skip __init__: no models/camera needed
    mem.db = db
    mem._db_stamp = mem._stamp()
    return mem, db_file


def test_reload_picks_up_delete(tmp_path, monkeypatch):
    mem, db_file = _mem(tmp_path, monkeypatch, {"Ali": [[1.0, 0.0]]})
    db_file.write_text(json.dumps({}), encoding="utf-8")  # Ali deleted by bt_server
    assert mem.reload_if_changed() is True
    assert mem.names() == []


def test_reload_picks_up_rename(tmp_path, monkeypatch):
    mem, db_file = _mem(tmp_path, monkeypatch, {"Ali": [[1.0, 0.0]]})
    db_file.write_text(json.dumps({"Veli": [[1.0, 0.0]]}), encoding="utf-8")
    assert mem.reload_if_changed() is True
    assert mem.names() == ["Veli"]


def test_no_change_no_reload(tmp_path, monkeypatch):
    mem, _ = _mem(tmp_path, monkeypatch, {"Ali": [[1.0, 0.0]]})
    assert mem.reload_if_changed() is False
    assert mem.names() == ["Ali"]


@pytest.mark.skipif(not HAS_NUMPY, reason="numpy not installed")
def test_identify_sees_renamed_face_without_restart(tmp_path, monkeypatch):
    mem, db_file = _mem(tmp_path, monkeypatch, {"Ali": [[1.0, 0.0]]})
    mem.embed = lambda frame, face: np.array([1.0, 0.0])
    db_file.write_text(json.dumps({"Veli": [[1.0, 0.0]]}), encoding="utf-8")
    assert mem.identify(None, None) == "Veli"
