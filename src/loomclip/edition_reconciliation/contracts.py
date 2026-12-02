from dataclasses import dataclass

from ..storage import Problem, as_object, key, whole

WIDE_SCOPE = '*'


@dataclass(frozen=True)
class ReconciliationRecord:
    # 作用域：车间（district）或 '*' 表示全厂通用对版。
    scope: str
    # 已与该车间叫法表核对过的名册世代。
    catalog_generation: int
    # 对版当时所依据的叫法表世代（用于回执追溯，不参与后续匹配）。
    lexicon_generation: int
    # 对版当时该作用域生效的叫法规则指纹；当前叫法指纹与之相同才允许沿用该名册版。
    terms_digest: str = ''

    @classmethod
    def read(cls, raw):
        maintenance_book_row = as_object(raw, 'reconciliation record')
        unknown = sorted(maintenance_book_row.keys() - {'scope', 'catalog_generation', 'lexicon_generation', 'terms_digest'})
        if unknown:
            raise Problem('unrecognized_reconciliation_field', ', '.join(unknown))
        scope = key(maintenance_book_row.get('scope', WIDE_SCOPE), 'scope')
        catalog_generation = whole(maintenance_book_row.get('catalog_generation'), 'catalog_generation', 1)
        lexicon_generation = whole(maintenance_book_row.get('lexicon_generation'), 'lexicon_generation', 1)
        terms_digest = key(maintenance_book_row.get('terms_digest', ''), 'terms_digest') if maintenance_book_row.get('terms_digest') else ''
        return cls(scope, catalog_generation, lexicon_generation, terms_digest)
