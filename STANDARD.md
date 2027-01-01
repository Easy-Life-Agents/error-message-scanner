# Error messages that can be acted on

**Draft 2, 1 January 2027.** This is a proposal, written so that it can be discussed, tested and changed. No
standards body has adopted it.

Many programs fail with a message such as "Save failed". Whoever reads it, a person or a program that repairs code,
then has to find out what was being saved, why it failed and where to look. This document says what a message has to
hold so that nobody has to, and how code has to treat an error so that there is a message at all. Each rule is written
so that it can be checked, many of them by a program.

The words MUST, SHOULD and MAY are used as in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119).

## What exists already

We looked for a standard that says what an error message in any program, in any language, must contain, and found none.
These cover a part each, and this draft is meant to fit beside them:

| Document | What it covers | What it leaves open |
|---|---|---|
| ISO 9241-13:1998, user guidance | Guidance for people using a program, with error management as one of its topics | Logs, exceptions and code |
| [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457), problem details | The form of an error in an HTTP answer. `detail` "ought to focus on helping the client correct the problem" | Every program that is not an HTTP API |
| [WCAG 2.2](https://www.w3.org/TR/WCAG22/), 3.3.1 and 3.3.3 | Mistakes in input: name the item, describe the error in text, suggest a correction | Errors that are not about input |
| [CWE-390](https://cwe.mitre.org/data/definitions/390.html), [CWE-1069](https://cwe.mitre.org/data/definitions/1069.html) | An error that is detected and not acted on, and an empty exception block | What to say |
| [CWE-209](https://cwe.mitre.org/data/definitions/209.html) | Messages that reveal sensitive information | What makes a message useful |
| [OpenTelemetry](https://opentelemetry.io/docs/specs/semconv/exceptions/exceptions-logs/), exceptions in logs | The names of the fields that record an exception | How the message is worded |
| [Google AIP-193](https://google.aip.dev/193) | Errors of Google's APIs: "brief but actionable" | Other programs |
| [Google's course on error messages](https://developers.google.com/tech-writing/error-messages/summary) | Good advice on wording | It is advice, with nothing to test against |
| [SARIF 2.1.0](https://docs.oasis-open.org/sarif/sarif/v2.1.0/sarif-v2.1.0.html) | The form in which a tool that checks code reports what it found | What an error message is |

## Words used here

- **Error**: anything that keeps a program from doing what it was asked to do.
- **Message**: the text a program gives about an error, wherever it goes.
- **Reader**: whoever gets the message. It can be a person using the program, a person repairing it, or a program that
  reads logs or repairs code.
- **Item**: the one thing the error is about, such as a file, an order or a setting.
- **Cause**: what made it fail, as far as the program knows.

## 1. An error is never lost

**EM-1.** Code that catches an error MUST do at least one of these: report it, pass it on, or recover from it.
Recovering without a word MUST be explained in a comment beside the code.

**EM-2.** An error raised because of another one MUST keep that one as its cause, in the way the language has for it.

**EM-3.** Code MUST NOT switch off the errors of a call unless it checks the result, or a comment beside it says why
the error does not matter.

**EM-4.** A program that stops because of an error MUST say so, and MUST end with a result that its caller can tell
from success.

## 2. A message has four parts

**EM-5.** A message SHOULD hold all four, and MUST hold at least three:

| Part | The question it answers | In the example |
|---|---|---|
| Action | What was being done? | Could not save |
| Item | To which one? | invoice 412 |
| Cause | Why did it fail? | the database is locked |
| Next step | What can the reader do? | Try again in a minute |

> Could not save invoice 412: the database is locked. Try again in a minute.

**EM-6.** The item MUST be named by a value that tells it apart from others, such as its number, name or path. "The
file" is not enough where there can be more than one.

**EM-7.** When a value is refused, the message SHOULD say what is accepted: "Port 99999 is not valid: choose one from 1
to 65535."

**EM-8.** A cause that is not known MUST NOT be made up. The message says that it is not known and where more can be
found.

**EM-9.** The next step MUST be something that the reader can do. "Contact your administrator" is one only when the
reader has one, and when the message says what to tell them.

**EM-21.** When something was being deleted, saved, sent or paid, the message SHOULD say what happened to it. Nobody
should have to guess whether the data is still there or whether a second try pays twice. When only a part was done, it
says which part. When that is not known, EM-8 holds for it as well.

> Nothing was deleted, because no backup could be made: no folder is set for backups. Set one under Settings, then try
> again.

## 3. A message fits its reader

| | A person using the program | A log, or a person repairing the program |
|---|---|---|
| Action, item, next step | Yes | Yes |
| Cause | In plain words, when it helps | In full, with the original error |
| Text of the original error | No | Yes |
| Stack trace, query, path on the server | No | Where it is needed |
| Passwords, keys, personal details | Never | Never |

**EM-10.** The text of a caught error MUST NOT be shown as it is to a person using the program. It goes to the log, and
the person gets a message of their own.

**EM-11.** A message MUST NOT hold a password, a key, a token or personal details, in a log either.

**EM-12.** When a person is shown an error whose cause is in the log, both SHOULD carry the same reference, so that one
can be found from the other.

**EM-13.** On a screen, the message MUST be text, and MUST be available to a screen reader when it appears.

## 4. A message can be found and compared

**EM-14.** The fixed words of a message SHOULD stand in the code as one text, with the values put into it, so that a
search for those words finds the place. Messages put together from many pieces cannot be found.

**EM-15.** Two different errors SHOULD NOT have the same words.

**EM-16.** An error that another program acts on MUST have a code or a type that does not change when the words do.
Programs MUST NOT decide by the words.

**EM-17.** Where an error is recorded as fields, these names SHOULD be used:

| Field | Holds | In RFC 9457 |
|---|---|---|
| `code` | A fixed name for this kind of error | `type` |
| `message` | The whole message | `title` and `detail` |
| `action` | What was being done | |
| `item` | The kind of item and the value that names it | `instance`, or a field of its own |
| `cause` | The original error | never sent to a person |
| `next_step` | What the reader can do | in `detail` |
| `place` | File, line and function | never sent to a person |

## 5. The words

**EM-18.** A message MUST be whole sentences in the language of its reader, and one that is translated MUST be
translated as a whole, with its values as named places in it.

**EM-19.** It SHOULD start with what happened. It SHOULD NOT blame the reader, joke, or apologise in place of helping.

**EM-20.** These words alone are not a message: "Error", "Failed", "Something went wrong", "Unexpected error",
"Invalid input", "Operation failed".

## Examples

| Before | After |
|---|---|
| `Save failed` | `Could not save invoice 412: the database is locked. Try again in a minute.` |
| `Invalid port` | `Port 99999 is not valid: choose one from 1 to 65535.` |
| `File not found` | `The settings file /etc/app.ini was not found. Create it, or set APP_CONFIG to its path.` |
| `Something went wrong` | `We could not send your order 881. Nothing was charged. Try again, or call us with that number.` |

Python:

```python
try:
    store.save(invoice)
except StoreLocked as error:
    raise SaveError(f"Could not save invoice {invoice.id}: the database is locked. Try again in a minute.") from error
```

PHP:

```php
try {
  $store->save($invoice);
}
catch (StoreLocked $error) {
  throw new SaveException("Could not save invoice {$id}: the database is locked. Try again in a minute.", 0, $error);
}
```

## Levels

A program can say which level it meets, for a named version of this document.

- **Level 1, nothing is lost:** EM-1 to EM-4, EM-10 and EM-11.
- **Level 2, a message helps:** level 1, and EM-5 to EM-9, EM-20 and EM-21.
- **Level 3, a message can be worked with:** every rule.

## How it can be checked

| Rules | By a program | What a person has to look at |
|---|---|---|
| EM-1, EM-2, EM-3 | Yes, from the code | Whether a reason given in a comment is a good one |
| EM-4 | In part | Errors that only show when the program runs |
| EM-5, EM-6, EM-20 | In part, from the words and values in the message | Whether the message is true |
| EM-7, EM-8, EM-9, EM-21 | No | All of it |
| EM-10 | Yes, where the code shows who sees the message | Messages handed over in another way |
| EM-11 | In part, by the names of the values | What the values hold |
| EM-12 to EM-19 | Not by this scanner yet | All of it |

### Rules of the scanner

[Error Message Scanner](README.md) checks what the table says it can. Its rules stand for these:

| Rule of the scanner | Rule here |
|---|---|
| `silent-catch` | EM-1 |
| `lost-cause` | EM-2 |
| `suppressed-error` | EM-3 |
| `no-message` | EM-4, EM-5 |
| `vague-message`, `weak-message` | EM-5, EM-6, EM-20 |
| `raw-error-on-screen` | EM-10 |

A scan without findings does not prove that a program meets a level. It proves that these checks found nothing.

## Open questions

1. Is three of the four parts the right minimum, or should it depend on the reader?
2. What do languages without exceptions need, such as C and Go, where an error is a value that can be left unread?
3. Should `code` have a form of its own, so that codes from different programs do not clash?
4. How is a message judged in languages other than English?
5. Which organisation should this be brought to once two tools that were made apart from each other can check it?

## Taking part

Open an issue at https://github.com/Easy-Life-Agents/error-message-scanner/issues with the number of the rule, what is
wrong with it and an example from real code. A number is never used again for another rule. Each change gets a new draft
number and is listed below.

| Draft | Date | Change |
|---|---|---|
| 1 | 31 December 2026 | First text |
| 2 | 1 January 2027 | EM-21 added: what happened to the data |
