# Tests: every text passed to t() has a German version, and placeholders match
import glob
import re
import string
import unittest
from unittest import mock

from services import i18n

# t("...") or t('...') with a plain string literal as the first argument
_CALL = re.compile(r"""\bt\(\s*(?:"((?:[^"\\\n]|\\.)*)"|'((?:[^'\\\n]|\\.)*)')\s*[,)]""")
FILES = glob.glob("views/*.py") + glob.glob("services/*.py") + ["main.py"]
# The old intake wizard isn't translated; i18n.py only has examples in its docstring.
SKIP = ("views/step_", "views/navigation.py", "views/create_project_view.py", "services/i18n.py")


def _keys():
    found = {}
    for path in FILES:
        if path.startswith(SKIP):
            continue
        src = open(path, encoding="utf-8").read()
        for m in _CALL.finditer(src):
            text = m.group(1) if m.group(1) is not None else m.group(2)
            text = text.replace('\\"', '"').replace("\\'", "'")
            found.setdefault(text, path)
    return found


def _fields(text):
    return sorted(f for _, f, _, _ in string.Formatter().parse(text) if f)


class TestGerman(unittest.TestCase):
    def test_every_text_has_german(self):
        german = i18n._german()
        missing = {k: p for k, p in _keys().items() if k not in german}
        self.assertEqual(missing, {}, f"{len(missing)} texts have no German version")

    def test_placeholders_match(self):
        bad = {k: v for k, v in i18n._german().items() if _fields(k) != _fields(v)}
        self.assertEqual(bad, {})

    def test_switch(self):
        with mock.patch.object(i18n, "current", lambda: "de"):
            self.assertEqual(i18n.t("Language"), "Sprache")
        with mock.patch.object(i18n, "current", lambda: "en"):
            self.assertEqual(i18n.t("Language"), "Language")


if __name__ == "__main__":
    unittest.main()
