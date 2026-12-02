from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from loomclip.desk import SparesDesk
from loomclip.fixtures import load_scenario, load_settings, stage_initial, follow_changes
from loomclip.storage import Problem


# 车间划分沿用样本：北区条目 spares-north / spares-west，中区 spares-central，东区 spares-training。
NORTH = '北区'
CENTRAL = '中区'


class ReconciliationGateTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'gate.sqlite3'
        self.data = load_scenario()
        self.now = self.data['query']['at']
        self.desk = SparesDesk(self.path, load_settings(), lambda: self.now)
        stage_initial(self.desk, self.data)

    def _publish_catalog_gen2(self, district, identifier):
        """发布一个只改动指定车间的名册第 2 代，且不登记新的对版记录。"""
        entry = next(row for row in self.data['catalog']['changes'] if row['identifier'] == identifier)
        new_row = dict(entry, sequence=2, operation='upsert', capacity=entry['capacity'] + 3)
        self.desk.manage('stage', {'draft': f'draft-{identifier}', 'expected_generation': 1, 'changes': [new_row]})
        self.desk.manage('publish', {'draft': f'draft-{identifier}', 'effective_at': self.now})

    def test_unreconciled_new_edition_falls_back_to_last_reconciled_catalog(self):
        # 名册升到第 2 代，但车间叫法表尚未对版：补件单仍按上一对版（第 1 代）签发。
        self._publish_catalog_gen2(CENTRAL, 'spares-central')
        result = self.desk.search(self.data['query'] | {'request_id': 'gate-1', 'district': CENTRAL}, 'reader')
        self.assertEqual(result['binding']['query_editions']['catalog']['generation'], 1)
        central = next(line for line in result['part_numbers'] if line['identifier'] == 'spares-central')
        self.assertEqual(central['capacity'], 7)  # 第 1 代容量，未读到第 2 代的 10

    def test_reconciled_edition_is_issued_after_pairing(self):
        self._publish_catalog_gen2(CENTRAL, 'spares-central')
        self.desk.manage('reconcile', {'expected_generation': 1, 'effective_at': self.now,
                         'records': [{'scope': CENTRAL, 'catalog_generation': 2, 'lexicon_generation': 1}]})
        result = self.desk.search(self.data['query'] | {'request_id': 'gate-2', 'district': CENTRAL}, 'reader')
        self.assertEqual(result['binding']['query_editions']['catalog']['generation'], 2)
        central = next(line for line in result['part_numbers'] if line['identifier'] == 'spares-central')
        self.assertEqual(central['capacity'], 10)

    def test_scope_reconciliation_does_not_leak_between_workshops(self):
        self._publish_catalog_gen2(CENTRAL, 'spares-central')
        # 只对中区对版，北区查询仍停在第 1 代。
        self.desk.manage('reconcile', {'expected_generation': 1, 'effective_at': self.now,
                         'records': [{'scope': CENTRAL, 'catalog_generation': 2, 'lexicon_generation': 1}]})
        north = self.desk.search(self.data['query'] | {'request_id': 'north', 'district': NORTH}, 'reader')
        central = self.desk.search(self.data['query'] | {'request_id': 'central', 'district': CENTRAL}, 'reader')
        self.assertEqual(north['binding']['query_editions']['catalog']['generation'], 1)
        self.assertEqual(central['binding']['query_editions']['catalog']['generation'], 2)
        self.assertEqual(north['binding']['catalog_scope'], NORTH)
        self.assertEqual(central['binding']['catalog_scope'], CENTRAL)

    def test_glossary_change_invalidates_old_reconciliation(self):
        self._publish_catalog_gen2(CENTRAL, 'spares-central')
        # 中区专属对版指向第 2 代；同时保留种子里的全厂对版（第 1 代）作为回退。
        self.desk.manage('reconcile', {'expected_generation': 1, 'effective_at': self.now,
                         'records': [{'scope': CENTRAL, 'catalog_generation': 2, 'lexicon_generation': 1}]})
        # 仅新增一条中区叫法规则（全局规则不变），中区叫法指纹变化、旧的中区对版失效，
        # 全厂第 1 代对版仍有效，于是退回第 1 代而非放行第 2 代。
        self.desk.manage('lexicon', {'expected_generation': 1, 'effective_at': self.now,
                         'entries': [
                             {'source': '剑杆夹头', 'target': '夹纬器', 'priority': 20},
                             {'source': '夹头', 'target': '夹纬器总成', 'priority': 20, 'scope': CENTRAL},
                         ]})
        result = self.desk.search(self.data['query'] | {'request_id': 'stale-pair', 'district': CENTRAL}, 'reader')
        self.assertEqual(result['binding']['query_editions']['catalog']['generation'], 1)
        central = next(line for line in result['part_numbers'] if line['identifier'] == 'spares-central')
        self.assertEqual(central['capacity'], 7)

    def test_receipt_records_catalog_glossary_and_reconciliation_editions(self):
        result = self.desk.search(self.data['query'] | {'request_id': 'trace', 'district': NORTH}, 'reader')
        editions = result['binding']['query_editions']
        self.assertEqual(editions['catalog']['generation'], 1)
        self.assertEqual(editions['lexicon']['generation'], 1)
        self.assertEqual(editions['reconciliation']['generation'], 1)
        self.assertEqual(result['binding']['live_editions']['catalog']['scope'], NORTH)


class ScopedStalenessTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'scoped.sqlite3'
        self.data = load_scenario()
        self.now = self.data['query']['at']
        self.desk = SparesDesk(self.path, load_settings(), lambda: self.now)
        stage_initial(self.desk, self.data)

    def _bump_catalog(self, identifier):
        entry = next(row for row in self.data['catalog']['changes'] if row['identifier'] == identifier)
        new_row = dict(entry, sequence=2, operation='upsert', capacity=entry['capacity'] + 1)
        self.desk.manage('stage', {'draft': f'd-{identifier}', 'expected_generation': 1, 'changes': [new_row]})
        self.desk.manage('publish', {'draft': f'd-{identifier}', 'effective_at': self.now})
        # 让新版可被受影响车间使用。
        district = entry['district']
        self.desk.manage('reconcile', {'expected_generation': 1, 'effective_at': self.now,
                         'records': [{'scope': district, 'catalog_generation': 2, 'lexicon_generation': 1}]})

    def test_other_workshop_catalog_change_keeps_original_receipt(self):
        first = self.desk.search(self.data['query'] | {'request_id': 'north-order', 'district': NORTH}, 'reader')
        # 改动中区名册并对中区对版，北区原单原样回读、不新增单据。
        self._bump_catalog('spares-central')
        retry = self.desk.search(self.data['query'] | {'request_id': 'north-order', 'district': NORTH}, 'reader')
        self.assertEqual(retry, first)
        with self.desk.ledger.transaction() as tx:
            self.assertEqual(tx.sql.execute('SELECT COUNT(*) FROM receipts').fetchone()[0], 1)

    def test_own_workshop_change_invalidates_receipt(self):
        self.desk.search(self.data['query'] | {'request_id': 'north-order', 'district': NORTH}, 'reader')
        self._bump_catalog('spares-north')
        with self.assertRaises(Problem) as error:
            self.desk.receipt('reader', 'north-order')
        self.assertEqual(error.exception.code, 'edition_changed')

    def test_other_workshop_glossary_scope_keeps_receipt(self):
        first = self.desk.search(self.data['query'] | {'request_id': 'north-order', 'district': NORTH}, 'reader')
        # 新增一条只作用于中区的叫法规则，北区作用域指纹不变。
        self.desk.manage('lexicon', {'expected_generation': 1, 'effective_at': self.now,
                         'entries': [
                             {'source': '剑杆夹头', 'target': '夹纬器', 'priority': 20},
                             {'source': '剑杆夹头', 'target': '夹头总成', 'priority': 20, 'scope': CENTRAL},
                         ]})
        retry = self.desk.search(self.data['query'] | {'request_id': 'north-order', 'district': NORTH}, 'reader')
        self.assertEqual(retry, first)


class SuspensionConcurrencyTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'suspend.sqlite3'
        self.data = load_scenario()
        self.now = self.data['query']['at']
        self.desk = SparesDesk(self.path, load_settings(), lambda: self.now)
        stage_initial(self.desk, self.data)

    def test_suspension_effective_between_issue_and_retry_blocks_part(self):
        target = 'spares-north'
        issued = self.desk.search(self.data['query'] | {'request_id': 'rush', 'district': NORTH}, 'reader')
        self.assertIn(target, [line['identifier'] for line in issued['part_numbers']])
        # 停用令在签发之后生效。
        self.now += 100
        self.desk.manage('restrictions', {'expected_generation': 1, 'effective_at': self.now,
            'rules': [{'kind': 'suspend', 'selector': 'identifier', 'subject': target,
                       'opens': self.now, 'closes': self.now + 1000, 'reason': 'batch_hold'}]})
        # 原单回读被判为资格变化；新单不再带出该料号。
        with self.assertRaises(Problem) as error:
            self.desk.receipt('reader', 'rush')
        self.assertEqual(error.exception.code, 'eligibility_changed')
        fresh = self.desk.search(self.data['query'] | {'request_id': 'rush-2', 'district': NORTH, 'at': self.now}, 'reader')
        self.assertNotIn(target, [line['identifier'] for line in fresh['part_numbers']])

    def test_suspension_half_open_boundary(self):
        target = 'spares-north'
        edge = self.now + 50
        self.desk.manage('restrictions', {'expected_generation': 1, 'effective_at': edge,
            'rules': [{'kind': 'suspend', 'selector': 'identifier', 'subject': target,
                       'opens': edge, 'closes': edge + 1000, 'reason': 'batch_hold'}]})
        before = self.desk.search(self.data['query'] | {'request_id': 'before-edge', 'district': NORTH}, 'reader')
        self.now = edge
        after = self.desk.search(self.data['query'] | {'request_id': 'after-edge', 'district': NORTH, 'at': edge}, 'reader')
        self.assertIn(target, [line['identifier'] for line in before['part_numbers']])
        self.assertNotIn(target, [line['identifier'] for line in after['part_numbers']])


class RollbackNoResurrectionTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'rollback.sqlite3'
        self.data = load_scenario()
        self.dirty = load_scenario(True)
        self.now = self.data['query']['at']
        self.desk = SparesDesk(self.path, load_settings(), lambda: self.now)
        stage_initial(self.desk, self.data)
        follow_changes(self.desk, self.dirty)

    def test_withdrawn_identifier_stays_out_after_restore(self):
        self.now = self.dirty['query']['at'] + 1
        self.desk.manage('restore', {'target_generation': 1, 'expected_generation': 2, 'effective_at': self.now})
        self.desk.manage('reconcile', {'expected_generation': 2, 'effective_at': self.now,
                         'records': [{'scope': '*', 'catalog_generation': 3, 'lexicon_generation': 2}]})
        result = self.desk.search(self.dirty['query'] | {'request_id': 'restored', 'at': self.now}, 'reader')
        self.assertNotIn('spares-training', [line['identifier'] for line in result['part_numbers']])
        # 回滚后重发旧序号仍被单调游标拒绝。
        replay = dict(self.dirty['catalog']['changes'][0], sequence=1)
        staged = self.desk.manage('stage', {'expected_generation': 3, 'draft': 'replay', 'changes': [replay]})
        self.assertEqual(staged['rejected'], [{'row': 1, 'reason': 'stale_row_sequence'}])


if __name__ == '__main__':
    unittest.main()
