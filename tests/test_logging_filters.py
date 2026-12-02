import logging
from io import StringIO

from django.test import SimpleTestCase

from webcaf.logging_filters import ExcludeEmailQueriesFilter


class ExcludeEmailQueriesFilterTest(SimpleTestCase):
    def capture_handler_output(self, logger):
        handler = next(handler for handler in logger.handlers if isinstance(handler, logging.StreamHandler))
        output = StringIO()
        previous_stream = handler.setStream(output)
        self.addCleanup(handler.setStream, previous_stream)
        return output

    def test_sql_without_email_addresses_is_still_logged(self):
        record = logging.makeLogRecord({"msg": "SELECT %s", "args": ("organisation",)})
        self.assertTrue(ExcludeEmailQueriesFilter().filter(record))

    def test_withholds_queries_with_email_addresses_in_literals_or_parameters(self):
        for email in ("person@example.gov.uk", '"quoted local part"@example.gov.uk', "invalid@address"):
            for msg, args in ((f"INSERT '{email}'", ()), ("INSERT params=%s", (email,))):
                with self.subTest(email=email, msg=msg):
                    record = logging.makeLogRecord({"msg": msg, "args": args})
                    self.assertFalse(ExcludeEmailQueriesFilter().filter(record))

    def test_configured_database_handler_filters_parent_and_descendant_records(self):
        output = self.capture_handler_output(logging.getLogger("django.db.backends"))
        for name in ("django.db.backends", "django.db.backends.schema", "django.db.backends.schema.child"):
            with self.subTest(logger=name):
                logger = logging.getLogger(name)
                output.seek(0)
                output.truncate()
                logger.warning("SELECT organisation")
                logger.warning("INSERT 'person@example.gov.uk'")
                logger.warning("INSERT params=%s", ('"quoted local part"@example.gov.uk',))
                emitted = output.getvalue()
                self.assertEqual(emitted.count("SELECT organisation"), 1)
                self.assertNotIn("@", emitted)
                self.assertNotIn("INSERT", emitted)

    def test_database_email_filter_does_not_silence_unrelated_application_messages(self):
        output = self.capture_handler_output(logging.getLogger())
        logging.getLogger("webcaf.test_logging_filters").warning("Diagnostic marker: @")
        self.assertIn("Diagnostic marker: @", output.getvalue())
