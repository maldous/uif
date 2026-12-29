import copy
import hashlib
import json
import unittest
import uuid

from uif.linear_scope import (
    ScopeNormalizationError,
    native_scope_sha256,
    normalize_issue_scope,
)


def key(number):
    return "".join(("S", "Y", "N", "-", str(number)))


FIRST_ID, SECOND_ID, ISSUE_ID, OTHER_ID = (str(uuid.uuid4()) for _ in range(4))
BASE = "https://" + "linear.app/" + "example/issue/"
FIRST_URL = BASE + key(1) + "/synthetic-one?view=full&x=%2F#part"
SECOND_URL = BASE + key(2) + "/synthetic-two"
FIRST = f'<issue id="{FIRST_ID}" label="{key(1)}" href="{FIRST_URL}" />'
SECOND = f'<issue id="{SECOND_ID}" label="{key(2)}" href="{SECOND_URL}" />'
FIRST_MD = f'[{key(1)}]({FIRST_URL})'
SECOND_MD = f'[{key(2)}]({SECOND_URL})'


def issue(description):
    return {"title": "Synthetic café 🧪", "description": description,
            "identifier": key(3), "id": ISSUE_ID, "extra": {"status": "unchanged"}}


def expected(value):
    fields = [value[key] for key in ("id", "identifier", "title", "description")]
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False).encode()).hexdigest()


class LinearScopeTests(unittest.TestCase):
    def test_native_serialization_uses_exact_order_unicode_and_default_separators(self):
        value = issue("Retain\r\n\tUnicode é and trailing spaces  \n")
        self.assertEqual(native_scope_sha256(value), expected(value))
        compact = json.dumps([value[key] for key in
                              ("id", "identifier", "title", "description")],
                             ensure_ascii=False, separators=(",", ":"))
        self.assertNotEqual(native_scope_sha256(value), hashlib.sha256(compact.encode()).hexdigest())

    def test_two_links_full_urls_order_other_bytes_and_fields_are_preserved(self):
        value = issue(f"Before\r\n{SECOND}\tthen {FIRST}\n<div>literal</div>  \n")
        before = copy.deepcopy(value)
        target = issue(f"Before\r\n{SECOND_MD}\tthen {FIRST_MD}\n<div>literal</div>  \n")
        result = normalize_issue_scope(value, expected(target))
        self.assertEqual(result, target)
        self.assertEqual(value, before)
        self.assertIsNot(result, value)
        self.assertIs(result["extra"], value["extra"])

    def test_already_matching_literal_renderer_example_is_not_rewritten(self):
        value = issue(f"Literal example: `{FIRST}` and <b>HTML</b>")
        self.assertIs(normalize_issue_scope(value, expected(value)), value)

    def test_non_issue_html_is_never_canonicalized(self):
        value = issue("<b>literal</b>&amp;\n")
        self.assertIs(normalize_issue_scope(value, expected(value)), value)
        with self.assertRaises(ScopeNormalizationError):
            normalize_issue_scope(value, expected(issue("literal&\n")))

    def test_changed_requirements_or_other_scope_fields_cannot_match_old_scope(self):
        target = issue(FIRST_MD)
        for value in [issue(FIRST + "\nNew requirement"),
                      dict(issue(FIRST), title="Changed title"),
                      dict(issue(FIRST), identifier=key(4)),
                      dict(issue(FIRST), id=OTHER_ID)]:
            with self.subTest(value=value), self.assertRaises(ScopeNormalizationError):
                normalize_issue_scope(value, expected(target))

    def test_unknown_renderer_syntax_is_not_rewritten(self):
        variants = [FIRST.replace(FIRST_ID, 'invalid'),
                    FIRST.replace(' label=', ' extra="unknown" label='),
                    FIRST.replace(f'label="{key(1)}"', f'label="{key(0)}"'),
                    FIRST.replace("https://" + "linear.app/", "https://example.invalid/"),
                    FIRST.replace('id="', "id='", 1),
                    FIRST.replace(' />', '/>'),
                    FIRST.replace(FIRST_ID, "A" + FIRST_ID[1:], 1)]
        for markup in variants:
            with self.subTest(markup=markup), self.assertRaises(ScopeNormalizationError):
                normalize_issue_scope(issue(markup), expected(issue(FIRST_MD)))

    def test_valid_projection_does_not_unescape_or_modify_other_markup(self):
        value = issue(FIRST + ' <b data-x="&amp;">literal</b>')
        target = issue(FIRST_MD + ' <b data-x="&amp;">literal</b>')
        self.assertEqual(normalize_issue_scope(value, expected(target)), target)

    def test_null_description_can_match_but_is_not_coerced_to_empty(self):
        value = issue(None)
        self.assertIs(normalize_issue_scope(value, expected(value)), value)
        with self.assertRaises(ScopeNormalizationError):
            normalize_issue_scope(value, expected(issue("")))

    def test_bad_expected_hash_is_a_typed_error(self):
        for digest in (None, "", "A" * 64, "0" * 63, 1):
            with self.subTest(digest=digest), self.assertRaises(ScopeNormalizationError):
                normalize_issue_scope(issue(FIRST), digest)

    def test_invalid_native_shape_is_a_typed_error(self):
        for value in (None, [], {}, dict(issue(""), title=1),
                      dict(issue(""), description={}), dict(issue(""), id=None)):
            with self.subTest(value=value), self.assertRaises(ScopeNormalizationError):
                normalize_issue_scope(value, "0" * 64)


if __name__ == "__main__":
    unittest.main()
