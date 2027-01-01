"""Objective-C: what reports an error, what nobody asks for or looks at, and where the text of a message is written."""

import time

import pytest

from error_message_scanner.scan import scan, scan_source


def read(body, more=""):
    """Scans the lines of one method."""
    code = f"{more}\n@implementation Shop\n- (BOOL)save:(Order *)order error:(NSError **)error {{\n{body}\n}}\n@end\n"
    return scan_source("Shop.m", code.encode())


def rules(body, more=""):
    return [finding.rule for finding in read(body, more).findings]


def texts(body, more=""):
    return [message.text for message in read(body, more).messages]


def project(folder, files, **options):
    for name, code in files.items():
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(code)
    return scan(folder, all_messages=True, **options)


@pytest.mark.parametrize("line, text, goes_to", [
    ('NSLog(@"Order failed");', "Order failed", "log"),
    ('DDLogError(@"Order failed");', "Order failed", "log"),
    ('os_log_error(log, "Order failed");', "Order failed", "log"),
    ('os_log_with_type(log, OS_LOG_TYPE_ERROR, "Order failed");', "Order failed", "log"),
    ('fprintf(stderr, "Order failed\\n");', "Order failed", "console"),
    ('NSAssert(order != nil, @"Order failed");', "Order failed", "console"),
    ('[NSException raise:@"Shop" format:@"Order failed"];', "Order failed", "caller"),
    ('@throw [NSException exceptionWithName:@"Shop" reason:@"Order failed" userInfo:nil];', "Order failed", "caller"),
    ('*error = [NSError errorWithDomain:D code:1 userInfo:@{NSLocalizedDescriptionKey: @"Order failed"}];',
     "Order failed", "caller"),
    ('*error = [[NSError alloc] initWithDomain:D code:1 userInfo:[NSDictionary dictionaryWithObject:@"Order failed" '
     "forKey:NSLocalizedDescriptionKey]];", "Order failed", "caller"),
    ('*error = [NSError errorWithDomain:D code:1 userInfo:[NSDictionary dictionaryWithObjectsAndKeys:@"Order failed", '
     "NSLocalizedDescriptionKey, nil]];", "Order failed", "caller"),
    ('[UIAlertController alertControllerWithTitle:@"Error" message:@"Order failed" preferredStyle:1];',
     "Error Order failed", "screen"),
    ('[[UIAlertView alloc] initWithTitle:@"Error" message:@"Order failed" delegate:nil cancelButtonTitle:@"OK" '
     "otherButtonTitles:nil];", "Error Order failed", "screen"),
    ('NSRunAlertPanel(@"Error", @"Order failed", @"OK", nil, nil);', "Order failed", "screen"),
])
def test_what_reports_an_error(line, text, goes_to):
    found = read(line).messages
    assert [(" ".join(one.text.split()), one.goes_to) for one in found] == [(text, goes_to)]


@pytest.mark.parametrize("line", [
    'NSLog(@"Order saved");', 'NSLog(@"Order saved without an error");', 'DDLogInfo(@"Order failed");',
    'os_log_with_type(log, OS_LOG_TYPE_INFO, "Order saved");', 'NSLog(@"%s %d", __FUNCTION__, __LINE__);',
    '[NSAlert alertWithMessageText:@"Delete?" defaultButton:@"Yes" alternateButton:@"No" otherButton:nil '
    'informativeTextWithFormat:@"This cannot be undone"];',
    '[UIAlertController alertControllerWithTitle:@"Delete?" message:@"This cannot be undone" preferredStyle:1];',
    "*error = [NSError errorWithDomain:NSCocoaErrorDomain code:NSUserCancelledError userInfo:nil];",
])
def test_what_is_no_error_message(line):
    assert read(line).messages == [] and read(line).findings == []


@pytest.mark.parametrize("line", [
    'NSError *e; if (![data writeToFile:path options:0 error:&e]) { NSLog(@"Could not write %@: %@", path, e); }',
    '@try { [order save]; } @catch (NSException *e) { NSLog(@"Could not save order %@: %@", order.id, e.reason); }',
    '[UIAlertController alertControllerWithTitle:@"Order not saved" message:error.localizedDescription '
    "preferredStyle:1];",
])
def test_the_error_is_the_cause(line):
    assert [one.status for one in read(line).messages] == ["good"] and rules(line) == []


def test_the_buttons_of_a_box_are_not_its_text():
    assert read('NSRunAlertPanel(@"Error", @"%@", @"OK", nil, nil, text);').findings == []
    (one,) = read('NSRunAlertPanel(@"Error", @"Order %@ failed", @"OK", nil, nil, order);').messages
    assert one.text == "Order %@ failed" and "which item" not in one.missing


def test_an_error_without_a_text():
    line = "*error = [NSError errorWithDomain:D code:1 userInfo:nil];"
    assert rules(line) == ["no-message"]
    assert rules('[NSException exceptionWithName:@"Shop" reason:nil userInfo:nil];') == ["no-message"]


