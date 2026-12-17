# Site checks in Chromium

The suite serves the real `docs/` directory on loopback and discovers every
`.html` file at its top level. It checks each page at 1440×900 and 430×932.
The website workflow runs on Ubuntu 22.04 x64 and uploads the Playwright report,
image diffs and traces if a check fails. No hosted visual testing service is used.

From the repository root, on Ubuntu 22.04 x64 with Node 22 and Python 3:

```sh
cd tests/site
npm ci
npx playwright install --with-deps --only-shell chromium
npm test
```

`fonts-dejavu-core` must be installed. The browser version is locked by
`package-lock.json`; the site ships its own fonts and `fonts.conf` limits Linux
fallback to DejaVu. Use the same Linux environment to prepare screenshot changes.
To update the six full-page baselines after an intentional change:

```sh
npm test -- --grep 'matches the committed' --update-snapshots --workers 1
npm test
```

Review the PNG changes under `snapshots/desktop/` and `snapshots/mobile/` before
committing. Ordinary runs fail on a missing baseline; they do not create one.
The small browser suite checks:

- HTTP 200 for each explicitly named page (including `/404.html`), browser load
  errors, declared assets including responsive images and manifest icons, and
  the content hash behind each local `?v=` stamp. The local server does not test
  Cloudflare routing, redirects, cache headers or the hosted 404 status.
- All local HTML links and fragment IDs; external nav/footer links are tested
  live once at desktop width. Direct download links and GitHub release assets
  get HEAD requests, so the installer and portable zip are not downloaded. An
  outage at a linked site can fail this check.
  External citations in article copy are not part of the navigation check.
- Viewport fit, overlapping navigation links and top-level content blocks, plus
  the position of the comparison table cells and the visible column labels at
  430 px. Homepage scrollable code examples are intentionally allowed. Full-page
  image diffs cover other visual changes; this is not a universal overlap test.
- Explicit alt attributes (empty is correct for decorative images), accessible
  names for visible controls and one H1 with no skipped heading levels. This is
  not a full accessibility audit.

Screenshots fix the clock and return a fixture for the optional GitHub star
count; no layout regions are masked. The `test-results/` files do not belong in
Git. To prove the checks fail, temporarily break a local link, remove an `alt`
attribute, or change a background, then run the affected check without updating
snapshots. Revert your test changes afterward.
