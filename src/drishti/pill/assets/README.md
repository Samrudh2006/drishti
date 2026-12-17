# The pill's artwork

Every image here is Samrudh's own, placed as drawn. Nothing is traced, rebuilt,
recoloured, sharpened, reshaped or animated: where a size is wrong the size
changes, never the drawing.

## drishti-tile.png - the header mark

His app icon: his eye on his white rounded square. Taken from the right half of
the screenshot he sent on 17 Dec 2026 (the 48px icon), cropped to the tile's own
square and masked to its rounded corners. The header draws it at 36px, and at
48px on a 125% display, which is the size he named for it.

## state-<name>.png - the seven state marks

The set he generated for the pill's states, from the sheet he sent on 17 Dec 2026
(seven eyes on a checkerboard). Sliced one per state in the order he wrote them:

| file | state | what his drawing is |
| --- | --- | --- |
| `state-hold.png` | hold | the eye at rest, pupil centred |
| `state-listen.png` | listen | a marigold ring around the iris |
| `state-confirm.png` | confirm | the lid lowered, the iris to the right |
| `state-say.png` | say | the lid half down, the iris brighter |
| `state-plan.png` | plan | an arc above the lid |
| `state-stopped.png` | stopped | two bars in the pupil |
| `state-error.png` | error | a red-rust rim and a broken arc |

The checkerboard in his sheet is a transparency indicator, not a background: it
is keyed out by a flood fill from the border through neutral greys, so the cream
sclera (which is not neutral) survives. Every transparent pixel is then given its
nearest opaque neighbour's colour before any downscale, so a 20px row mark
averages artwork colour and never a grey checker square. All seven are cropped
to the same drawn width, 460px, and centred on a 506px transparent square, so
they keep their relative size and their own aspect: his eye is wider than it is
tall and the box fits it rather than stretching it.

Checked at 20, 26 and 36px on the panel's ink and on white: no halo, no grid,
no clipped lid. Do not scale above 460px wide: past that it is a photograph of
his drawing and the softness is the JPEG's.