# Errors that are caught.


@pytest.mark.parametrize("line, found", [
    ("@try { [order save]; } @catch (NSException *e) { }", ["silent-catch"]),
    ("@try { [order save]; } @catch (id e) { }", ["silent-catch"]),
    ("@try { [order save]; } @catch (...) { }", ["silent-catch"]),
    ("@try { [order save]; } @catch (NSException *e) { @throw; }", []),
    ("@try { [order save]; } @catch (NSException *e) { @throw e; }", []),
    ("@try { [order save]; } @catch (NSException *e) { /* error-scan: ok it is optional */ }", []),
    ("[api send:order success:^(id r) { } failure:^(NSError *e) { }];", ["silent-catch"]),
    ('[api send:order success:^(id r) { } failure:^(NSError *e) { NSLog(@"Could not send order %@: %@", order, e); }];',
     []),
])
def test_an_error_that_is_caught(line, found):
    assert rules(line) == found


def test_a_cause_that_is_lost():
    found = rules('@try { [order save]; } @catch (NSException *e) { [NSException raise:@"Shop" format:@"Not saved"]; }')
    assert "lost-cause" in found


# Errors that nobody asks for, or looks at.


@pytest.mark.parametrize("line, said", [
    ("[data writeToFile:path options:0 error:nil];", "nobody asks it to"),
    ("[data writeToFile:path options:0 error:NULL];", "nobody asks it to"),
    ("[context save:nil];", "nobody asks it to"),
    ("[data writeToFile:path atomically:YES];", "only in its result"),
    ("[api send:order success:nil failure:nil];", "Nothing is given here to run"),
    ("[api load:^(NSData *d, NSError *e) { [self show:d]; }];", "never looks at it"),
    ("NSError *e; [data writeToFile:path options:0 error:&e];", ""),
    ("NSError *e = nil; BOOL done = [data writeToFile:path options:0 error:&e]; return done;", ""),
])
def test_an_error_nobody_asks_for(line, said):
    (one,) = read(line).findings
    assert one.rule == "suppressed-error" and said in one.problem
    assert "// error-scan: ok <your reason>" in one.suggestion


@pytest.mark.parametrize("line", [
    "(void)[data writeToFile:path options:0 error:nil];",
    "[files removeItemAtPath:path error:nil];",
    "[self finishWith:data error:nil];",
    "if (![context save:error]) { return NO; }",
    "if (![data writeToFile:path atomically:YES]) { return NO; }",
    "NSError *e; [context save:&e]; if (e) { [self show:e]; }",
    "[api load:^(NSData *d, NSError *e) { if (e) { return; } [self show:d]; }];",
    "[api load:^(NSData *d, NSError * __unused e) { [self show:d]; }];",
    "[data writeToFile:path options:0 error:nil]; // error-scan: ok it is a copy",
])
def test_an_error_that_is_looked_at_or_left_on_purpose(line):
    assert rules(line) == []


def test_a_method_of_this_file_that_gives_an_error():
    more = "@implementation Api\n- (BOOL)ship:(Order *)order error:(NSError **)error { return NO; }\n@end"
    assert rules("[api ship:order error:nil];", more) == ["suppressed-error"]
    assert rules("[api ship:order error:nil];") == []


# Where the text is written.


@pytest.mark.parametrize("body, more", [
    ('NSString *text = @"Order failed"; DDLogError(@"%@", text);', ""),
    ('NSString *text = [NSString stringWithFormat:@"Order failed"]; DDLogError(@"%@", text);', ""),
    ('DDLogError(@"%@", NSLocalizedString(@"Order failed", @"a remark"));', ""),
    ('DDLogError(@"%@", kText);', 'static NSString *const kText = @"Order failed";'),
    ("DDLogError(TEXT);", '#define TEXT @"Order failed"'),
    ("DDLogError(TEXT);", '#define TEXT NSLocalizedString(@"Order failed", @"a remark")'),
    ('TELL(@"Order failed");', "#define TELL(...) DDLogError(__VA_ARGS__)"),
    ('tell(@"Order failed");', "static void tell(NSString *text) { DDLogError(text); }"),
    ('NSDictionary *info = @{NSLocalizedDescriptionKey: @"Order failed"};\n'
     "*error = [NSError errorWithDomain:D code:1 userInfo:info];", ""),
])
def test_a_text_written_in_another_place(body, more):
    assert "Order failed" in [" ".join((text or "").split()) for text in texts(body, more)]


def test_details_that_are_put_together_later_are_not_judged():
    found = read("NSMutableDictionary *info = [NSMutableDictionary dictionary];\n"
                 'info[NSLocalizedDescriptionKey] = @"Order failed";\n'
                 "*error = [NSError errorWithDomain:D code:1 userInfo:info];")
    assert [one.status for one in found.messages] == ["not-judged"] and found.findings == []


