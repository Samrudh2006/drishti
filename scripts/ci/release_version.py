"""Whether the exe a release publishes is the version its tag names.

WHY THIS IS A MODULE AND NOT THREE LINES INSIDE THE STEP.

Windows returns a program's `FileVersion` as a fixed-width string. The 0.2.0 installer
writes `0.2.0`, and `(Get-Item ...).VersionInfo.FileVersion` reads it back as `0.2.0`
followed by fifteen spaces - twenty characters, always. On 2026-12-20 the publish step
compared that string to the tag's version with `-ne`, so the first tag this repository
ever tried to publish from died on the last step with:

    the exe is version '0.2.0               ' and the tag is 'v0.2.0'

The number was right and the padding was the whole disagreement. The step that installs
the exe had passed minutes earlier, because it trims before comparing and then checks the
program's own output with a substring match. Two checks reading one version in two
different ways is how a release fails on its final step with a message that reads like a
`v`-prefix problem.

So the comparison lives here, once. The workflow calls this file and the tests call this
file, so there is no copy to drift:

    python scripts/ci/release_version.py --file-version "0.2.0               " --tag v0.2.0

Trimming is not a loosening. `0.2.1` against `v0.2.0` is still refused, and
`tests/test_release_version.py` holds both directions, because a check that accepts
everything is a check that was deleted while it still looked present.

Exit 0 means the exe and the tag name the same version. Exit 1 means they do not, and the
one line printed is the sentence the step throws.
"""

from __future__ import annotations

import argparse
import sys


def version_named_by(tag: str) -> str:
    """The version a tag names: `v0.2.0` -> `0.2.0`, and a stray space either side goes."""
    trimmed = tag.strip()
    if trimmed[:1] in ("v", "V"):
        trimmed = trimmed[1:]
    return trimmed.strip()


def same_version(file_version: str, tag: str) -> bool:
    """Whether the exe's own version string and the tag name one version.

    Both sides are trimmed because the padding on the left is Windows' fixed-width
    resource format and the padding on the right would be a typo, and neither changes
    which version a person is being handed.
    """
    return file_version.strip() == version_named_by(tag)


def mismatch_line(file_version: str, tag: str) -> str:
    """What the step throws when they disagree.

    The raw, untrimmed string is quoted on purpose: it is what makes padding visible to
    the next person who reads the log instead of guessing at a `v` prefix. The tag side
    names the version it was compared against, not the tag itself, because the tag's `v`
    is never the thing being compared.
    """
    return f"the exe is version '{file_version}' and the tag names '{version_named_by(tag)}'"


def verdict_line(file_version: str, tag: str) -> str:
    return f"the exe says {file_version.strip()} and the tag names {version_named_by(tag)}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument(
        "--file-version", required=True, help="VersionInfo.FileVersion, untrimmed, as Windows returns it"
    )
    parser.add_argument("--tag", required=True, help="the tag being published, such as v0.2.0")
    args = parser.parse_args(argv)

    if same_version(args.file_version, args.tag):
        print(verdict_line(args.file_version, args.tag))
        return 0
    print(mismatch_line(args.file_version, args.tag))
    return 1


if __name__ == "__main__":
    sys.exit(main())
