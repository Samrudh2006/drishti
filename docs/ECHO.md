# Self-voice rejection

Drishti speaks through the same room its microphone is in. Barge-in stops an
action the moment speech starts, so without this the first thing a talking
assistant does is interrupt itself. This is the gate that decides whether the
speech the microphone heard is a person or our own voice coming back.

## What was there before

Nothing. On 17 Dec the tree had:

- `voice/turns.py` `BargeIn`, a pure state machine for cancel-versus-resume,
  well tested, and **not constructed anywhere in `src/`**. Grep for `BargeIn`
  outside its module and its test: no hits.
- `audio/vad.py` and `voice/stream.py`: level detectors. `EnergyVad` answers
  "speech started" from loudness alone and knows nothing about what the machine
  is playing.
- No reference signal, no self-voice rejection, no half-duplex guard.
  `media.now_playing` is the user's own media player; `PillModel.muted` is a
  person closing the microphone by hand.

So the honest statement of the day before this: any energy was speech, whoever
made it.

## The gate

`voice/echo.py`.

- `Reference` keeps the PCM we actually handed to the speaker. Nothing guesses
  what we said; the reference is the bytes.
- `SelfVoiceGate.classify(pcm)` answers `silence`, `self` or `other` for the last
  half second of microphone:
  1. below the floor: silence;
  2. not playing: other;
  3. find the loopback delay that best lines the microphone up with our own
     output (searched, not assumed, up to 400 ms, on the signal decimated by 8 -
     the waveform survives a room, the loudness envelope barely moves);
  4. if our output explains the block, the leftover decides: a small residual is
     our echo, a large one is a person over it.
- `PersonVoice` is the single place that answers "is this a person": callers pass
  blocks and get the verdict, and `on_person` fires only for `other`.

Measured separation, 354 echo blocks and 108 person-over blocks:

| | alignment score | unexplained share |
|---|---|---|
| our own echo | 1.00 | 0.00 |
| a person over us | 0.51 - 0.78 | 0.63 - 0.75 |

## Measured before and after

Sixty of our own utterances played through a simulated echo path (delay 80-300 ms,
gain 0.2-0.4), then sixty real human utterances mixed over them. Both signals
streamed in 80 ms blocks with the reference growing as it plays.

| | before (energy) | after (gate) |
|---|---|---|
| our own voice falsely barging in | 60 of 60 | 0 of 60 |
| a person over us still heard | - | 60 of 60 |

This is a measurement of the gate, not of a laptop: the echo path is simulated
and the voice on our side is synthesized. Nobody has run this with a real speaker
and a real microphone yet.

## What it costs, stated plainly

- **The first half second of our own speech is not judged.** There is not yet a
  delay's worth of our audio behind the block to compare against, so the answer
  is "ours". A person who interrupts in that window is heard from the half-second
  mark, not before.
- **A room with a delay longer than 400 ms** is outside the search and will read
  as a person.
- **Music or noise we did not play** is a person as far as this gate is
  concerned, which is the safe direction: it interrupts rather than ignores.

## Which callers must use it

One execution path that verifies is the rule. Speech may start a turn only when
`PersonVoice` says `other`:

1. the barge-in machine, `voice/turns.py` `BargeIn.user_starts_speaking`;
2. the barge-in patch that cancels an in-flight action;
3. any future live path that starts a turn on a speech onset.

`BargeIn` having no caller is worth saying out loud: there are now two
speech-starts-an-interruption paths in the tree, the pure machine nothing
constructs and the live patch. Both must go through this gate.

## The wire

`BargeInGate(voice, barge)` is the call site: it takes microphone blocks, stays
quiet unless the assistant is speaking, and tells `BargeIn` the user started
speaking only when `PersonVoice` says `other`. A test drives the real `BargeIn`
through it twice: our own echo leaves `turn.interrupted` false, and a person over
us sets it true.

## The real audio stack, and why this is not yet a claim about a laptop

The before/after above is a **simulated** echo path. On 17 Dec I ran the same gate
against a real loopback: the utterance played through a 44.1 kHz PulseAudio sink
and captured at 16 kHz mono, which is what a sound card does. The result was not
the simulation's: our own voice read as a person in 5 of 5 clips (2-4 blocks out
of about ten each), while a person over it was still heard in 5 of 5.

