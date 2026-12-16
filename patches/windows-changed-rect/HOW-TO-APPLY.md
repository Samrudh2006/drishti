# Sending the changed rectangle from the Windows client

Status: proposed, not compiled here. Nothing in the vendored tree calls it yet,
so the build is unchanged.

The gap: `clients/core/src/session.rs` sends `changed_rect: None` with every
frame, so the brain compares whole frames byte for byte
(`server/session.py:517`) and can only treat a frame as changed or not changed.
The brain already knows what to do with a rectangle (`brain/loop.py`,
`_small_change`): a change covering less than `replan_min_area` of the frame is
"nothing that matters moved", unless a window appeared or closed.

To finish it:

1. Add `changed_rect.rs` next to `clients/core/src/session.rs`, declare it in
   `clients/core/src/lib.rs`.
2. In the session, hold a `ChangedRect` and call
   `changed_rect.update(frame_bgra, width, height)` where the frame is packed
   for sending; put the result in the `changed_rect` field instead of `None`.
3. `cargo test -p freefall-client-core`, then the windows-latest e2e target.

The Python twin, `src/drishti/changed_rect.py`, is tested here and gives the
same answers: 32 px blocks, mean luma difference of 6 per block, bounding box in
frame pixels, `[]` for no change, `None` when the size changed. Its tests
include a check that `is_small` applies the brain's own rule, so the two sides
cannot drift apart silently.
