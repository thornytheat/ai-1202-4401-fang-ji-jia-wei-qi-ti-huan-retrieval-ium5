from dataclasses import dataclass

from ..storage import Problem, as_object, key
from ..edition_reconciliation.scoping import (
    catalog_scope_digest,
    lexicon_scope_digest,
    reconciliation_scope_digest,
)
from ..edition_reconciliation.contracts import WIDE_SCOPE

SCOPED_DIGESTORS = {'catalog': catalog_scope_digest,
                    'lexicon': lexicon_scope_digest,
                    'reconciliation': reconciliation_scope_digest}


@dataclass(frozen=True)
class ReplacementSlipAction:
    action_id: str
    request_id: str
    kind: str
    item_id: str
    note: str | None

    @classmethod
    def read(cls, worksheet_payload):
        maintenance_book_row = as_object(worksheet_payload, 'feedback')
        description = key(maintenance_book_row['note'], 'note', 400) if maintenance_book_row.get('note') else None
        kind = key(maintenance_book_row.get('kind'), 'kind')
        item = maintenance_book_row.get('item_id')
        return cls(key(maintenance_book_row.get('action_id'), 'action_id'), key(maintenance_book_row.get('request_id'), 'request_id'),
                   kind, key(item, 'item_id') if item is not None else '', description)


@dataclass(frozen=True)
class ReplacementSlipBinding:
    decision_versions: dict
    live_versions: dict
    retrieval_key: str
    catalog_scope: str = WIDE_SCOPE
    lexicon_scope: str = WIDE_SCOPE

    def outdated(self, survey_observed, edition_loader=None):
        outdated = []
        for section, expected in self.live_versions.items():
            observed = survey_observed.get(section)
            if section in SCOPED_DIGESTORS:
                # 名册、叫法表与对版按车间作用域判失效：只改其他车间不影响本单回读。
                scope = self.catalog_scope if section == 'catalog' else self.lexicon_scope
                if edition_loader is not None:
                    edition = edition_loader(section, observed['head']['generation'])
                    digest = SCOPED_DIGESTORS[section](edition, scope)
                else:
                    digest = observed['digest']
                if digest != expected['digest']:
                    outdated.append(section)
            elif observed != expected:
                outdated.append(section)
        return sorted(outdated)

    def describe(self):
        return {'query_editions': self.decision_versions, 'live_editions': self.live_versions,
                'retrieval_key': self.retrieval_key, 'catalog_scope': self.catalog_scope,
                'lexicon_scope': self.lexicon_scope}