That run is **inconclusive, not a pass and not a fail**. The harness advances the
reference in step with the recording by wall clock, and it does not prove that
the reference is aligned with the captured audio to within the 400 ms the gate
searches; a misaligned reference makes our own echo look like somebody else by
construction. What it does establish is the thing worth knowing before anyone
trusts the numbers: the real path resamples twice, so the microphone is not a
scaled copy of the reference, and the gate's waveform correlation is the part
most likely to weaken there.

Until a harness that proves its own alignment says otherwise, the honest claim is
narrow: the gate separates our echo from a person on a path where the echo is a
delayed, attenuated copy, and it is unproven on a path that also filters.

## The risk, named

**The waveform comparison is the part a filtered or resampled path is most likely
to break.** A caller on a real sound card is therefore not covered by the
simulated measurement above: the simulation keeps the waveform intact, and a
sound card does not.

So the gate now also compares loudness envelopes (`estimate_delay_env`,
`unexplained_env`), which a filter leaves almost untouched, and calls a block
ours when either comparison explains it. On the simulated set the envelope
changes nothing - 0 of 60 false, 60 of 60 person - because there the waveform
already explained everything.

## Where the real-path measurement stands

Three attempts on 17 Dec against a real PulseAudio loopback (44.1 kHz sink, 16 kHz
capture). The first two were the harness's fault and are recorded here because
the difference matters:

1. reference advanced by wall clock: our voice read as a person 5 of 5.
2. click-aligned, but the capture was read from a pipe after `parec` stopped: the
   pipe filled at about two seconds, `parec` blocked and was killed, and every
   "measurement" was of the first 1.8 s of the probe. Every clip produced the same
   pattern, which is how the bug showed itself.
3. the harness now proves itself before it scores anything: it plays two clearly
   different utterances and requires their block patterns to differ (they do:
   11 other / 5 self against 12 other / 7 self), it asserts the capture contains
   the whole probe, and it aligns the reference to a click it injected.

**The third attempt is the measurement, and it is a failure: our own voice read
as a person in 3 of 3 clips** (11 to 12 `other` blocks of the 16 that carried
audio; only about 5 were recognised as ours), while a person over us was heard in
3 of 3. On a path that resamples twice - which is what a sound card does - this
gate does not separate our echo from a person. The envelope comparison did not
save it.

So the honest summary of this document is: the gate separates our echo from a
person on a path where the echo is a delayed, attenuated copy, and **it does not
on a real loopback**. It is optional, defaults to off, and a caller that does not
pass it keeps the energy rule exactly, which is why it can land while this is
unfinished - but nothing may turn it on until it handles a filtered path.

The next thing to try is the comparison the wake word front end already uses: log
mel bands over a few hundred milliseconds, correlated in time, which is what
survives a filter and a resample. That is a build, not a tweak.

## The band comparison (built, measured, not yet passing)

The waveform comparison is exact and dies on a real sound card, which resamples
twice and filters; the envelope survives the filter but keeps only loudness, and
that is why our own echo came back as a person. The band comparison keeps the
spectrum: 16 log mel bands, 200-3400 Hz, 20 ms frames, 10 ms hop, delay found on
band energy over time so a resample cannot hide it, and the leftover measured per
band after a gain fit. `SelfVoiceGate(comparison="mel")` is the one a caller should
use; `comparison="waveform"` is kept because it is the exact comparison, and it is
not the one that passes a real sound card.

Measured with `/tmp/wk/scratch/echo_mel.py`, which scores both comparisons on the
same audio, with the self-test and the capture-contains-the-probe assertion
running first:

| path | our own echo called ours | a person over us heard |
| --- | --- | --- |
| simulated, echo through a 16k-44.1k-16k resample | mel 12/12, waveform 12/12 | mel 11/12, waveform 2/12 |
| real PulseAudio loopback, whole probe window | mel correlation 1.00, leftover 0.00 | mel correlation 0.84-0.90, leftover 0.49-0.58 |
| real PulseAudio loopback, block by block | mel 3/3, waveform 3/3 | mel 3/3, waveform 1/3 |

