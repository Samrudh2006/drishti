import { createHash } from 'node:crypto';
import { readdirSync } from 'node:fs';
import { extname } from 'node:path';
import { expect, test } from '@playwright/test';

const files = readdirSync(new URL('../../docs/', import.meta.url), { withFileTypes: true })
  .filter(entry => entry.isFile() && entry.name.endsWith('.html'))
  .map(entry => entry.name).sort();
if (!files.includes('index.html')) throw new Error('docs/index.html was not found');
const textExtensions = new Set(['.css', '.js', '.json', '.html', '.webmanifest', '.svg', '.txt']);

// The star count and the footer date are deliberately fixed, not masked. The
// rest of the page and all its resources are served by the actual docs tree.
test.beforeEach(async ({ page }) => {
  await page.clock.setFixedTime(new Date('2026-12-17T12:00:00Z'));
  await page.route('https://api.github.com/repos/Samrudh2006/drishti', route =>
    route.fulfill({ json: { stargazers_count: 0 } }));
});

async function visit(page, file) {
  const response = await page.goto('/' + file);
  expect(response?.status(), file).toBe(200);
  await page.evaluate(() => document.fonts.ready);
}

// A screenshot is only worth comparing if the page has stopped moving. The
// reveal observer and the How-it-works section that locks its own height both
// settle after load, and a shot taken before that caught a different page from
// the one the baseline holds - which is a flake in the check, not a regression
// in the site. So wait for the work to finish rather than sleeping long enough
// to cover it: every image decoded, fonts loaded, no finite animation still
// running, and a layout that has held the same size for two frames.
async function settle(page) {
  await page.evaluate(async () => {
    const frame = () => new Promise(resolve => requestAnimationFrame(() => resolve()));
    if (document.readyState !== 'complete') {
      await new Promise(resolve => window.addEventListener('load', resolve, { once: true }));
    }
    await document.fonts.ready;
    await Promise.all(Array.from(document.images, img => img.decode().catch(() => {})));

    // Infinite animations are cancelled by toHaveScreenshot, so they cannot
    // make the shot unstable; a finite one still running can.
    const moving = () => document.getAnimations().filter(animation => {
      if (animation.playState !== 'running') return false;
      const timing = animation.effect?.getComputedTiming?.();
      return !timing || timing.endTime !== Infinity;
    });

    for (let i = 0; i < 180 && moving().length; i++) await frame();

    const size = () => `${document.documentElement.scrollHeight}x${document.documentElement.scrollWidth}`;
    let last = size();
    let steady = 0;
    for (let i = 0; i < 180 && steady < 2; i++) {
      await frame();
      const now = size();
      if (now === last) steady += 1;
      else { steady = 0; last = now; }
    }
  });
}

