# Error Message Scanner

Finds errors that are hidden and error messages that are too vague to debug, in any folder of code.

![The report in a terminal: two problems in Order.php, each with its code, what is wrong, who gets the message and how to fix it](https://raw.githubusercontent.com/Easy-Life-Agents/error-message-scanner/main/images/report.png)

"Save failed" tells you very little. "Could not save invoice 412: the database is locked. Try again in a
minute." tells you what was being done, to what, why it failed and what to do next. This program reads code and
shows where the first kind is, and where an error is caught and never reported at all.

It only reads the code. It never runs it, changes it or sends it anywhere.

What a good message has to hold, and why, is in [Error messages that can be acted on](STANDARD.md), a draft that is
open for discussion.

- [Languages](#languages)
- [Install](#install): pip, Composer or a zip
- [Use](#use): the report, the rules and the options
- [Find where a message comes from](#find-where-a-message-comes-from)
- [Scan a Drupal site](#scan-a-drupal-site)
- [In a build](#in-a-build)
- [Scanning code you do not trust](#scanning-code-you-do-not-trust)
- [List every error message](#list-every-error-message)
- [The JSON report](#the-json-report)
- [Taking part](CONTRIBUTING.md)

## Languages

| Language | Also knows |
|---|---|
| Python | `logging`, FastAPI, Django messages |
| PHP | PSR-3 loggers, `trigger_error`, Drupal |
| JavaScript | `console`, `alert`, promises, RxJS `catchError`, Express, page text set in a `catch` |
| TypeScript | All that JavaScript has, in `.ts` and `.tsx` |
| Java | SLF4J, Log4j, `java.util.logging`, Spring, Android `Log` and `Toast` |
| Kotlin | `require`, `check` and `error`, `runCatching`, coroutines and Flow, kotlin-logging, Android `Log`, Timber, Ktor and Spring answers |
| Ruby | `Logger`, `warn`, `abort`, `raise` and `fail`, Rails answers, `flash`, `errors.add` and `validates`, `rescue_from`, Sinatra, fastlane, `rescue nil` |
| C# | `ILogger`, Serilog, NLog, log4net, ASP.NET results, `ModelState`, `MessageBox`, `[Required(ErrorMessage = …)]` |
| C++ | `std::cerr`, `spdlog`, glog and Abseil `LOG(ERROR)`, Qt, Boost, `fprintf(stderr, …)`, `MessageBox`, a `std::error_code` nobody reads |
| C | `fprintf(stderr, …)`, `perror`, `err` and `warn`, `syslog`, GLib, Linux `pr_err` and `dev_err`, errors of Python, Lua, PHP and PostgreSQL extensions, results nobody reads, `exit(1)` with no message |
| Objective-C | `NSError` and `NSException`, `NSLog`, CocoaLumberjack, `os_log_error`, `NSAssert`, alerts, `error:nil`, errors a block is given and never looks at |
| Go | `errors.New`, `fmt.Errorf`, `log`, `slog`, logrus, zap, zerolog, klog, gRPC and `http.Error`, Gin and Echo answers, `panic`, an error left unread with `_`, `recover()` alone |
| Rust | `Err`, `anyhow`, `eyre` and `bail!`, `#[error("…")]` of thiserror, `Display` of an error, `log`, `tracing`, `slog`, `panic!`, `map_err`, Axum and Actix answers, `let _ =`, `.ok()`, `unwrap_or_default()` |
| Twig | Translated text, error boxes, `ignore missing`, JavaScript in a `<script>` |
| HTML | Error boxes and scripts, also in pages with Jinja or Django marks |
| Svelte | Scripts, functions in the markup, error boxes, `{:catch}` blocks |
| Vue | Scripts, code in the template, error boxes and components such as `<el-alert type="error">`, `$t('…')`, `$message.error`, `error.value = '…'` in a `catch`, `errorCaptured` |
| Shell | `echo` and `printf` to the error output, `die` and similar, `exit` with no message, `2>/dev/null` |
| YAML | The error texts in Drupal's `config/schema/*.schema.yml`. Other YAML files are not read |

A folder needs no framework. Drupal's own calls are added when the code belongs to a Drupal module, theme or
site.

Code in any other language is counted and named at the end, never passed over:

    Not checked: 135 Swift files. This scanner does not read Swift yet.

A Twig template catches no errors, so the scanner looks at the error text in it: translated text that says something
failed, and the text of boxes with `role="alert"` or a class such as `messages--error`. Text a template only prints,
as with `{{ errors }}`, is written somewhere else and is listed as not judged. In a file such as `a.js.twig`, only the
Twig is read. HTML and Svelte are read in the same way, and their scripts as JavaScript or TypeScript.

In a Vue component, a text that the code puts in `error.value` or `this.errorMessage` in a `catch` is what the page shows, so
it is judged like any other message. `$t('hostRequired')` holds the name of a text and not the text, and is listed as not
judged. Blocks such as `<docs>` and `<i18n>` are passed over. A template in Pug or a script in CoffeeScript is not read, and
the file is then named as read only in part.

A shell script has no catch. There the scanner looks for a command whose error text is thrown away and whose result
nothing checks, and for a test that ends the script without a word. A script that runs another command and stops when
it fails is left alone, because that command has said what went wrong. Zsh is not read.

In C#, a `catch` that returns `false` in a method called `TryX`, and an empty one for an `OperationCanceledException`,
are left alone, as both are the usual way to say so. Razor pages (`.cshtml` and `.razor`) are not read, and texts kept in
a `.resx` file are listed as not judged.

In Kotlin, a block that is given an error counts as a `catch`: `.onFailure { }`, `.catch { }` of a Flow, `getOrElse { }` after
`runCatching`, and `CoroutineExceptionHandler { }`. `runCatching { }` keeps the error until somebody asks for it, so one
whose result nobody reads is named, and so is `getOrNull()` right after it. An empty `catch` for a
`CancellationException`, or for an error that is called `expected`, is left alone. So is a function such as `readOrNull`,
which says by its name that it gives no reason. Texts kept in Android's `strings.xml`, or in a
Java class of the same project, are listed as not judged.

In Ruby, `rescue` at the end of a line counts as a catch, so `load_prices rescue nil` is named.
`Integer(text) rescue 0` only asks whether a text is a number, and is left alone. So is a method such as `valid?` whose `rescue` gives back
`false`, and an empty `rescue Interrupt`. A `return` in `ensure` is named, because it throws away the error that was
on its way, and so is `report_on_exception = false` for a thread. Ruby keeps the first error on a new one by itself,
so only `cause: nil` loses it. Texts are followed through the modules around the code, the classes above it and
`include`. Besides `.rb` the scanner reads `.rake`, `.gemspec`, `.ru` and files such as `Rakefile`. Templates (`.erb`,
`.haml` and `.slim`) are not read, and `t('orders.failed')` holds the name of a text and not the text, so it is listed
as not judged.

In Rust, an arm `Err(_) => {}`, a `let Ok(…) = … else` and a closure such as `unwrap_or_else(|_| …)` count as a catch.
`map_err(|_| OrderError::Gone)` loses the first error, and is named. So are `let _ = fs::write(…)`, `….ok();` and
`unwrap_or_default()`, for functions of Rust itself and of the same file that are known to give back a `Result`.
Left alone are `text.parse::<u32>()` and other calls whose error is the answer, an arm for one known error such as
`Err(StoreError::Missing) => {}`, and all test code. `unwrap()` is left alone too, because it prints the error and its place.
Clippy's `unwrap_used` finds those. `expect("…")` is only named when its text says nothing. Macros such as `bail!` and
`tracing::error!` are read as calls, also inside `tokio::select!`. Other macros are passed over, and so is code that
only a macro writes. Texts are followed through `use`, `mod` and `pub use`. A text that a function gives back is not
looked up in `Err(text())`.

C has no exceptions. There the scanner looks for a call such as `write`, `rename` or `chdir` whose result nobody reads, and
for `exit(1)` with no message after a test that says nothing itself. `(void)write(…)` is the usual way to say that it is
meant, and is left alone, and so are calls that only tidy up, such as `close`. A macro that hands its text to one of these
calls, such as `#define DIE(...) fatal(__VA_ARGS__)`, is followed like a function.

Objective-C mostly reports a failure by handing out an `NSError`. There the scanner looks for a call that could say why it
fails and is given `error:nil`, for an error that is asked for and never read, and for a completion block that never looks
at its error. An empty `failure:^(NSError *error) {}` counts as an empty `@catch`. `error:nil` is left alone in calls that
only tidy up, such as `removeItemAtPath:error:`, and `(void)[…]` says that it is meant. `NSLog` is for any kind of line, so
only the lines that speak of an error are judged. An error whose details are put together in several steps is listed as not
judged. Objective-C++ (`.mm`) is not read, and a `.m` file of MATLAB is counted as MATLAB.

In Go an error is a value. The scanner looks at the block after `if err != nil`: it is silent when the error is neither
handed on, nor written anywhere, nor looked at later. It also looks for an error that `_` throws away while the rest of the
answer is used, and for a call whose error nobody takes. `_ = save()` says that this is meant, and is left alone.
`if _, err := os.Stat(path); err != nil` only asks a question, and so does a function such as `isOrder` that answers
`false`. An error kept under a name, such as `var ErrGone = errors.New("…")`, is listed and not judged: the code that
gives it back says what it is about. The messages of a file with `// Code generated … DO NOT EDIT.` above its code are
listed and not judged either, and the report says how many such files there are.

A `.h` file is C++ when there is C++ in it, or when all the code beside it is C++. It is Objective-C when there is
Objective-C in it, and C otherwise.

In C, C++ and Objective-C, what a macro stands for is only known to a compiler. Those that get in the way of reading a file are passed over, and a file where that is not
enough is named as read only in part: what it does find there is still worth reading. In big projects with many macros
that is a tenth to a half of the files. Where an `#if` cuts a statement in two, only its first part is read. A `catch` with
such a macro in it is never called silent.

A few correct lines are not known to the parsers, such as `export type * from './a'` in TypeScript, some long
texts between `<<<EOF` and `EOF;` in PHP,
`new("text")` in Go and `listOf<Int>("a")` in some places in Kotlin. A file with one is still read and is named as read only in part. `--allow-partial` accepts it.

### Next

The list stays open, and languages are added one at a time. These come next, in this order:

| Language | Why it is not simply like the others |
|---|---|
| Swift | `try?` turns an error into nothing |
| PowerShell | Most errors do not stop a script, and `-ErrorAction SilentlyContinue` hides them |

A language you need sooner is worth an
[issue](https://github.com/Easy-Life-Agents/error-message-scanner/issues), and
[CONTRIBUTING.md](CONTRIBUTING.md#add-a-language) says how to add one.

## Install

It needs Python 3.11 or newer.

    pip install git+https://github.com/Easy-Life-Agents/error-message-scanner.git

### With Composer

    composer require --dev easy-life-agents/error-message-scanner
    vendor/bin/error-message-scanner path/to/code

The server still needs Python 3.11 or newer. Nothing else has to be installed.

### Without pip or Composer

The zip `error-message-scanner-<version>.zip` holds the scanner and every package it needs. Unpack it and run:

    PYTHONPATH=/path/to/error-message-scanner/src python3 -P -m error_message_scanner path/to/code

`-P` keeps Python from running code out of the folder you are in, which matters when you scan code you do not trust.

It has the packages for Python 3.11 to 3.14 on Linux (x86_64 and aarch64), Alpine Linux (x86_64 only) and macOS
(Intel and Apple silicon). On any other system the scanner says what is missing and how to install it. Add `-B`
after `python3` to keep Python from writing its cache into the folder.

## Use

    error-message-scanner path/to/code

For each problem, the report shows the code, says what goes wrong for people, and how to fix it:

    ── src/invoices.py ──────────────────────────────────────────────────────────────────── 1 problem ──

      SERIOUS  Hidden error  line 4, silent-catch

          4 │ except Exception:
          5 │     pass

        If anything goes wrong here, it looks as if nobody is told: this scanner found no message and
        nothing in the log.
        Who gets it: nobody, as far as this scanner can see.

        How to fix it, one of these:
          • Write the error in the log, and say what the program was doing.
          • Do not catch it here, or raise it again, so that the code that called this can deal with it.
          • If this is on purpose, say why in a comment here: # error-scan: ok <your reason>

It has one part for each language, and in it one for each file, those with the worst problems first. It ends with
totals. The name after the line number is the rule:

| Rule | What it means |
|---|---|
| `silent-catch` | An error is caught and nothing is reported. |
| `lost-cause` | A new error is raised and the one that caused it is dropped. |
| `suppressed-error` | An error is switched off, as with `@` in PHP, `ignore missing` in Twig or `2>/dev/null` in a script. |
| `no-message` | A general error is raised, or a script stopped, with no message. |
| `vague-message` | The message has at most one of the four parts below. |
| `weak-message` | The message has two of them. |
| `raw-error-on-screen` | The text of a caught error is shown to a person as it is. |

How bad a problem is:

| Word | For `--fail-on` | What it means |
|---|---|---|
| SERIOUS | `high` | An error, or what caused it, is lost, so finding out what went wrong is hard. |
| IMPORTANT | `medium` | An error can be missed or misunderstood. |
| MINOR | `low` | People get a message, and it could be better. |

A message is scored on four parts: what was being done, which item, the cause, and what to do next. The score
comes from fixed rules about the words. It is a guide, and it cannot tell whether a message is true.

### Messages kept somewhere else

A message is often not in the call that reports it. The scanner follows the name to the text and judges that:

- a variable set in the same function, with each branch as a text of its own
- a constant, a property or an `enum`, also in another file
- a parameter: when `fail(message)` raises its `message`, every call such as `fail("Save failed")` is judged where it
  is made, also when one such function hands the text to the next
- the second argument of an error, as in `new HttpException(500, 'Save failed')`
- a function that gives a text back: when `why_not()` has `return "the disk is full"`, that text is judged where
  `why_not()` is reported, also when the function is in another file

The report then says where the text is written, and "How it gets there" lists each file and line on the way to where it
is reported. It goes on until nothing new is found. `--rounds 1` stops after one more look, for a quick answer.

A value inside a message is followed in the same way. For `"Backup failed: " + why_not()` the report lists what
`why_not()` can say, each with its line, and the message counts as giving the reason when those texts do:

```text
What {why_not()} can say:
  • line 12: the disk is full
  • line 15: no folder is set for backups
```

A name from another file is only followed when the code says which file it comes from, by an import, a namespace or a
package.

It never guesses. A message stays `not-judged` when its text comes from a database, a server or a person, is put
together step by step, is picked from a list, or when a name could mean two functions or classes. The same goes for a text that a function
gives back with something in it that its caller handed over.

![The first part of the help in a terminal: how to write the command](https://raw.githubusercontent.com/Easy-Life-Agents/error-message-scanner/main/images/help-usage.png)
![The help in a terminal, with every option and what it does](https://raw.githubusercontent.com/Easy-Life-Agents/error-message-scanner/main/images/help.png)

Useful options:

- `--language PHP` checks one language. It may be repeated.
- `--exclude '*/tests'` leaves out every folder named `tests` when a folder is scanned. It may be repeated. The report
  says how much was left out, and names a pattern that matched nothing.
- `--cache ~/.cache/error-message-scanner` keeps what was found in each file in that folder. The next scan only takes the
  files apart that changed, and gives the same report. For 11,000 files of Drupal that took 8 seconds where a scan without
  it took 35. The folder has to be outside the project. It holds pieces of your code, so keep it as private as the code.
  What was not used for 30 days is thrown away.
- `--changed-since main` reports only what is in files that changed since that Git commit, branch or tag. The other files
  are still read, as a message can go through them, so add `--cache` to make it fast.
- `--format short` gives one line for each problem, `file:line: how bad: what: code`, which many editors can open. What
  else there is to say goes to the error output.
- `--format json` gives output for another program.
- `--color never` leaves the color out. In a terminal the code looks as it does in the dark theme of VS Code. A file, a
  pipe, the log of a build (`CI` is set) and an older Windows console get plain text, and so does everything when
  `NO_COLOR` is set. `--color always` colors the report whatever is set, for example for `less -R`.
- `--time-limit 600` stops after ten minutes. The default is 30 minutes, and 0 is no limit.
- `--fail-on high` changes which findings give exit code 1. The default is `medium`.

Folders such as `vendor`, `node_modules`, `contrib` and hidden ones are left out, and links are not followed. The
report says how many.

### When silence is meant

Put the reason beside the code, or on the line above it. A reason is required.

    except OSError:  # error-scan: ok the cache is optional

A reason beside a text that is kept in a constant holds wherever that constant is used, also in other files.

Write your own reason: `<your reason>` itself is not one.

In HTML, Twig and Svelte it can be an HTML comment: `<!-- error-scan: ok fixed text -->`.

### Start with an old code base

Record what is there today, then see only what is new:

    error-message-scanner . --write-baseline errors.json
    error-message-scanner . --baseline errors.json

### Exit codes

| Code | Meaning |
|---|---|
| 0 | Nothing at or above `--fail-on`, or a search that read everything. |
| 1 | There are findings. |
| 2 | The scan is not complete: a file could not be read, or none of the code is in a language it reads or was asked for. |

`--allow-partial` accepts files whose syntax was only understood in part.

## Find where a message comes from

You have a line from a log, or a message that somebody saw on a screen. Give it to `--find`:

    error-message-scanner path/to/code --find "RuntimeError: Order 12 was not paid"

    ━━ Looked for: RuntimeError: Order 12 was not paid ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━ 1 place ━━

    ── shop/pay.py ─────────────────────────────────────────────────────────────────────────── line 6 ──

      An error message that fits

          6 │ fail(f"Order {order} was not paid")

        The text: Order {order} was not paid
        It is in the function pay.
        Who gets it: another part of the program, which can show it or log it.

        How it gets there:
          • shop/pay.py, line 6: fail(f"Order {order} was not paid")
          • shop/errors.py, line 2: raise RuntimeError(text)

        The function may be called from:
          • shop/cart.py, line 6, in checkout

        What was happening, from the comments in the code:
          • checkout: Pays the order and then empties the cart.
          • pay: Asks the bank for the money.   ← the error is here

Give the whole line or any part of it. The values in it, such as `12` here, can be anything. After that comes what is
wrong with the message and how to fix it, as in the report of a scan.

- `--find-at src/Order.php:42` shows what is reported at a place that a log names. The path can be that of another
  computer, such as `/var/www/html/src/Order.php:42`: the file with the same end is used.
- Both can be repeated. `--find -` reads the lines from another program: `tail -n 20 app.log | error-message-scanner src
  --find -`.
- Several folders can be given, such as `src vendor/acme`, to look in the code of others as well.
- Texts that are not reported as an error are found too and come after the error messages. So does a text in a test.
- The callers are matched by the name of the function, so some can belong to another function of that name.

- What was happening is told in the words of the code itself: the comment above the function and above its class, and
  those of up to two places that call it. A comment that only repeats a name is left out, a long one is cut, and
  nothing is made up. Without a comment that part is not shown. Only a search shows it, and a comment can be out of date.

The exit code is 0 when everything was read, also when nothing was found, and 2 when it was not.

## Scan a Drupal site

Start with the code you write yourself:

    vendor/bin/error-message-scanner web/modules/custom

A scan of the whole site leaves out Drupal itself and the code of others: `core`, `contrib` and `vendor`. To look in
there, name the folder:

| What you want to check | Command |
|---|---|
| One module of others | `error-message-scanner web/modules/contrib/token` |
| All modules of others | `error-message-scanner web/modules/contrib` |
| Drupal itself | `error-message-scanner web/core --exclude '*/tests'` |
| The libraries | `error-message-scanner vendor --exclude '*/tests'` |
| One library | `error-message-scanner vendor/guzzlehttp` |

Core and `vendor` are thousands of files, and a first scan of one takes about a minute. Add
`--cache ~/.cache/error-message-scanner` to make the next one faster.

You often only want to know where one message comes from. Give the line from the log and every folder it can come from:

    vendor/bin/error-message-scanner web vendor web/core web/modules/contrib --find "This is not a valid language code."

Searching all of them takes about two minutes on a whole site. Leave out the folders it cannot come from.

It also finds the texts in `config/schema/*.schema.yml`, which Drupal shows when a setting is not valid.

Some libraries hold files that are not finished code, such as templates with gaps in them. They are named at the end as
read only in part, and the scan ends with exit code 2. `--allow-partial` accepts them. A file that is too large to read,
such as the `phpstan.phar` in `vendor`, also ends the scan with 2. `--exclude '*.phar'` leaves it out.

## In a build

Record the findings of today once and keep that file in the repository. The build then only fails for new ones:

    error-message-scanner . --write-baseline errors.json

In GitHub Actions:

```yaml
- run: pip install git+https://github.com/Easy-Life-Agents/error-message-scanner.git
- run: error-message-scanner . --baseline errors.json
```

Add `@` and a version to the address, such as `.git@0.6.0`, to stay on one version. In a PHP project the Composer
package does the same with `vendor/bin/error-message-scanner . --baseline errors.json`.

To check only the work of a branch, compare it with the commit it began at. The build then needs the older commits as
well, which `fetch-depth: 0` gets in GitHub Actions:

    error-message-scanner . --changed-since "$(git merge-base origin/main HEAD)"

A scan that could not read everything ends with code 2, so a build never passes because a file was left out.

The report shows the lines of code it is about. If more people can read the log of your build than can read your code,
keep the report out of that log.

## Scanning code you do not trust

The code is only read, but it can be written to slow a scan down or to fool whoever reads the report.

- A file larger than 2 MB is not read. One that takes more than 20 seconds of processor time, or that crashes its
  parser, is given up. Each is named as not checked, and the other files are still read.
- A whole scan stops after 30 minutes and names the files it did not reach. `--time-limit` changes that, in seconds.
- A text is followed through at most 50 functions, and the search between files has a limit for each file. The report
  says when one of these was reached.
- What one file and one whole scan can add to a report is limited, and the report says when that happens.
- A baseline is not written through a link in the folder scanned, or in the Git repository that folder is part of.
- `--changed-since` starts Git only to list what a commit holds, in a way that runs no program named in the settings of
  the scanned repository and fetches nothing.
- A `--cache` folder decides what the report says. One inside the scanned project, or that somebody else could write in,
  is refused.
- Both reports show pieces of the source as they are, which can include a password written in the code. Keep a report as
  private as the code, and so the log of a build that prints one.
- Those pieces can hold HTML. Escape every value of the JSON before you show it on a page.
- A program that starts the scan for somebody else should set its own time and memory limits as well. To stop a scan,
  send it SIGTERM: it then ends with code 2 and leaves nothing running.
- Where the system lets the scan start no other process, it reads the files itself. A file that crashes its parser
  then ends the whole scan.

## List every error message

`--all-messages` lists the good messages too, so you can read everything your program can say when it fails.

    error-message-scanner path/to/code --all-messages

    ── Every error message ─────────────────────────────────────────────────────────────────────────────

      In src/ports.py:
        line 12, good, for another part of the program: raise ValueError  "The port {port} is not free, choose another"
        line 20, with a problem, for another part of the program: raise ValueError  "Failed"
        line 31, could not be judged, for another part of the program: raise ValueError  (Its text comes from a variable or another call, so it cannot be read here.)

Each finding also has a `suggested_message`: a better message as a whole, such as "The path {$path} is invalid. Check
its value." It is made from the words and values in the code. When those do not tell enough it is empty, and
`suggestion` says what the message lacks.

With `--format json` they are under `messages`, each with its text, place, level, who sees it, score and the
findings about it. `written_path` and `written_line` say where the text is when it is not on the line of the call. Every finding and message names its language, and `languages` has the totals of each. The exit code still depends on the findings only. A baseline hides findings, not messages.

**What counts:** errors that are raised or thrown, log calls at warning or above, messages that tell a person
something failed, `trigger_error`, and the messages of validation constraints.

**What is not listed:**

- notices, information, debug lines and deprecation notices
- an error that is caught with no message, which is a finding instead
- text that cannot be followed to where it is written: the place is listed as `not-judged`, without the text
- a call to a function that passes its text on, when the text of that call is not known
- code in a language that is not supported yet, which is named at the end

## The JSON report

`--format json` writes one object:

| Key | Holds |
|---|---|
| `format_version` | 1. It is raised when a key changes its name or meaning. New keys can be added without that. |
| `findings` | The findings, see below. |
| `rules` | What each rule among the findings is: its `title`, and its `meaning` in one sentence. |
| `in_baseline` | How many findings the baseline holds back. |
| `reported_at` | Every place that reports an error: `path`, `line`, `call`, `goes_to`, `language`. |
| `messages` | Every error message, with `--all-messages` only. |
| `languages` | The totals of each language. |
| `languages_not_supported` | Languages found and not read, with the number of files and a few examples. |
| `languages_left_out` | Languages that `--language` left out. |
| `files_checked`, `platforms` | The number of files read in each language, and the platforms found, such as Drupal. |
| `catches`, `messages_not_judged` | How many places catch an error, and how many messages could not be judged. |
| `not_checked` | The number of files in each language that is not read. |
| `partly_read`, `problems` | Files that were read in part or not at all, and why. |
| `written_by_program` | Files that say a program wrote them. Their messages are listed and not judged. |
| `folders_left_out`, `links_not_followed` | What was passed over. |
| `changed_since`, `files_not_changed` | The commit given with `--changed-since` or `null`, and how many files were left out because they did not change. |
| `more_rounds` | `true` when `--rounds` stopped the search for messages in other files before its end. |
| `not_cached` | How many `files` could not be kept with `--cache`, and `why`. |
| `excluded` | What `--exclude` did: the `folders` and `files` it left out, how many of them are `not_named` because there were too many, and what was given and `not_used`, because it matched nothing. |

A finding:

| Key | Holds |
|---|---|
| `rule`, `severity` | The rule, and `high`, `medium` or `low`. |
| `path`, `line`, `function`, `source` | Where it is, and the code itself. |
| `problem` | What is wrong, in plain words. |
| `suggestion` | How to fix it. When there is more than one way, each has a line of its own. For `raw-error-on-screen` the lines are steps, and all of them are needed. |
| `suggested_message` | A better message as a whole, or empty. `{name}` stands for a value. It is text to read and not code: a program that writes it into a file has to put the values in, and escape the rest, in the way of that language. |
| `score`, `missing` | How many of the four parts the message has, and which it lacks. |
| `goes_to` | Who gets the message: `screen`, `log`, `console` or `caller`. |
| `written_path`, `written_line` | Where the text is written, when that is not on this line. |
| `passed_through` | The places from where the text is written to where it is reported, in order, when functions hand it on: `path`, `line`, `function`, `source`. |
| `filled` | What the values in the message can say, where that is known: the `value`, the `text` it can hold, and the `path` and `line` where that is written. |
| `other_ends` | How many other places report the same text. |
| `fingerprint` | A name for the finding that stays the same when lines move. |

An entry in `messages` has the same keys where they apply, and also:

| Key | Holds |
|---|---|
| `text` | The words of the message. |
| `status`, `reason` | `good`, `problem` or `not-judged`, and why it was not judged. |
| `call`, `level` | The call that reports it, and the level of the log. |
| `findings` | The fingerprints of the findings about this message. |

### The JSON of a search

With `--find` or `--find-at` the object has these keys. The others that it has are those of a scan, and each path in
`partly_read`, `written_by_program`, `folders_left_out` and `links_not_followed` comes with its `folder`.

| Key | Holds |
|---|---|
| `looked_for` | What was looked for, the texts first: `what`, the number of `places`, and a `note` that says why there is none. |
| `found` | The places, the best first for each thing looked for. |
| `found_more` | How many more there are than `--limit` lets through. The limit is for each thing looked for. |
| `findings` | The findings about them, each with its `folder`. |

An item of `found` has the keys of an entry in `messages`, and also:

| Key | Holds |
|---|---|
| `kind` | `message` for an error message, `text` for another text, `problem` for an error that is handled there, and `place` for a line that reports none. |
| `match` | `exact` for the same text, `part` for one that fits, `place` for a line that was asked for. |
| `looked_for` | Which of the things looked for this is, counted from 0. |
| `folder` | The folder given, which `path` starts from. |
| `called_from`, `called_from_more` | Where its function may be called: `folder`, `path`, `line`, `function`, and how many more there are. |
| `comments` | What the comments say, in the order things happen: `kind` (`class` or `function`), its `name`, the `text`, `folder`, `path`, `line`, and `calls_it`, which is true for code that calls the function. |

## Development

    pip install -e '.[dev]'
    pytest
    ruff check .
    python tools/build_zip.py

The last one builds the zip in `dist` from the last commit. `tools/packages.json` records each package file with
its SHA-256, and a file that differs stops the build. `--lock` records them again after a version is changed.

`python tools/build_zip.py --composer FOLDER` puts the same files, and those in `tools/composer`, into a checkout of the
Composer package's repository.

## Licence

GPL-2.0-or-later. See [LICENSE](LICENSE).
