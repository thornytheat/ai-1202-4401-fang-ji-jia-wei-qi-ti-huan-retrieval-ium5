from ..storage import fingerprint
from ..changeable_parts.changes import visible_entries
from ..gripper_terms.contracts import GripperTermsAlias
from .contracts import WIDE_SCOPE


def catalog_scope_digest(edition, scope):
    """名册对某车间可见的内容指纹：作用域无关查询取全厂，车间查询只取该车间条目。"""
    if edition.generation == 0:
        return fingerprint({'scope': scope, 'catalog': None})
    if scope == WIDE_SCOPE:
        in_scope = visible_entries(edition)
    else:
        in_scope = tuple(item for item in visible_entries(edition) if item.workshop == scope)
    return fingerprint({'scope': scope,
                        'catalog': sorted((item.part_number, item.accepted_from, item.accepted_until,
                                           item.pieces, item.jaw_opening, item.workshop, item.machine_family,
                                           item.usage_markers, item.permitted_readers, item.origin_marks)
                                          for item in in_scope)})


def lexicon_scope_digest(edition, scope):
    """叫法表对某作用域生效的规则指纹：该作用域规则叠加全厂规则，与检索时的读取口径一致。"""
    if edition.generation == 0:
        return fingerprint({'scope': scope, 'lexicon': None})
    rules = []
    for raw in edition.value or ():
        alias = GripperTermsAlias(**raw)
        if alias.scope in (scope, WIDE_SCOPE):
            rules.append((alias.source, alias.target, alias.priority, alias.scope))
    return fingerprint({'scope': scope, 'lexicon': sorted(rules)})


def reconciliation_scope_digest(edition, scope):
    """对版记录对某作用域有效的指纹：只统计该作用域与全厂通用记录。"""
    if edition.generation == 0:
        return fingerprint({'scope': scope, 'reconciliation': None})
    applicable = (scope, WIDE_SCOPE) if scope != WIDE_SCOPE else (WIDE_SCOPE,)
    records = sorted((raw['scope'], raw['catalog_generation'], raw['lexicon_generation'], raw.get('terms_digest', ''))
                     for raw in (edition.value or ()) if raw['scope'] in applicable)
    return fingerprint({'scope': scope, 'reconciliation': records})


def query_scope(service_order):
    return service_order.get('district', WIDE_SCOPE)


def scoped_live(maintenance_book_transaction, streams, now, scope, settings_fingerprint):
    """构造回执绑定的现行版本视图：名册/叫法/对版按车间作用域取指纹，其余流仍用全局 marker。"""
    digestors = {'catalog': catalog_scope_digest, 'lexicon': lexicon_scope_digest,
                 'reconciliation': reconciliation_scope_digest}
    live = {}
    for stream in streams:
        edition = maintenance_book_transaction.edition(stream, at=now)
        if stream in digestors:
            live[stream] = {'scope': scope, 'digest': digestors[stream](edition, scope),
                            'head': edition.marker}
        else:
            live[stream] = edition.marker
    live['settings'] = settings_fingerprint
    return live
