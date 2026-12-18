# Install to first task, on a runner

The number a stranger actually wants: how long from installing Drishti to the first
thing it finished, and what it costs in memory while doing it. The comparison page
carries it as "not published". This is the measurement that publishes it, and the rules
it keeps so the number means something.

## What it measures, in the order a person meets it

`.github/workflows/windows-installer.yml`, step by step, on a GitHub-hosted
`windows-latest` runner:

| the part | how it is taken | where it lands |
| --- | --- | --- |
| the install | the silent install of the built installer, timed by the step that runs it and handed over as `DRISHTI_INSTALL_SECONDS` | `install_s` |
| the launch | the installed client started the way the Start menu starts it, no arguments, until its first-run page answers | `phases.launch_to_page_s` |
| the model | the page's own button (`api/pull`), timed until the page says the download finished | `phases.model_download_s` |
| the first task | one instruction through the page's own box (`api/say`), timed until the session's record holds a task that ended `done` or `planned` | `phases.first_task_s` |
| **install to first task** | `install_s` + `launch_to_first_task_s` | `phases.install_to_first_task_s` |
| the memory | the client's working set after the page, during the model, and with the task done; the brain's with the task done | `ram_mb.after_page`, `ram_mb.during_pull`, `ram_mb.after_first_task`, `ram_mb.brain` |

Every record carries `"where": "windows-latest runner"` and a note saying it is not a
person's laptop, and every phase that did not finish is `null` with the reason beside
it - never a zero, never an estimate.

## The model download is not part of the timed path any more

Two runs of this step failed on the download rather than on the app, the last of them
1.96 GB in, on a runner's network. The weights do not change between runs, so:

- the model tag is read from the page's own code (`LOCAL_PULL`), so the cache key cannot
  drift from what the page offers;
- `actions/cache/restore` puts the weights back before anything is timed, and
  `actions/cache/save` keeps them with `if: always()`, so a measurement that fails after
  the download does not make the next run pay for it again;
- a cache miss pulls with three attempts, which resumes rather than restarts because
  Ollama keeps the blobs it finished;
- the record says which of those happened: `model_present_before` is `cache` or `pulled`,
  and `pre_pull.download_s` carries the download that filled the cache **with the network
  it ran on**. A cache hit writes no download number at all, because a cache hit is not a
  download and a number that said it was would be the flattering kind.

So there are two honest sentences, and the page should carry the one it means:

- "install to first task, with the model already downloaded: **X s**, and **Y MB** while
  the task ran" - the product's own wait, which is what a person who followed the page's
  link to the model once then experiences;
- "the model itself: **Z GB in W s** on a GitHub runner's network" - a fact about a
  runner's bandwidth, not about a person's.

## What it does not prove

- **Not a laptop.** The runner is a shared 4-core machine with a 1024x768 desktop. Its
  disk, its network and its CPU are not a person's.
- **Not the model a person would choose.** The page's free local model is what the flow
  downloads, because the flow is the page's. A person on a hosted key would see a
  different first task.
- **Not a person's hands.** Every step is driven through the page's own HTTP endpoints -
  the same ones its buttons call - rather than by a mouse. The click a person makes
  between the steps is not in the number.
- **Not repeatable to the second.** Runner CPU and disk are shared. The number to quote
  is the one the run published, with the date and the commit, and a second run's number
  may differ by seconds.

## How to run it

`windows-installer` runs on a dispatch and on a tag push, not on every push, because it
builds the brain a second time. After the commit that adds the cache is on `main`:

```
Actions -> windows-installer -> Run workflow (any branch)
```

The first run downloads the weights and fills the cache; every run after it restores
them. The numbers are in the run's `first-task-numbers` artifact as `first-task/numbers.json`,
in the job log as the script's own summary, and as three screenshots - the page, the
model, and the task finished.

To read the numbers without the artifact:

```sh
gh run download <run-id> -n first-task-numbers
cat first-task-numbers/first-task/numbers.json
```
