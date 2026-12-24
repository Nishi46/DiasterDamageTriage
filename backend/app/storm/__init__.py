"""Feature 9, phase 3: the storm replay.

`generate`, `checks` and `types` are pure (no database imports); `submit`, `processes` and the
runner reach the system only through the intake API, the worker processes and
`StormRepository`.
"""
