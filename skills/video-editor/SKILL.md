---
name: video-editor
when: cut this video, trim this video, first 20 seconds cut chey, join these videos, add captions, make it vertical, export this video, video edit
needs: ffmpeg
steps:
  - probe the clip so its real length and size are known
  - say what the edit will do, and the file it will produce
  - the ffmpeg edit runs
  - check the file that came out matches what was asked
---
# Personal video editor

Editing is a place where a silent wrong result is expensive: a cut that lost the
wrong 20 seconds is his footage gone. So the edit is described before it runs, and
the result is checked after.

1. `drishti.video.probe` the clip first. Never cut against a guessed length: a
   "first 20 seconds" on a 12-second clip has to fail before it runs, with the real
   length in the message.
2. `drishti.video.plan_edit` turns the instruction into the ffmpeg arguments. It
   understands cut/trim (first N seconds, or a range), join, captions, vertical,
   and export. Anything else gets a list of what it can do, not a guess.
3. Show the plan (`EditPlan.render()`) when the edit is not obvious, then run it.
4. `drishti.video.run` executes and probes the output. Compare the length that came
   out with the length that was asked for, and say both. A 20-second result when 2
   were asked for is a failure to report, not a success to narrate.
5. Captions are burned in from a transcript the brain or the user supplies. **Never
   invent a transcript**: a guessed line on a video is the same failure as a guessed
   dose on a label. Without words, ask for them.
6. Say what changed, in one line, with the numbers: "cut 3.0s to 2.0s, wrote
   clip-cut.mp4".

## Does not handle

- An edit it has no plan for (a colour grade, a transition, a mask): say which edits it can
  do, rather than running a filter it guessed at.
- Captions without a transcript: ask for the words, or for a subtitle file. A guessed line
  burned into a video cannot be taken back out.
- A clip that is still being recorded or copied (the length keeps changing): wait for the
  file to settle, and say so if it never does.
