// Start the app's own loopback server, the way a person's first run starts it.
//
// `python -m drishti.client --practice --no-open` is the client's own entry point for
// the practice canvas: it builds the same SetupServer the first-run page uses, serves
// it on a random loopback port behind a random token, prints the address, and waits for
// the canvas to be finished. The URL is read from that printed line rather than
// assembled here, because the token is the server's to choose and a second copy of the
// address would be a guess.
//
// DRISHTI_HOME points at a temp folder: the practice writes practice.json into the data
// folder, and a runner's own profile must not be the one it writes to.

import { spawn } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
export const ROOT = resolve(HERE, "..", "..");

const ADDRESS = /^practice:\s+(\S+)\s*$/m;

export async function startPractice({ seconds = 180, timeoutMs = 90_000 } = {}) {
  const python = process.env.DRISHTI_PYTHON || "python3";
  const home = mkdtempSync(join(tmpdir(), "drishti-app-"));
  const child = spawn(
    python,
    ["-m", "drishti.client", "--practice", "--no-open", "--practice-json", "--seconds", String(seconds)],
    {
      cwd: ROOT,
      env: {
        ...process.env,
        PYTHONPATH: join(ROOT, "src"),
        DRISHTI_HOME: home,
        PYTHONUNBUFFERED: "1",
        PYTHONIOENCODING: "utf-8",
      },
      stdio: ["ignore", "pipe", "pipe"],
    },
  );

  let out = "";
  let err = "";
  child.stdout.setEncoding("utf8");
  child.stderr.setEncoding("utf8");
  child.stderr.on("data", (chunk) => {
    err += chunk;
  });

  const url = await new Promise((resolveUrl, rejectUrl) => {
    const timer = setTimeout(() => {
      rejectUrl(new Error(`the practice server never printed its address in ${timeoutMs}ms.\nstderr:\n${err}`));
    }, timeoutMs);
    child.stdout.on("data", (chunk) => {
      out += chunk;
      const found = ADDRESS.exec(out);
      if (found) {
        clearTimeout(timer);
        resolveUrl(found[1]);
      }
    });
    child.on("exit", (code) => {
      clearTimeout(timer);
      rejectUrl(new Error(`the practice server exited (${code}) before printing its address.\nstderr:\n${err}`));
    });
  });

  const origin = new URL(url).origin;

  return {
    url,
    // The first-run page is the same server, at its own token's root.
    setupUrl: url.replace(/practice$/, ""),
    origin,
    child,
    stdout: () => out,
    stderr: () => err,
    // The record the server prints when the canvas is finished, and its exit code.
    async finished(afterMs = 60_000) {
      if (child.exitCode === null) {
        await new Promise((done, fail) => {
          const timer = setTimeout(() => fail(new Error(`the practice server did not exit in ${afterMs}ms.\nstdout:\n${out}`)), afterMs);
          child.on("exit", () => {
            clearTimeout(timer);
            done();
          });
        });
      }
      const start = out.indexOf("{");
      const end = out.lastIndexOf("}");
      let record = null;
      if (start !== -1 && end > start) {
        record = JSON.parse(out.slice(start, end + 1));
      }
      return { code: child.exitCode, record, stdout: out, stderr: err };
    },
    async stop() {
      if (child.exitCode === null) {
        child.kill("SIGTERM");
        await new Promise((done) => {
          const timer = setTimeout(() => {
            child.kill("SIGKILL");
            done();
          }, 5000);
          child.on("exit", () => {
            clearTimeout(timer);
            done();
          });
        });
      }
    },
  };
}