for (const file of files) {
  test.describe(file, () => {
    test('loads with HTTP 200 and every asset resolves at its stamped URL', async ({ page, request }) => {
      const failures = [];
      page.on('requestfailed', req => failures.push(`${req.url()} ${req.failure()?.errorText}`));
      page.on('response', res => {
        if (res.status() >= 400) failures.push(`${res.url()} HTTP ${res.status()}`);
      });
      page.on('pageerror', error => failures.push(error.message));
      await visit(page, file);

      const refs = await page.evaluate(() => {
        const cssRefs = css => [...css.matchAll(/url\(\s*['"]?([^\s'"()]+)['"]?\s*\)/g)].map(match => match[1]);
        const attrs = (selector, attr) => Array.from(document.querySelectorAll(selector), el => el.getAttribute(attr));
        return [
          ...attrs('img[src], script[src], video[src], audio[src], source[src], iframe[src], track[src]', 'src'),
          ...attrs('video[poster]', 'poster'),
          ...attrs('link[href]:is([rel~="stylesheet"],[rel~="icon"],[rel~="apple-touch-icon"],[rel~="manifest"],[rel~="preload"],[rel~="modulepreload"])', 'href'),
          ...[...document.querySelectorAll('style')].flatMap(el => cssRefs(el.textContent)),
          ...attrs('[style]', 'style').flatMap(cssRefs),
          ...attrs('meta[property$=":image"][content]', 'content'),
          ...attrs('[srcset]', 'srcset').flatMap(value => value.split(',').map(item => item.trim().split(/\s+/)[0])),
        ];
      });
      const pending = refs.map(ref => new URL(ref, page.url()));
      const seen = new Set();
      while (pending.length) {
        let url = pending.pop();
        if (!['http:', 'https:'].includes(url.protocol)) continue;
        // Social preview URLs on the production host refer to these same bytes.
        if (url.hostname === 'drishti-windows.pages.dev') {
          url = new URL(url.pathname + url.search, page.url());
        }
        url.hash = '';
        if (seen.has(url.href)) continue;
        seen.add(url.href);
        const response = await request.get(url.href, { timeout: 10_000 });
        expect(response.status(), url.href).toBe(200);
        const ext = extname(url.pathname);
        const bytes = await response.body();
        expect(bytes.length, `${url.href} is empty`).toBeGreaterThan(0);
        const local = url.origin === new URL(page.url()).origin;
        if (local && (url.pathname.startsWith('/assets/') || url.searchParams.has('v'))) {
          const input = textExtensions.has(ext) ? bytes.toString('utf8').replaceAll('\r\n', '\n') : bytes;
          const stamp = createHash('sha256').update(input).digest('hex').slice(0, 8);
          expect(url.searchParams.get('v'), `asset stamp for ${url.pathname}`).toBe(stamp);
        }
        if (local && ext === '.css') {
          for (const [, ref] of bytes.toString().matchAll(/url\(\s*['"]?([^\s'"()]+)['"]?\s*\)/g)) {
            pending.push(new URL(ref, url));
          }
        }
        if (local && ext === '.webmanifest') {
          for (const { src } of JSON.parse(bytes).icons ?? []) pending.push(new URL(src, url));
        }
      }
      expect(failures).toEqual([]);
    });

    test('links resolve and local fragments name an existing ID', async ({ page, request }, info) => {
      await visit(page, file);
      const from = page.url();
      const links = await page.locator('a[href]').evaluateAll(anchors => anchors.map(a => ({
        href: a.getAttribute('href'), chrome: Boolean(a.closest('nav, footer')), download: a.hasAttribute('download'),
      })));
      const checked = new Set();
      if (file === 'index.html') {
        expect(links.some(link => link.download), 'homepage has a direct download link').toBe(true);
      }
      for (const { href, chrome, download } of links) {
        const url = new URL(href, from);
        if (!['http:', 'https:'].includes(url.protocol)) continue;
        const local = url.origin === new URL(from).origin;
        // External citations in article copy are editorial references, not site
        // navigation. Verify live nav/footer links once, not in both viewports.
        const githubReleaseAsset = url.hostname === 'github.com' && /^\/[^/]+\/[^/]+\/releases\/download\/[^/]+\/[^/]+$/.test(url.pathname);
        const assetDownload = download || githubReleaseAsset;
        if (!local && ((!chrome && !assetDownload) || info.project.name !== 'desktop')) continue;
        if (checked.has(url.href)) continue;
        checked.add(url.href);
        if (assetDownload) {
          // Follow release redirects but never download the installer in CI.
          const response = await request.head(url.href, { timeout: 15_000 });
          expect(response.status(), `download ${href} from ${file}`).toBe(200);
          expect(response.headers()['content-type'] ?? '', `download ${href} must not be an HTML page`).not.toMatch(/text\/html/i);
        } else if (!local || !url.hash) {
          const response = await request.get(url.href, { timeout: 12_000 });
          expect(response.ok(), `${href} returned HTTP ${response.status()} from ${file}`).toBeTruthy();
        } else {
          if (url.pathname !== new URL(page.url()).pathname || url.search !== new URL(page.url()).search) {
            const response = await page.goto(url.href);
            expect(response?.status(), `${href} from ${file}`).toBe(200);
          }
          const id = decodeURIComponent(url.hash.slice(1));
          expect(await page.evaluate(id => Boolean(document.getElementById(id)), id), `${href} from ${file}`).toBe(true);
        }
      }
    });

    test('images have alt attributes, controls have names and headings do not skip levels', async ({ page }) => {
      await visit(page, file);
      await expect(page.locator('img:not([alt])'), 'decorative images need explicit alt=""').toHaveCount(0);
      const controls = page.locator('input:not([type=hidden]), select, textarea, button');
      for (const control of await controls.all()) {
        if (await control.isVisible() && await control.getAttribute('aria-hidden') !== 'true') {
          await expect(control).toHaveAccessibleName(/\S/);
        }
      }
      await expect(page.getByRole('heading', { level: 1 })).toHaveCount(1);
      // Use the actual accessibility tree role, so hidden panels are excluded.
      const levels = await page.getByRole('heading').evaluateAll(nodes =>
        nodes.map(el => Number(el.getAttribute('aria-level') ?? el.tagName.slice(1))));
      expect(levels[0], `headings in ${file}`).toBe(1);
      for (let i = 1; i < levels.length; i++) {
        expect(levels[i] - levels[i - 1], `heading jump ${levels[i - 1]} → ${levels[i]} in ${file}`).toBeLessThanOrEqual(1);
      }
    });

    test('content fits, layout blocks do not overlap and comparison cells stack on mobile', async ({ page }, info) => {
      await visit(page, file);
      if (info.project.name === 'mobile') {
        const toggle = page.getByRole('button', { name: 'Menu', exact: true });
        if (await toggle.count() && await toggle.isVisible()) {
          await toggle.click();
          await expect(toggle).toHaveAttribute('aria-expanded', 'true');
        }
      }
      const errors = await page.evaluate(({ mobile, viewportWidth }) => {
        const errors = [];
        const width = document.documentElement.clientWidth;
        if (width !== viewportWidth) errors.push(`layout viewport width ${width} differs from requested ${viewportWidth}`);
        const scrollWidth = Math.max(document.documentElement.scrollWidth, document.body.scrollWidth);
        if (scrollWidth > width + 1) errors.push(`page width ${scrollWidth} > viewport ${width}`);
        const bounds = el => el.getBoundingClientRect();
        const overlaps = (a, b) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 &&
          Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1;
        const checkPairs = (nodes, description) => {
          const rects = [...nodes].map(bounds).filter(box => box.width && box.height);
          for (const [i, a] of rects.entries()) {
            if (rects.slice(i + 1).some(b => overlaps(a, b))) errors.push(`${description}: element ${i + 1} overlaps its neighbour`);
          }
        };
        checkPairs(document.querySelectorAll('main > section, body > footer'), 'page sections');
        for (const nav of document.querySelectorAll('nav')) checkPairs(nav.querySelectorAll('a'), 'navigation');
        for (const [i, table] of [...document.querySelectorAll('table')].entries()) {
          const label = `table ${i + 1}`;
          const scroller = table.closest('.tablewrap');
          if (mobile && scroller && scroller.scrollWidth > scroller.clientWidth + 1) errors.push(`${label} scrolls sideways`);
          if (mobile && table.matches('table.wide')) {
            if (getComputedStyle(table.tHead).display !== 'none') errors.push(`${label}: desktop heading row still shown`);
          }
          const columnLabels = new Map();
          for (const [j, row] of [...table.tBodies].flatMap(body => [...body.rows]).entries()) {
            const rowLabel = `${label}, row ${j + 1}`;
            const cells = [...row.cells];
            checkPairs(cells, rowLabel);
            if (!mobile || !table.matches('table.wide')) continue;
            const rowBox = bounds(row);
            for (const [k, cell] of cells.entries()) {
              const cellLabel = `${rowLabel}, cell ${k + 1}`;
              const box = bounds(cell);
              const prev = cells[k - 1];
              if (getComputedStyle(cell).display !== 'block' || (prev && box.top < bounds(prev).bottom - 1) ||
                  box.left < rowBox.left - 1 || box.right > rowBox.right + 1 || box.right > width + 1) {
                errors.push(`${cellLabel}: not a contained, vertically stacked block`);
              }
              if (cell.tagName === 'TH') continue;
              const textLabel = cell.dataset.label?.trim();
              const pseudo = getComputedStyle(cell, '::before');
              if (!table.tHead.rows[0].cells[k]?.textContent.trim() || !textLabel ||
                  pseudo.display !== 'block' || pseudo.content !== JSON.stringify(textLabel)) {
                errors.push(`${cellLabel}: no visible column label above the value`);
              }
              if (columnLabels.has(k) && columnLabels.get(k) !== textLabel) {
                errors.push(`${cellLabel}: label differs from the other rows in this column`);
              }
              columnLabels.set(k, textLabel);
              // Check text fragments (including inline code), not only the cell
              // box. A long inline filename can otherwise escape its card.
              const walker = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
              while (walker.nextNode()) {
                const range = document.createRange();
                range.selectNodeContents(walker.currentNode);
                if ([...range.getClientRects()].some(text => text.right > box.right + 1 || text.left < box.left - 1)) {
                  errors.push(`${cellLabel}: text extends past its block`);
                  break;
                }
              }
            }
          }
        }
        return errors;
      }, { mobile: info.project.name === 'mobile', viewportWidth: page.viewportSize().width });
      expect(errors).toEqual([]);
    });

    // compare.html is about 39,000px tall on desktop. A full-page capture at
    // deviceScaleFactor 1 needs roughly 224 MB of bitmap on top of everything else, and
    // this runner's 1,992 MiB could not finish it: the browser was killed three times.
    // Desktop therefore captures compare.html at half scale - the same page compared
    // against the same page, at a quarter of the pixels - and every other page keeps
    // full scale. Mobile is a 430px viewport and never needed it.
    const fullPageScreenshot = projectName => {
      test('matches the committed full-page screenshot', async ({ page }, info) => {
        test.skip(info.project.name !== projectName, `${projectName} capture`);
        await visit(page, file);
        await expect(page.locator('[data-reveal]:not(.is-in)')).toHaveCount(0);
        await settle(page);
        // A baseline may only be captured from a page whose images arrived. The
        // desktop index baseline was once taken before four cards and a logo had
        // loaded, which made a broken page the standard and left the check
        // comparing two blank pages while it reported green.
        const missing = await page.evaluate(() => Array.from(document.images)
          .filter(img => !img.complete || img.naturalWidth === 0)
          .map(img => img.currentSrc || img.src));
        expect(missing, `${missing.length} image(s) never decoded: ${missing.join(', ')}`).toEqual([]);
        await expect(page).toHaveScreenshot(file.replace(/\.html$/, '.png'), {
          timeout: 35_000, fullPage: true, animations: 'disabled', caret: 'hide', threshold: 0.15,
        });
      });
    };

    test.describe('full-page screenshot', () => {
      test.describe('desktop', () => {
        test.use({ deviceScaleFactor: file === 'compare.html' ? 0.5 : 1 });
        fullPageScreenshot('desktop');
      });
      test.describe('mobile', () => {
        fullPageScreenshot('mobile');
      });
    });
  });
}
