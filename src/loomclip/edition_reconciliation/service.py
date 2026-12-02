from dataclasses import asdict, replace

from ..storage import Problem, many
from .contracts import ReconciliationRecord, WIDE_SCOPE
from .scoping import lexicon_scope_digest


class EditionReconciliation:
    """登记「某车间叫法表已与某版名册对过版」，并据此判定补件单可用的名册版。"""

    stream = 'reconciliation'

    def update(self, maintenance_book_transaction, worksheet_form):
        parsed = []
        worksheet_rejects = []
        for position, raw in enumerate(many(worksheet_form.get('records'), 'records'), 1):
            try:
                parsed.append(ReconciliationRecord.read(raw))
            except Problem as error:
                worksheet_rejects.append({'row': position, 'reason': error.code})
        if worksheet_rejects:
            # 坏行不得让已生效的对版关系被静默整体替换。
            raise Problem('invalid_reconciliation', f'invalid reconciliation rows: {worksheet_rejects}')
        if not parsed:
            raise Problem('empty_reconciliation', 'at least one reconciliation record is required')
        scopes = [record.scope for record in parsed]
        if len(scopes) != len(set(scopes)):
            raise Problem('duplicate_reconciliation_scope', 'one record per scope in an edition')
        catalog_head = maintenance_book_transaction.edition('catalog').generation
        lexicon_head = maintenance_book_transaction.edition('lexicon').generation
        # 按作用域合并：本次提交覆盖同作用域旧记录，其他车间的既有对版继续保留。
        merged = {raw['scope']: ReconciliationRecord(**raw)
                  for raw in (maintenance_book_transaction.edition(self.stream).value or ())}
        for record in parsed:
            if record.catalog_generation > catalog_head:
                raise Problem('unknown_catalog_generation', str(record.catalog_generation), 404)
            if record.lexicon_generation > lexicon_head:
                raise Problem('unknown_lexicon_generation', str(record.lexicon_generation), 404)
            lexicon_edition = maintenance_book_transaction.edition('lexicon', generation=record.lexicon_generation)
            if lexicon_edition.generation == 0:
                raise Problem('unknown_lexicon_generation', str(record.lexicon_generation), 404)
            # 规则指纹由系统按对版当时的叫法表世代计算，忽略客户端自带值。
            merged[record.scope] = replace(record, terms_digest=lexicon_scope_digest(lexicon_edition, record.scope))
        records = [merged[scope] for scope in sorted(merged)]
        edition = maintenance_book_transaction.append(self.stream, worksheet_form.get('expected_generation'),
                                    worksheet_form.get('effective_at'), [asdict(record) for record in records])
        return {'edition': edition.marker, 'records': len(records), 'rejected': worksheet_rejects}

    def _active(self, maintenance_book_transaction, at):
        edition = maintenance_book_transaction.edition(self.stream, at=at)
        return edition, tuple(ReconciliationRecord(**raw) for raw in edition.value or ())

    def authorized_catalog(self, maintenance_book_transaction, scope, at):
        """返回该作用域在当前叫法下允许使用的名册版；没有已对版名册时显式拒绝签发。"""
        reconciliation_edition, records = self._active(maintenance_book_transaction, at)
        lexicon_edition = maintenance_book_transaction.edition('lexicon', at=at)
        # 全厂通用对版（scope='*'）覆盖所有车间；车间专属对版只服务该车间。
        applicable = (scope, WIDE_SCOPE) if scope != WIDE_SCOPE else (WIDE_SCOPE,)
        candidates = []
        for record in records:
            if record.scope not in applicable:
                continue
            # 按对版记录自身的作用域计算当前叫法指纹：叫法在该作用域未变，对版才继续有效。
            if record.terms_digest != lexicon_scope_digest(lexicon_edition, record.scope):
                continue
            catalog_edition = maintenance_book_transaction.edition('catalog', generation=record.catalog_generation)
            if catalog_edition.generation:
                candidates.append(catalog_edition)
        if not candidates:
            raise Problem('unreconciled_edition',
                          f'no reconciled catalog for scope {scope} under the current glossary', 409)
        catalog_edition = max(candidates, key=lambda edition: edition.generation)
        return catalog_edition, reconciliation_edition.marker, lexicon_edition.marker