def test_texts_in_other_files(tmp_path):
    result = project(tmp_path, {
        "Tell.h": '#import <Foundation/Foundation.h>\n#define NOT_SAVED @"Order failed"\nvoid tell(NSString *text);\n',
        "Tell.c": "void warn_all(const char *text) { fputs(text, stderr); }\n",
        "Tell.m": '#import "Tell.h"\nvoid tell(NSString *text) { DDLogError(text); }\n',
        "Shop.m": '#import "Tell.h"\n@implementation Shop\n- (void)save {\n  DDLogError(NOT_SAVED);\n'
                  '  tell(@"Order lost");\n  warn_all("Order gone");\n}\n@end\n',
    })
    found = {one.line: one for one in result.messages if one.path == "Shop.m"}
    assert {line: one.text for line, one in found.items()} == {4: "Order failed", 5: "Order lost", 6: "Order gone"}
    assert (found[4].written_path, found[4].written_line) == ("Tell.h", 2)


def test_the_method_is_named():
    (one,) = read('DDLogError(@"Order failed");').messages
    assert (one.function, one.language) == ("save:error:", "Objective-C")


# Files of other languages that end in the same way.


def test_a_file_of_matlab_is_not_objective_c(tmp_path):
    result = project(tmp_path, {
        "a.m": "% Saves the order\nerror('Order failed')\n", "b.m": "function save(order)\nend\n",
        "Shop.m": '#import "a.h"\nvoid f(void) { DDLogError(@"Order failed"); }\n', "c.mm": "int a;\n",
    })
    assert result.languages == {"Objective-C": 1}
    assert result.unchecked == {"MATLAB": 2, "Objective-C++": 1}


# Code its parser cannot read by itself.


@pytest.mark.parametrize("code", [
    'typedef NS_ENUM(NSInteger, Kind) { One, Two };\nvoid save(void) { DDLogError(@"Order failed"); }',
    'void save(NSString * _Nonnull a, id _Nullable b) { DDLogError(@"Order failed"); }',
    'void old(void) API_DEPRECATED("no", ios(2.0, 8.0));\nvoid save(void) { DDLogError(@"Order failed"); }',
    'void save(void) { @weakify(self); DDLogError(@"Order failed"); }',
])
def test_code_with_macros(code):
    found = scan_source("a.m", code.encode())
    assert [(one.text, one.function) for one in found.messages] == [("Order failed", "save")]


def test_a_broken_file_is_read_as_far_as_it_goes():
    result = scan_source("a.m", b'void f(void) { DDLogError(@"Order failed"); }\nvoid g( { ] = ;\n')
    assert result.partly_read and [one.text for one in result.messages] == ["Order failed"]


@pytest.mark.parametrize("code", [
    "void f(void) { " + "[" * 3_000 + "a b" + "]" * 3_000 + "; }",
    "void f(void) { [a " + "b:c " * 30_000 + "]; }",
    "void f(void) { [a b:" + "^(NSError *e) { [a b:" * 1_500 + "c" + "]; }" * 1_500 + "]; }",
    "void f(void) { " + "NSError *e; [a save:&e];\n" * 10_000 + "}",
    "void f(void) { " + "[a writeToFile:b options:0 error:nil];\n" * 10_000 + "}",
    "void f(void) { " + "@try { [a b]; } @catch (NSException *e) { }\n" * 5_000 + "}",
    "void f(void) { DDLogError(" + "[NSString stringWithFormat:@\"%@\", " * 2_000 + "a" + "]" * 2_000 + "); }",
    "void f(void) { [NSError errorWithDomain:a code:1 userInfo:@{" + "NSLocalizedDescriptionKey: @\"a\", " * 20_000
    + "}]; }",
    "@implementation A\n" + "- (void)a:(id)b { NSLog(@\"failed\"); }\n" * 10_000 + "@end",
    "@implementation A\n- (void)a" + ":(NSError **)b c" * 10_000 + " { }\n@end",
    "#define A _(" + '"a" ' * 50_000 + "\nvoid f(void) { NSLog(A); }",
    "X_DEPRECATED(" * 20_000, "NS_ENUM(" * 20_000, "@onExit " * 30_000,
])
def test_a_file_made_to_keep_it_busy(code):
    begun = time.process_time()
    scan_source("a.m", code.encode())
    assert time.process_time() - begun < 15


def test_an_error_read_in_one_method_is_not_read_in_another():
    gives = "NSError *e; [data writeToFile:path options:0 error:&e];"
    reads = '- (void)other { NSError *e; [api a:1 error:&e]; if (e) { NSLog(@"Could not write %@: %@", path, e); } }'
    assert rules(gives, reads) == ["suppressed-error"]
    assert rules(gives + " [api run:^{ [self show:e]; }];", reads) == []


def test_a_catch_inside_a_macro_is_not_lost_without_a_word():
    found = read("RUN_IT( @try { [a b]; } @catch (id e) { } )")
    assert found.findings or found.partly_read