The block row was zero for our own echo until the harness fed the reference
correctly. The gate compares the microphone's last half second against the
reference's last half second plus a delay, so the reference has to include the
block being classified, the way a live engine hands it over as it plays. The
harness fed only the block before, which made the two half seconds cover
different audio; that is why our own echo was a person in every clip.

Two further corrections came out of the same measurements. The decision now runs
on the leftover alone: gating it on the correlation as well called a block ours in
which nothing at all was left unexplained. And the newest microphone samples are
dropped once playback has stopped, so the echo tail is compared against what we
actually played instead of arriving with no reference behind it.

Real loopback, block by block, per clip (160 ms blocks):

| clip | our own echo called a person, mel | waveform |
| --- | --- | --- |
| alone 1 | 2 of 16 audio blocks | 2 of 16 |
| alone 2 | 2 of 19 audio blocks | 1 of 19 |
| alone 3 | 2 of 16 audio blocks | 2 of 16 |
| a person over us, 1 | heard 31 of 35 blocks | 14 of 35 |
| a person over us, 2 | heard 24 of 28 blocks | 12 of 28 |
| a person over us, 3 | heard 68 of 73 blocks | 49 of 73 |

The band comparison hears a person over us roughly twice as often as the waveform
one, and its verdicts on a person are one continuous run (31, 24 and 68 blocks),
where the waveform comparison's are fragmented (runs of 1 to 7). It is still not
clean, and outnumbering is not the bar. Run through the real barge-in machine
(`voice/turns.py`), the two false blocks in each of the three echo clips are
consecutive, 320 ms, which is longer than the machine's own 250 ms minimum, so one
stray pair is enough to cancel an action. Measured, not reasoned about.

### The run rule, and what it costs

Our own echo produces two consecutive false blocks, 320 ms. A person produces
runs of 24 to 68 blocks. The gate therefore holds the verdict back: it says
"somebody else" only after 480 ms of consecutive unexplained speech, three blocks
at the live block size. The rule lives in the gate, so the barge-in machine's own
250 ms minimum is untouched. It is written in milliseconds, not in blocks, so it
does not move when a caller changes its block size.

Measured on the same three real echo clips and three real person-over-us clips,
through the actual barge-in machine (`voice/turns.py`):

| | without the rule | with the rule |
| --- | --- | --- |
| our own echo, 3 clips | 2 false blocks each | 0 blocks, 0 interrupts |
| a person over us, 3 clips | heard in 31, 24, 68 blocks | heard in 29, 22, 64 blocks, 3 interrupts |
| time from the person's first block to the interrupt | 2400 ms of audio | 2720 ms of audio |

**The rule adds 320 ms, measured from the same block streams, and it is the price
of our own voice never cancelling our own action.** A barge-in that lands 320 ms
later is the trade the product call accepted; our own voice cancelling an action
is not.

What this does not cover: the loopback is a null sink on one laptop, not a room
with a speaker and a microphone in it, and the two false blocks are still there
underneath the rule - they are quiet moments where our echo arrives at about half
the level we played. Removing them at the source is a separate, smaller build.

### Where it is on

The gate is on for the barge-in path and nowhere else. `server/session.py` builds
`PersonVoice(SelfVoiceGate(Reference(), comparison="mel", consecutive_other_ms=480))`
and hands it to the live agent, which feeds it every audio chunk it plays and asks
it about every chunk of microphone audio. Every other caller passes nothing, gets
`voice=None`, and keeps the energy rule it had before; a test asserts both halves.

Two things this does not yet prove, stated so nobody reads more into the numbers
than they carry:

- The loopback is a null sink on one laptop, not a room with a speaker and a
  microphone in it, so a real room is unproven. On the live client path the echo
  also includes the client's own playback latency, which the null sink does not
  have; the delay search covers up to 400 ms and nothing has measured where the
  client's echo actually lands.
- The two false blocks underneath the rule are still there, at quiet moments where
  our echo arrives at about half the level we played. Removing them at the source
  is a separate, smaller build and it is not started.
