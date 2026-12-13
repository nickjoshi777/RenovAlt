# Tests: sign-in never says whether an email is registered, and never mentions storage details
import os
import tempfile
import unittest
from unittest import mock

import services.database as database
import services.s3_storage_service as s3
from services import auth_service

ON = {"is_configured": True, "bucket_name": "test-bucket"}


class TestLoginMessages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = mock.patch.object(database, "DB_PATH", os.path.join(self.tmp.name, "test.db"))
        self.db.start()
        database.init_database()

    def tearDown(self):
        self.db.stop()
        self.tmp.cleanup()

    def test_unknown_email_with_cloud_storage(self):
        with mock.patch.object(s3, "get_aws_config", lambda: ON), \
                mock.patch.object(s3, "fetch_user_profile_from_s3", lambda email: None):
            ok, msg, _ = auth_service.login_user("nobody@example.invalid", "whatever1")
        self.assertFalse(ok)
        self.assertEqual(msg, "Invalid email or password.")

    def test_unknown_email_and_wrong_password_look_the_same(self):
        off = {"is_configured": False}
        with mock.patch.object(s3, "get_aws_config", lambda: off):
            auth_service.register_user("Test User", "user@example.invalid", "secret123")
            unknown = auth_service.login_user("nobody@example.invalid", "secret123")[1]
            wrong = auth_service.login_user("user@example.invalid", "wrong-password")[1]
            right = auth_service.login_user("user@example.invalid", "secret123")[0]
        self.assertEqual(unknown, wrong)
        self.assertNotIn("S3", unknown)
        self.assertTrue(right)


if __name__ == "__main__":
    unittest.main()
