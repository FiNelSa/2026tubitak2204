# Graph Report - 2026tubitak2204  (2026-12-21)

## Corpus Check
- cluster-only mode — file stats not available

## Summary
- 63 nodes · 104 edges · 8 communities (3 shown, 5 thin omitted)
- Extraction: 98% EXTRACTED · 2% INFERRED · 0% AMBIGUOUS · INFERRED: 2 edges (avg confidence: 0.85)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `19ccc31d`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- Community 0
- Community 1
- Community 2
- Community 3
- Community 4
- Community 5
- Community 6
- Community 7

## God Nodes (most connected - your core abstractions)
1. `FaceMemory` - 9 edges
2. `main()` - 8 edges
3. `Cam` - 7 edges
4. `handle_cam()` - 6 edges
5. `capture()` - 5 edges
6. `_play_cmd()` - 5 edges
7. `enroll_folder()` - 5 edges
8. `init_emotion()` - 4 edges
9. `log()` - 4 edges
10. `main()` - 4 edges

## Surprising Connections (you probably didn't know these)
- `main()` --calls--> `FaceMemory`  [EXTRACTED]
  main.py → face_memory.py

## Import Cycles
- None detected.

## Communities (8 total, 5 thin omitted)

### Community 0 - "Community 0"
Cohesion: 0.21
Nodes (7): emotion_probs(), find_face(), handle_cam(), init_emotion(), log(), main(), system_stopping()

### Community 1 - "Community 1"
Cohesion: 0.30
Nodes (4): main(), post_process(), synth_edge(), synth_piper()

### Community 3 - "Community 3"
Cohesion: 0.25
Nodes (4): _join_wavs(), _play_cmd(), say_blocking(), speak()

## Knowledge Gaps
- **5 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Cam` connect `Community 5` to `Community 0`?**
  _High betweenness centrality (0.179) - this node is a cross-community bridge._
- **Why does `FaceMemory` connect `Community 4` to `Community 0`, `Community 2`, `Community 6`?**
  _High betweenness centrality (0.174) - this node is a cross-community bridge._
- **Why does `main()` connect `Community 0` to `Community 3`, `Community 4`, `Community 5`?**
  _High betweenness centrality (0.050) - this node is a cross-community bridge._