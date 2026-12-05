"""Stickman Studio v2 - Project format, migration, and cache management.

Handles:
  - brief.json, script.json, analysis.json, shots.json, assets.json
  - project.json (version + step status + caching hashes)
  - Migration from legacy .stk format
  - Atomic file writes so a crash never leaves a half-written file
"""