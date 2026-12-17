"""Acting on the computer: the events, the backend that posts them, the executor.

Nothing in here decides *what* to do - that is the brain's job, and the safety
gate's. This package is the hand: it turns a validated command into OS input
(mouse, keys, a typed line), either for real through the platform backend or into
a dry-run record a test can read. `interrupt` is the other direction: the person
touching the keyboard or the mouse ends the task, and injected input never does.

Kept as a namespace with no imports of its own, so a caller can take one piece
(`act.executor`, `act.ax`, `act.interrupt`) without pulling in the Windows-only
parts.
"""
