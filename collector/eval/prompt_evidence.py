"""Request-local evidence aliases; the persistent source material is untouched."""
import copy
import json
import re

import evidence_ids


SCALAR_REFS = {'id', 'evidence_id', 'time_evidence_id'}
LIST_REFS = {'allowed_evidence_ids', 'related_fact_ids', 'evidence_ids', 'image_ids'}


def references(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key in SCALAR_REFS and isinstance(item, str):
                yield item
            elif key in LIST_REFS and isinstance(item, list):
                yield from (v for v in item if isinstance(v, str))
            else:
                yield from references(item)
    elif isinstance(value, list):
        for item in value:
            yield from references(item)


def translate(value, lookup, strip_metadata=False, strict=False):
    """Only reference fields are translated, never quotations or source prose."""
    def ref(item):
        if strict and item not in lookup:
            raise ValueError('模型引用了本批短编号以外的证据：' + str(item))
        return lookup.get(item, item)

    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if strip_metadata and key in {'legacy_id', 'display_label'}:
                continue
            if key in SCALAR_REFS and isinstance(item, str):
                result[key] = ref(item)
            elif key in LIST_REFS and isinstance(item, list):
                result[key] = [ref(v) if isinstance(v, str) else v for v in item]
            else:
                result[key] = translate(item, lookup, strip_metadata, strict)
        return result
    if isinstance(value, list):
        return [translate(item, lookup, strip_metadata, strict) for item in value]
    return value


def prepare(case):
    """Stable first-occurrence order, reserving any legacy aliases in mixed data."""
    try:
        material = json.loads(case['input'])
    except (ValueError, TypeError):
        return case, {}
    ordered = list(dict.fromkeys([*references(material), *references(case.get('media', []))]))
    if not any(evidence_ids.is_global(item) for item in ordered):
        return case, {}
    reserved = {item for item in ordered if re.fullmatch(r'[EM][1-9]\d*', item)}
    forward = {}
    counts = {'E': 0, 'M': 0}
    for item in ordered:
        if not evidence_ids.is_global(item):
            continue
        prefix = item[0]
        while True:
            counts[prefix] += 1
            alias = prefix + str(counts[prefix])
            if alias not in reserved:
                break
        forward[item] = alias
    converted = copy.deepcopy(case)
    converted['input'] = json.dumps(translate(material, forward, strip_metadata=True), ensure_ascii=False, indent=2)
    converted['media'] = translate(case.get('media', []), forward, strip_metadata=True)
    for check in converted.get('checks', []):
        if check['type'] in {'account_warning', 'allowed_ids'}:
            check['values'] = [forward.get(item, item) for item in check['values']]
    reverse = {alias: original for original, alias in forward.items()}
    reverse.update({item: item for item in reserved})
    return converted, reverse


def restore(value, mapping):
    return translate(value, mapping, strict=True)


def unpack(response):
    """Separate local transport evidence from the unmodified HTTP response."""
    return ({key: value for key, value in response.items() if key != '_local_evidence'},
            response.get('_local_evidence'))
