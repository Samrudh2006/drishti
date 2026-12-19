# Data provenance and licence

This is a generated research benchmark, not telemetry and not screenshots of any user or third-party app. No internet screenshot, proprietary UI asset, brand, dataset, or font icon is used. The project does not bundle executables or font binaries.

| Scope | Origin | Licence / notice |
| --- | --- | --- |
| Layout source, original vector icons, control annotations and captured benchmark frames | Original `render.tcl` + `capture.py` in Drishti; rendered in a dedicated Xvfb display | MIT, the repository's `LICENSE` (Samrudh Dwivedula). The toolkit and font notices below are retained separately. |
| Toolkit visuals | Tcl/Tk 8.6, plain Tk widgets and canvas with project-authored shapes; no third-party theme | Tk permissive licence, `TK-NOTICE.txt` (installed distribution copyright and licence). |
| Rendered text | Installed unmodified DejaVu Sans, regular and bold | Bitstream Vera permissive font licence; DejaVu changes are public domain. See `DEJAVU-NOTICE.txt`. |
| OCR reference (inference only, not a data source) | Local Tesseract and installed English trained data | Apache-2.0. No weights or runtime are redistributed with this benchmark. |

The coordinate convention is half-open pixel boxes `[left, top, right, bottom]`, relative to the captured screenshot. Text rectangles, controls, exact native widget placement, and canvas hit boxes are recorded independently of the pixels. A clipped box is the visible portion only; `visible_fraction` records how much of the full control remains. Disabled targets and unqualified duplicate labels must abstain. The `first` and `second` qualifiers for the left-to-right duplicate buttons disambiguate them.

Any additional real-app cohort needs documented permission/licence, redaction, exact annotation review and an independent split before it joins this benchmark. Do not mix it into the generated test score.
