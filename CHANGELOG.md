# Changelog

## 4.3.0 — everything since 4.1.0

> **4.2.0 has no entry of its own, and this is where that is said rather than hidden.** `VERSION`
> reached 4.2.0 and then 4.3.0 without a changelog heading being written for either, so the work
> between 4.1.0 and 4.3.0 is listed here as one block. Splitting it now would mean guessing which
> commit belonged to which version. What is below is everything that changed after 4.1.0; the
> release tag `v4.1.0` is the last one published.

### Added

- **`page-save` no longer needs monolith.** It used to refuse outright on a machine without
  the Rust binary, which is the one thing this app promises never to do. `tools/single_file.py`
  inlines a page in Python — `<link rel=stylesheet>`, `<script src>`, `<img>`, `<source>`,
  `<audio>`, `<video poster>`, `srcset` candidates, `style` attributes, `url()` in CSS and one
  level of `@import` — and `page-save` falls back to it, saying in the report which engine did
  the work. monolith is still used when it is on PATH.
- **A local page can only inline files in its own directory tree.** `../../etc/passwd` in an
  `img src` is refused and reported, not read into the saved file.

Three refusals the inliner makes, each tested: a resource it cannot resolve is **left as a
reference and counted** (a saved page that silently lost its images looks saved); a `</script>`
inside inlined code is **escaped** (an unescaped one closes the element early and the rest of the
script renders as page text); an asset over the cap is **left as a reference with the reason**
(a 40 MB video base64'd into an HTML file is a failed download that succeeded).

20 new tests. One real defect was found by them: `@import url(more.css);` — the unquoted form
every minifier emits — was turned into a data URI of a stylesheet instead of being inlined,
because the pattern required quotes.

### Changed

- **A declared save that writes nothing is now a failure, and the ten fixtures that
  hid it now have something to save.** The sweep already read the declared path and
  failed a tool that reported a file it never wrote; a tool that declared a save field,
  wrote nothing and said nothing was counted as "nothing to save" and forgiven. Measured
  on 2026-12-16, that was 10 of the 119 tools with a `SAVE` field — and in every case
  the fixture was the reason, not the tool: `extract-urls`, `regex-extract`,
  `dates-in-text` and `markdown-table-to-csv` were handed `sample.txt` (a file beats the
  text field in `_text()`), so there was no link, no address, no date and no table to
  find; `csv-compare` was handed `sample.csv` twice, because both of its fields carry a
  `CSV (*.csv)` filter and the generic csv branch ran first, so it answered "the two
  files are identical"; `find-duplicates` ignored the folder it was given because every
  file in it was under the 1 KB floor; `pdf-form-fields` had a PDF with no form fields;
  `docx-find-replace` was left in preview mode, which writes nothing by design; and the
  two scanners had nothing to scan. `tests/sweep.py` now gives each prose tool its own
  text (`TEXT_INPUT_TOOLS`), the two CSVs to `csv-compare`, a pair of identical 2 KB
  files, a TODO comment and a secret-shaped assignment to the folder, a Word document
  whose find text is actually in it, and a one-page PDF with a real `/AcroForm` text
  field assembled by hand so the fixture does not lean on a private `pypdf` method.
  `make_fixtures()` also rebuilds the fixture directory from scratch, because a fixture
  left over from yesterday is a fixture a mutation can hide behind. The run now reads
  `saves: 119 tool(s) reported a file and wrote it, 0 declared a save field and wrote
  nothing`. `tests/test_declared_saves.py` grows to 34 checks and proves six mutations
  red: the enforcement removed, each of the four fixture routes removed, and the
  duplicate pair removed.

- **The sweep's working directory is now checked after every tool, and the second
  test that wrote into the repo is fixed.** `test_sweep_clean_tree` proved the sweep
  cannot dirty the *repository*; the throwaway directory it runs in was never inspected,
  so a tool that writes an undeclared file — a cache, a log, a temp it forgets to remove
  — passed unnoticed, and the same behaviour with the cwd set to the repo is exactly how
  the tracked `document.docx` came to be. `tests/sweep.py` now lists the working
  directory after each tool: a file there is a failure unless the tool declares a `SAVE`
  field (the tool saying "this run produces a file, and here is where it goes"), and the
  directory is emptied between tools either way, so a file found later can only have come
  from the tool that just ran. The run reports `scratch: N tool(s) wrote undeclared
  files` on every sweep; today it is 0 of 318. `tests/test_sweep_scratch_stays_clean.py`
  (24 checks) drives the sweep's own loop with a probe tool that writes an undeclared
  file — red — and the same probe with a declared save field — green — and proves five
  mutations red: the failure removed, `declared_outputs()` hardwired true,
  `scratch_entries()` returning nothing, the clear removed after a tool, and the hostile
  matrix put back in the repo root. That last one is the finding: running the focused
  suites one at a time showed `document.docx` reappearing at the repo root from
  `tests/test_hostile_input.py`, not from the sweep. A hostile value for a "Save as"
  field is the empty string, so `text-to-docx` fell back to `Path.cwd()` and wrote into
  the checkout. The matrix now runs in its own throwaway directory and asserts it wrote
  nothing into the repository. `README.md`'s card alt text said 407 tools against a
  registry of 411, the one finding keeping `Validate` red on `main`; it says 411.

- **The sweep can no longer write into the repository, and the stray
  `document.docx` is gone.** A 36 KB `document.docx` sat tracked at the repo root and
  showed as modified after a sweep. It was not a fixture: it is the default output name
  of the `text-to-docx` tool, and `out_path("", name)` falls back to `Path.cwd()` — right
  for the app, wrong for a test run. Nothing reads it (the only reference in the tree is
  that default), it has no history of its own (it arrived in the bulk docs commit), and
  the sweep's own docx output already goes to `tests/fixtures/out-text-to-docx.docx`, so
  the decision is **accident**: the file is deleted. Today's sweep could not have
  produced it — `text-to-docx`'s "Save as" is `required=True`, so an empty value never
  reaches the tool body — which is why the tool is unchanged and the *harness* is
  hardened instead: `tests/sweep.py` now runs every tool with a throwaway cwd
  (`scratch_dir()`), so a tool added with an optional save and an unconditional default
  name cannot dirty the tree either. `tests/test_sweep_clean_tree.py` (14 checks) runs a
  real sweep and asserts `git status --porcelain` is unchanged around it, that the stray
  file is neither tracked nor on disk, and that the scratch dir is a temp dir outside the
  repo. Proven red three ways: `os.chdir(scratch)` removed plus a probe tool that writes
  to `Path.cwd()` leaves `?? mutant.txt` behind; `document.docx` restored on disk fails
  the on-disk check; and the scratch dir left uncleaned fails the cleanup check.

- **The lint step is a gate, and the Python is clean.** `ruff check .` ran with
  `continue-on-error: true`, so 54 findings stood on `main` and every run was green:
  an unbound loop variable in `json_to_csv`'s flatten helper, five `raise` statements
  inside `except` with no `from`, `zip()` over sequences that are not the same length,
  seven `if x: return y` lines, percent-formatting, unused imports. All 54 are fixed
  and `scripts/lint_gate.py` replaces the advisory step: it fails when the count grows
  AND when it falls below `.ruff-baseline`, so the ratchet keeps what it gained. The
  fixes are behaviour-preserving except where the old code was the defect — the
  flatten helper now takes its sink as a parameter instead of closing over the loop
  variable, and the three `zip()` calls over a fixed-width palette are `strict=True`.
  `tests/test_lint_gate.py` (21 checks) proves the rule, both directions end to end
  against a real ruff, and that the CI step is still wired and not advisory.

  Two things were found while doing it. `python-lint.yml` already carried a ratchet —
  and its bash count parser **could not report zero**: `ruff check . --statistics`
  prints nothing at all when there is nothing to report, so the `All checks passed`
  fallback never fired and the job died with `could not read a finding count` on the
  day the tree went clean. A ratchet that cannot read zero can never be satisfied. It
  now runs `scripts/lint_gate.py`, and the advisory step in `ci.yml` is gone, so lint
  has one owner.
  The prose tool counts in `README.md`, `INSTALLATION.md`, `PRIVACY.md` and the README
  card said 410 against a registry of 411 (Listening Ports), so `scripts/audit.py` was
  red on `main`; they say 411 now.

### Added

- **Listening Ports** (Network, 411 tools). The one of the four "port from the shell"
  tools that All4ONE did not already have: every socket this machine is listening on,
  with the port, the protocol, the address and **the process that holds it** — from
  psutil when it is installed, from `/proc/net/tcp` + a socket-inode walk on Linux,
  from `netstat -ano` on Windows and `lsof -nP -i` on macOS otherwise, and the report
  says which source answered. A socket with no visible owner says so instead of
  showing a blank. `tests/test_listening_ports.py` opens a real TCP listener and a
  real UDP socket on ephemeral ports and asserts both come back with the process
  named — through psutil *and* through the `/proc` fallback, because the failure mode
  of a ports tool is a table of the right shape with nothing in it.

- **qsv as an optional CSV engine, for the files Python cannot hold.** "Filter &
  Sort CSV" read the whole file into a list of dicts before it filtered anything. On
  a 76 MB, 2,000,000-row file that was **5.58 s and 1,269 MB of RSS** — seventeen
  times the file — and the answer only appeared once every row had been parsed. When
  `qsv` is on `PATH` and the file is over 5 MB, the same request is streamed through
  `search → sort → select → slice` in **1.62 s and 30 MB**, byte-identical output
  (same rows, same order, same CRLF). The report says which engine ran.

  Nothing is required: no qsv, a small file, a comparison operator qsv's prebuilt
  binaries cannot express, or a qsv that fails all fall back to the Python path, and
  a swap is logged rather than hidden. `ALL4ONE_QSV` points at a binary that is not
  on `PATH`; `ALL4ONE_QSV_MIN_BYTES` moves the threshold.

  The parity tests are the point: `tests/test_qsv_engine.py` runs the same request
  through both engines and compares the files byte for byte, including the two cases
  that made this module necessary — qsv sorts `60` before `460` unless told
  `--numeric`, and writes LF where the `csv` module writes CRLF.

### Fixed

- **A typo in a number box is a message, not a traceback.** `Field.coerce` raised
  `ValueError` for anything it could not read, and `execute()` coerced *before* its
  `try` — so `execute()`'s "Never raises: failures come back as a `RunResult`" was
  false for the one input a person actually produces. Both frontends crashed: the
  desktop page on `run_tool()` before the thread started, and the CLI with a Python
  traceback instead of a sentence. Every field is now read through
  `Tool.coerce_values`, which returns the value it could read and a problem for the
  one it could not ("Count must be a whole number"), the field falls back to its
  default so a caller that ignores the problems still runs on well-typed values, and
  `execute()` reports the problem alongside any missing required field in one
  message. `normalise()` is kept as the values-only form.

  A `files` field given a list was stringified into `"['a', 'b']"`, so a tool asking
  for two paths received the text of a list; a list now stays a list. The UI's
  "|"-joined string is unchanged, because that is what the tools already split.

  `tests/test_field_coercion.py` — one case per field kind (14), plus the runner
  contract on the input that broke it: 22 cases, and four mutations all red (coerce
  raising again, problems dropped, the runner ignoring them, a list stringified).

### Added

- **Save a Page as One File (Network, the 410th tool).** Everything else in this suite
  works on files you already have. This is for the one thing you don't: a page on the
  web. It runs monolith — one static Rust binary — to fetch a URL or take a local `.html`
  and inline every asset: CSS, JS, images, fonts, with the CSP rewritten so the result
  actually opens offline. A saved page is the same promise the rest of the catalogue
  makes, applied to something fetched once. A local file works with no network at all.

- **Gratuity Calculator (Numbers, the 409th tool).** The suite could do interest,
  EMI, discounts and Indian currency formatting, and nothing at all for the one
  sum an Indian employee is most often told wrong: gratuity. It is here with the
  statute in the room — s.4(2) of the Payment of Gratuity Act, 1972, 15 days'
  wages for every completed year, on a **26-day** working month. That 26 is the
  whole point: 15/30 is the income-tax convention for establishments the Act
  does not cover, and offering it as "the" formula overpays every covered
  employee by 15%. Both are here, named, and the tool says which one it used.
  The proviso to s.4(2) is the second trap and it is pinned exactly: a part-year
  rounds up only when it is **more** than six months, so 10 years 6 months is 10
  and 10 years 7 months is 11 — one whole year's gratuity apart on the same
  wages. The five-year bar in s.4(1) is measured on service, not on the rounded
  count, so 4 years 11 months shows the accrued figure and pays nothing. The
  ₹20,00,000 ceiling of s.4(3) caps what is payable while the formula amount
  stays on screen beside it, so the shortfall is visible instead of swallowed —
  and it is not applied to the 15/30 convention, where that figure is an
  exemption limit and not a payment cap. Wages are basic + dearness allowance
  only; the tool says so rather than quietly taking gross salary. 18 tests in
  `tests/test_gratuity.py`, every expected figure hand-computed from s.4(2), six
  mutations red.

- **Base58 Encode / Decode (Encoding, the 408th tool).** The suite had Base64,
  Base32, Ascii85 and hex and no Base58 — the alphabet Bitcoin addresses, IPFS
  hashes and short ids are written in, chosen because it leaves out `0`, `O`, `I`
  and `l`, the four characters people confuse when a string is read aloud or
  retyped. The obvious implementation is wrong, and this one is not it: turning
  the bytes into a single integer and printing its digits throws away every
  leading zero byte, so `b"\x00\x00hello"` and `b"hello"` come out identical and
  a key returns two bytes short. Leading zeros are kept as leading `1`s here, so
  a key or a hash round-trips exactly. It is standard Base58, not merely an
  invertible encoding — the documented vectors encode to the documented strings.
  The look-alike characters are refused **by name and position** rather than
  silently skipped, and whitespace is dropped because Base58 is often written
  wrapped. Both alphabets in use are offered, Bitcoin and Flickr, and the tool
  says plainly what it cannot do: the two share all 58 characters and only move
  their values, so a string is valid in either and a wrong alphabet cannot be
  detected — pick the one that encoded it. Past 32 KiB it refuses and names
  Base64, because Base58 is one big-number conversion and 32 KiB already takes
  about two seconds. 23 tests in `tests/test_base58_codec.py`, four mutations red.

- **Read a TOML File (Data, the 407th tool).** The suite read JSON, YAML, XML
  and INI and nothing at all for TOML — the format of `pyproject.toml`,
  `Cargo.toml` and half the tool configuration in the world. A TOML file now
  opens as a table of its top-level keys with what each one **is** — `table, 3
  key(s)`, `array, 2 item(s)`, `string`, `boolean`, `date` — and the whole
  document can be saved as JSON. It does not guess: a table is counted, not
  flattened into its values; a boolean is named a boolean rather than an
  integer (Python's `isinstance(True, int)` is true, which is the trap); a TOML
  date has no JSON form, so it is written as its own text instead of being
  dropped or crashing the writer; and a file that will not parse is refused
  with one sentence naming the line and column — including the duplicate key
  that TOML forbids and a lenient parser would silently let win. An empty file
  is valid TOML and says so. Parsing uses `tomllib`, which is built in from
  Python 3.11; on 3.10 the same parser installs as `tomli` and the tool says
  which to run.

- **Add Up Times (Numbers, the 406th tool).** A column of durations — a
  timesheet, a playlist, a set of call lengths, a leave request — added into one
  total, in every form people actually write them: `1:30:00`, `1:30`, `90m`,
  `1h 30m`, `1h30m45s`, `1.5h`, `5400s`, `2d`. It does not guess. `1:30` is
  read as hours and minutes **because you said so** (there is a choice for
  minutes and seconds, and the per-line table shows what each line became);
  `1h 30` is refused because 30 of what is not written down; `1:75` is refused
  because a colon form's parts are not free numbers; `9:00 AM` is named as a
  time of day, not a length; a negative duration is refused. One unreadable line
  refuses the **whole** sum, because a partial total is a wrong total. Hours do
  not wrap at 24 (a 25-hour week is `25:00:00`, with the days named beside it),
  the total is carried in whole milliseconds so ten `0.1h` lines are exactly
  `01:00:00`, and decimal hours are reported for billing.

- **Find & Normalise Dates (Text, the 405th tool).** Dates arrive written every
  way a person writes them — `2025-04-03`, `3 April 2025`, `April 3, 2025`,
  `3rd-Apr-25`, `25/04/2025`, `03.04.2025` — and the tool rewrites every one it
  finds in prose into a single style you choose (ISO 8601, day-first, or a
  month name). It does not guess. `03/04/2025` is 3 April in India and 4 March
  in the US, so a date that could be read two ways is **left exactly as it was
  and listed**, and only your own "read ambiguous dates as" choice settles it;
  `31/02/2025` is listed as no such date rather than invented; `v1.2.34` and
  `12:30:45` are not dates and are not touched. A two-digit year follows the
  POSIX pivot (69-99 are the 1900s, 00-68 the 2000s). Every rewrite is shown in
  a table of found → becomes → why before the text is written.


### Fixed

- **A lone surrogate no longer crashes eleven tools.** Text that was decoded
  from bytes which were not valid UTF-8 — a Linux filename, a paste from a
  mis-encoded source — comes back as an unpaired surrogate, and every tool that
  encodes text to bytes died on `UnicodeEncodeError` with a traceback on screen.
  Base32, Base64, CRC32, Hash Text, HMAC, Text Fingerprint, Text to Binary, Hex,
  URL Encode, Measure Entropy and the file writers all encode through one helper
  now (`text_bytes`), which reproduces the original bytes when it can and a
  deterministic WTF-8 form when it cannot. A hash of such text is the hash of the
  bytes it stands for, not of a replacement character.
- **Text to Word accepts text Word cannot store.** A NUL or a C0 control in the
  input made python-docx raise `ValueError: All strings must be XML compatible`.
  Those characters are now replaced with `U+FFFD` and the run says how many,
  instead of failing the whole document.
- **Two documents understated the catalogue.** `PRIVACY.md` said 403 working tools and
  `INSTALLATION.md` said 380 while the registry runs 404. `scripts/audit.py` now reads every
  "N tools" claim in the prose against the registry, so the next drift fails the build rather
  than shipping in a privacy policy. Proven by restoring 403: the audit names the file and the
  number. A paragraph describing the previous version ("551 tools across 45 plugin packs") is
  history, not a claim about this one, and is skipped.

### Added

- **`tests/test_hostile_input.py`** — 60 text tools x 12 BLNS-shaped payloads
  (lone surrogates, NULs, bidi overrides, zero-width joiners, a 20 kB line), plus
  targeted assertions that the encoding is byte-exact and that the .docx really
  carries no NUL. It runs in CI beside the sweep. The sweep only ever proves a
  tool works on a well-formed fixture; this is the other half.

## 4.1.0 — 2026-11-10

### Added

- **Markdown Table to CSV** (`markdown-table-to-csv`) — the reverse of the
  existing `csv-to-markdown`: pull one table, or every table, out of a Markdown
  document and write it as CSV. It handles the cases a naive `split("|")` gets
  wrong — a pipe escaped as `\|`, a pipe inside inline code, a table written
  without outer pipes, a ragged row — and takes the output delimiter as an
  option. Covered by `tests/test_markdown_to_csv.py` (11 cases), which now runs
  in CI beside the sweep.

## 4.0.0 — the rebuild

A ground-up replacement of the 3.x utility suite. The plugin architecture, the
551-tool catalogue and the Tkinter interface are gone; what ships now is one flat
catalogue of verified tools, one page per tool, and a single portable binary.

### Removed

- **The plugin pack system.** 45 packs, `register_tools()` manifests, the Packs
  tab, the enable/disable model and `bundle/tools.dat` no longer exist. A tool
  module is discovered from `tools/` and that is the end of it.
- **Catalogue padding.** Tools that were thin adapters with near-duplicate or
  no-op behaviour ("Image Cropper — Crop image.", "Sparse File Inspector — report
  internals", "Version Bump Helper — assist with version bump tasks") were
  deleted rather than carried forward.
- **The single dense table.** One grid of 551 rows with a details pane and a
  free-text argument box has been replaced by per-tool pages with typed controls.
- **The old documentation set** (PLUGINS, COMPILATION, EXPANSION_CATALOG,
  AUDIT_REPORT and the 3.x guides) and the demo deploy workflow.

### Added

- **A declarative tool contract** (`core/tool.py`): a tool is a function plus a
  list of typed fields. The UI page, the CLI flags and the catalogue entry are
  all generated from that one declaration, so they cannot drift apart.
- **A desktop UI in PySide6**: sidebar navigation with live category counts,
  ranked search on `Ctrl+K`, favourites, recents, light and dark themes, and one
  page per tool with its own controls — text, multiline, numbers, dropdowns,
  toggles, colours, sliders, and file/folder pickers with drag-and-drop.
- **A real output console**: streamed lines, a progress bar when the tool reports
  progress, stop, copy, save, and an "open the produced file" action.
- **Safety in the UI**: destructive tools carry a badge and ask for confirmation;
  most preview their plan before acting.
- **Readiness instead of gating**: a tool missing an optional dependency stays
  listed, marked "needs setup", with the exact install line. Nothing is hidden.
- **Two gates in CI**: `scripts/audit.py` (metadata, versions, hygiene, imports,
  documentation coverage) and `tests/sweep.py` (executes every runnable tool
  against generated fixtures — 312/312 at release).
- **A landing page generated from the registry** (`scripts/landing.py`), so its
  tool counts cannot go stale.

### Changed

- **The catalogue is smaller and real: 403 tools across 16 categories**, each
  with a full-sentence description, its own options and a working
  implementation.
- **Categories were re-cut** for how people actually look for things: Files,
  Archives, Text, Data, Encoding, Images, PDF, Media, Documents, Network,
  System, Disk, Developer, Security, Numbers, Generators.
- **The CLI is generated from the same schemas** as the GUI: `list`, `search`,
  `show`, `run`, `deps`, with `--flag` / `--no-flag` for toggles.
- **The build is one command** (`python build.py`): clean → audit → sweep →
  catalogue → icon → PyInstaller onefile → verify → zip.
- **Dependencies are optional by design**: the app and 380 of its tools run on
  the standard library alone.

### Fixed (relative to 3.0.6)

- Tools that reported success while doing nothing are gone; the sweep makes that
  class of regression fail the build.
- Descriptions are unique across the whole catalogue and checked for the known
  boilerplate templates.
- Archive extraction validates every entry path (zip-slip and tar-slip).
- External programs are invoked with argument lists, never shell strings.
- The README, the catalogue and the landing page are generated or audited
  against the live registry, so the advertised numbers match the code.

---

## Earlier history

The 3.x line (3.0.0 → 3.0.6) is preserved in this repository's git history,
including its plugin packs, its 551-tool catalogue and the audit reports for each
hardening pass. `git log` before commit `7212639` has all of it.

Notable 3.x milestones, for reference: 2.1.2 single-file packaging, 3.0.0 the
embedded `bundle/tools.dat` archive, 3.0.5 the documentation-freshness gate,
3.0.6 the templated-description and shell-injection cleanup.
