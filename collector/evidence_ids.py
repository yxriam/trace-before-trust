"""Persistent global evidence references; numeric labels remain legacy-compatible."""
import re
import uuid

TEXT_PATTERN = r'(?:E_[0-9a-f]{32}|E[1-9]\d*)'
MEDIA_PATTERN = r'(?:M_[0-9a-f]{32}|M[1-9]\d*)'
TEXT_REFERENCE = re.compile(r'\b' + TEXT_PATTERN + r'\b')
TEXT_CITATION = re.compile(r'\s*\[' + TEXT_PATTERN + r'[^\]]*\]')


def is_global(value, prefix=None):
    return isinstance(value, str) and bool(re.fullmatch((prefix or '[EM]') + r'_[0-9a-f]{32}', value))


def new_id(prefix):
    if prefix not in {'E', 'M'}:
        raise ValueError('Evidence prefix must be E or M')
    return prefix + '_' + uuid.uuid4().hex


def imported_id(namespace, prefix, original):
    """Stable migration of an old observation, not a content/identity inference."""
    scope = uuid.uuid5(uuid.NAMESPACE_URL, 'evidence-observation:' + str(namespace))
    return prefix + '_' + uuid.uuid5(scope, str(original)).hex


def sort_key(value):
    return (0, int(value[1:])) if re.fullmatch(r'E[1-9]\d*', value) else (1, value)
