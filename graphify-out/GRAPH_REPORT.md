# Graph Report - 2026tubitak2204  (2026-12-22)

## Corpus Check
- 16 files · ~21,980 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 22 file(s) not represented in the graph (top: .xml 13, (none) 2, .properties 2)
- WARNING: 22 of 68 files seen (32%) have no supported extractor and are missing from this graph entirely. It may look complete while representing only part of the codebase.

## Summary
- 184 nodes · 364 edges · 14 communities (6 shown, 8 thin omitted)
- Extraction: 98% EXTRACTED · 2% INFERRED · 0% AMBIGUOUS · INFERRED: 8 edges (avg confidence: 0.85)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `4f28602b`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- main.py
- gen_voices.py
- face_mgmt.py
- MainActivity.kt
- FaceMemory
- Cam
- MainActivity
- update.sh
- interface
- interface

## God Nodes (most connected - your core abstractions)
1. `MainActivity` - 23 edges
2. `FaceMemory` - 19 edges
3. `handle_command()` - 17 edges
4. `enroll()` - 14 edges
5. `rename_face()` - 10 edges
6. `retrain()` - 10 edges
7. `backup_db()` - 9 edges
8. `delete_face()` - 9 edges
9. `rollback()` - 9 edges
10. `service_active()` - 9 edges

## Surprising Connections (you probably didn't know these)
- `delete_face()` --calls--> `FaceMemory`  [EXTRACTED]
  face_mgmt.py → face_memory.py
- `list_faces()` --calls--> `FaceMemory`  [EXTRACTED]
  face_mgmt.py → face_memory.py
- `rename_face()` --calls--> `FaceMemory`  [EXTRACTED]
  face_mgmt.py → face_memory.py
- `retrain()` --calls--> `FaceMemory`  [EXTRACTED]
  face_mgmt.py → face_memory.py
- `main()` --calls--> `FaceMemory`  [EXTRACTED]
  main.py → face_memory.py

## Import Cycles
- None detected.

## Communities (14 total, 8 thin omitted)

### Community 0 - "main.py"
Cohesion: 0.11
Nodes (11): emotion_probs(), find_face(), handle_cam(), init_emotion(), _join_wavs(), log(), main(), _play_cmd() (+3 more)

### Community 1 - "gen_voices.py"
Cohesion: 0.20
Nodes (8): main(), post_process(), synth_edge(), synth_piper(), synth_single(), connect(), _run(), scan()

### Community 2 - "face_mgmt.py"
Cohesion: 0.14
Nodes (19): handle_command(), _resp_err(), _resp_ok(), serve(), backup_db(), delete_face(), list_backups(), list_faces() (+11 more)

### Community 4 - "FaceMemory"
Cohesion: 0.15
Nodes (5): capture(), download_models(), enroll_folder(), FaceMemory, enroll()

### Community 8 - "interface"
Cohesion: 0.33
Nodes (5): interface, display_name, short_description, policy, allow_implicit_invocation

### Community 9 - "interface"
Cohesion: 0.33
Nodes (5): interface, display_name, short_description, policy, allow_implicit_invocation

## Knowledge Gaps
- **8 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `FaceMemory` connect `FaceMemory` to `main.py`, `face_mgmt.py`?**
  _High betweenness centrality (0.095) - this node is a cross-community bridge._
- **Are the 2 inferred relationships involving `enroll()` (e.g. with `.add()` and `.save()`) actually correct?**
  _`enroll()` has 2 INFERRED edges - model-reasoned connections that need verification._
- **Should `main.py` be split into smaller, more focused modules?**
  _Cohesion score 0.11083743842364532 - nodes in this community are weakly interconnected._
- **Why does `Cam` connect `Cam` to `main.py`?**
  _High betweenness centrality (0.038) - this node is a cross-community bridge._
- **Should `face_mgmt.py` be split into smaller, more focused modules?**
  _Cohesion score 0.13968253968253969 - nodes in this community are weakly interconnected._
- **Why does `MainActivity` connect `MainActivity` to `MainActivity.kt`?**
  _High betweenness centrality (0.035) - this node is a cross-community bridge._
- **Should `MainActivity.kt` be split into smaller, more focused modules?**
  _Cohesion score 0.06881720430107527 - nodes in this community are weakly interconnected._