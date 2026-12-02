from unittest.mock import patch

from django.db.transaction import TransactionManagementError
from django.test import SimpleTestCase

from webcaf.webcaf.utils.organisation_names import (
    lock_organisation_identities,
    normalise_organisation_name,
)


class OrganisationNamesTest(SimpleTestCase):
    def test_normalisation_uses_casefold_and_all_whitespace(self):
        self.assertEqual(normalise_organisation_name("  STRAẞE\t Council\u00a0 "), "strasse council")

    def test_locks_require_a_transaction(self):
        with patch("webcaf.webcaf.utils.organisation_names.connection") as connection:
            connection.in_atomic_block = False
            with self.assertRaises(TransactionManagementError):
                lock_organisation_identities(names=["Test Council"])
            connection.cursor.assert_not_called()

    def test_lock_keys_are_stable_normalised_deduplicated_and_sorted(self):
        with patch("webcaf.webcaf.utils.organisation_names.connection") as connection:
            connection.in_atomic_block = True
            execute = connection.cursor.return_value.__enter__.return_value.execute
            lock_organisation_identities(names=["Test Council", "test  COUNCIL", "Other Council", "  "])
            first_calls = execute.call_args_list
            execute.reset_mock()
            lock_organisation_identities(names=["OTHER\tCouncil", "TEST COUNCIL"])
            self.assertEqual(execute.call_args_list, first_calls)
        self.assertEqual(len(first_calls), 2)
        self.assertTrue(all(call.args[0] == "SELECT pg_advisory_xact_lock(%s)" for call in first_calls))
        keys = [call.args[1][0] for call in first_calls]
        self.assertEqual(keys, sorted(keys))
        self.assertTrue(all(-(2**63) <= key < 2**63 for key in keys))
        self.assertNotIn("Council", repr(first_calls))

    def test_names_and_codes_share_one_sorted_private_lock_batch(self):
        with patch("webcaf.webcaf.utils.organisation_names.connection") as connection:
            connection.in_atomic_block = True
            execute = connection.cursor.return_value.__enter__.return_value.execute
            lock_organisation_identities(names=["Test Council", " test  COUNCIL "], gss_codes=["E06000001"] * 2)
            first_calls = execute.call_args_list
            execute.reset_mock()
            lock_organisation_identities(names=["TEST COUNCIL"], gss_codes=[" E06000001 ", ""])
            self.assertEqual(execute.call_args_list, first_calls)
        keys = [call.args[1][0] for call in first_calls]
        self.assertEqual(len(keys), 2)
        self.assertEqual(keys, sorted(keys))
        self.assertNotIn("E06000001", repr(first_calls))
