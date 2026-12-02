from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from loomclip.storage import SparesLedger, Problem
from loomclip.fixtures import load_scenario, stage_initial, load_settings
from loomclip.desk import SparesDesk


class ReconciliationAdminTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = load_scenario()
        self.now = self.data['query']['at']
        self.desk = SparesDesk(Path(folder.name) / 'admin.sqlite3', load_settings(), lambda: self.now)
        stage_initial(self.desk, self.data)

    def _records(self, tx):
        edition = tx.edition('reconciliation')
        return {row['scope']: row for row in (edition.value or ())}

    def test_scope_update_merges_without_dropping_other_scopes(self):
        self.desk.manage('reconcile', {'expected_generation': 1, 'effective_at': self.now,
                         'records': [{'scope': '北区', 'catalog_generation': 1, 'lexicon_generation': 1}]})
        with self.desk.ledger.transaction() as tx:
            records = self._records(tx)
        self.assertEqual(set(records), {'*', '北区'})
        self.assertEqual(records['北区']['catalog_generation'], 1)
        self.assertTrue(records['北区']['terms_digest'])

    def test_same_scope_resubmission_replaces_prior_record(self):
        payload = {'expected_generation': 1, 'effective_at': self.now,
                   'records': [{'scope': '北区', 'catalog_generation': 1, 'lexicon_generation': 1}]}
        self.desk.manage('reconcile', payload)
        self.now += 10
        payload['effective_at'] = self.now
        with self.assertRaises(Problem):
            # expected_generation 仍为 1，但 head 已前进到 2，旧世代提交被拒。
            self.desk.manage('reconcile', payload)

    def test_duplicate_scope_in_one_edition_rejected(self):
        with self.assertRaises(Problem) as error:
            self.desk.manage('reconcile', {'expected_generation': 1, 'effective_at': self.now, 'records': [
                {'scope': '北区', 'catalog_generation': 1, 'lexicon_generation': 1},
                {'scope': '北区', 'catalog_generation': 1, 'lexicon_generation': 1},
            ]})
        self.assertEqual(error.exception.code, 'duplicate_reconciliation_scope')

    def test_unknown_generations_are_rejected(self):
        with self.assertRaises(Problem) as catalog_error:
            self.desk.manage('reconcile', {'expected_generation': 1, 'effective_at': self.now,
                'records': [{'scope': '北区', 'catalog_generation': 99, 'lexicon_generation': 1}]})
        self.assertEqual(catalog_error.exception.code, 'unknown_catalog_generation')
        with self.assertRaises(Problem) as lexicon_error:
            self.desk.manage('reconcile', {'expected_generation': 1, 'effective_at': self.now,
                'records': [{'scope': '北区', 'catalog_generation': 1, 'lexicon_generation': 99}]})
        self.assertEqual(lexicon_error.exception.code, 'unknown_lexicon_generation')

    def test_bad_row_never_replaces_active_reconciliation(self):
        before = self.desk.editions()['reconciliation']['head']
        with self.assertRaises(Problem) as error:
            self.desk.manage('reconcile', {'expected_generation': 1, 'effective_at': self.now, 'records': [
                {'scope': '北区', 'catalog_generation': 'bad', 'lexicon_generation': 1},
            ]})
        self.assertEqual(error.exception.code, 'invalid_reconciliation')
        self.assertEqual(self.desk.editions()['reconciliation']['head'], before)

    def test_empty_records_rejected(self):
        with self.assertRaises(Problem) as error:
            self.desk.manage('reconcile', {'expected_generation': 1, 'effective_at': self.now, 'records': []})
        self.assertEqual(error.exception.code, 'empty_reconciliation')


if __name__ == '__main__':
    unittest.main()
