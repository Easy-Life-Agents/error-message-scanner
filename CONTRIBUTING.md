# Taking part

Reports of a wrong finding, a message that was missed or a language you need are welcome in the
[issues](https://github.com/Easy-Life-Agents/error-message-scanner/issues). Add the smallest piece of code that shows it.

Do not describe a security problem in an issue. Use "Report a vulnerability" on the Security page of the repository. If
that button is not there, open an issue that only asks for a private way to report one.

## Set up

    pip install -e '.[dev]'
    pytest
    ruff check .

## Add calls to a language that is read

The calls that report an error are in `src/error_message_scanner/packs/`, one JSON file for each language and one for
Drupal. A new logger or framework is often a few lines there, with a test that shows a message it finds.

## Add a language

The list is open. A language needs four things:

1. **A parser.** Look for a Tree-sitter package on PyPI with ready-made files for Linux, Alpine Linux and macOS. Add it
   to `pyproject.toml` and to `PACKAGES` in `tools/build_zip.py`, then run `python tools/build_zip.py --lock`.
2. **A pack** in `src/error_message_scanner/languages/`, listed in `PACKS`. `base.py` says what a pack answers: what
   catches an error, what raises one, what a call and a text look like. A language with braces and exceptions can start
   from `curly.py`, as Java, JavaScript, C# and C++ do.
3. **A rule file** in `packs/`, with the calls of the language's usual loggers and frameworks.
4. **Tests:** a silent catch, a lost cause, a vague message, a good message, a text kept in a variable and one kept in
   another file, a reason in a comment, and a broken file. Then run the scanner on a large real project and read what it
   finds. A wrong finding is worse than a missed one.

Add the comment sign of the language to `SIGNS` in `words.py`, unless it is `//`: the report shows people how to write
their reason with it. Take the language out of `UNCHECKED` in `scan.py`, and put it in the tables of `README.md` and
`tools/composer/README.md`. A test fails when those lists and the code do not agree.

## What a finding must be

- True for the code it is about. When the scanner cannot be sure, it says `not-judged`.
- The same every time, whatever the files are called and whichever is read first.
- Useful at once: the place, what is missing and what to do.
