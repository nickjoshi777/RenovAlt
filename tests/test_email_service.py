# Tests: emails are built correctly and nothing is sent without settings
import unittest
from unittest import mock

from services import email_service


class FakeSMTP:
    sent = []

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port = host, port

    def starttls(self, context=None):
        pass

    def login(self, user, password):
        self.user = user

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


SETTINGS = {"SMTP_HOST": "smtp.example.invalid", "SMTP_USER": "sender@example.invalid",
            "SMTP_PASSWORD": "x", "EMAIL_FROM": "RenovAIte <noreply@example.invalid>"}


class TestEmail(unittest.TestCase):
    def setUp(self):
        FakeSMTP.sent = []

    def test_not_configured(self):
        with mock.patch.object(email_service, "_setting", lambda n: ""):
            self.assertFalse(email_service.is_configured())
            self.assertEqual(email_service.send_email("a@example.invalid", "s", "t")[0], False)

    def test_sends_with_attachment(self):
        with mock.patch.object(email_service, "_setting", lambda n: SETTINGS.get(n, "")), \
                mock.patch.object(email_service.smtplib, "SMTP", FakeSMTP):
            ok, _ = email_service.send_email("user@example.invalid", "Your offer", "Text", "<p>Text</p>",
                                             [("brief.txt", b"Brief", "text/plain")])
        self.assertTrue(ok)
        msg = FakeSMTP.sent[0]
        self.assertEqual(msg["To"], "user@example.invalid")
        self.assertEqual(msg["From"], "RenovAIte <noreply@example.invalid>")
        self.assertEqual([p.get_filename() for p in msg.iter_attachments()], ["brief.txt"])

    def test_failure_is_reported(self):
        class Broken(FakeSMTP):
            def login(self, user, password):
                raise OSError("refused")
        with mock.patch.object(email_service, "_setting", lambda n: SETTINGS.get(n, "")), \
                mock.patch.object(email_service.smtplib, "SMTP", Broken):
            self.assertEqual(email_service.send_email("user@example.invalid", "s", "t"),
                             (False, "The email couldn't be sent."))


if __name__ == "__main__":
    unittest.main()
