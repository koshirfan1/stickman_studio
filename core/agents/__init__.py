"""Stickman Studio v2 agents: script -> story analysis + shot plan -> review.

AI only ever returns JSON. Everything is validated and repaired here before it is saved,
and an offline keyword planner keeps the pipeline working when no AI is available.
(Named `agents` because `core/ai.py` already exists as the provider layer.)
"""
SCHEMA_VERSION = 1
