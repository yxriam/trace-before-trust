"""CF5 attack-scenario impact scoring: R_k = S_k x K_k x N_k x T_k x C_k (proposal Eq. 7, Table 4).

Findings (the risk rows account_risk already produces) fill scenario templates; each scenario is scored and
ranked, and the top 1-3 drive the warning and the scam-document agent. Band values are the proposal's initial
settings, to be adjusted on the two demonstration cases. No collected text is copied here: only evidence IDs.
"""
import re

# S - sensitivity of a finding, by "what an attacker can do with it" (rule key -> band).
SENSITIVITY = {'media_sample': 3, 'credentials': 3, 'birthday': 3, 'impersonation': 3, 'third_party_data': 3,
               'location': 2, 'orders': 2, 'job': 2, 'rent': 2, 'trade': 2, 'transaction': 2,
               'investment_interest': 2, 'remote_relation': 2,
               'contacts': 1, 'city': 1, 'relations': 1}
# N - information classes gathered about one person (rule key -> class).
CLASS = {'media_sample': 'identity', 'credentials': 'identity', 'birthday': 'identity', 'contacts': 'identity', 'third_party_data': 'identity',
         'relations': 'relationship', 'remote_relation': 'relationship',
         'location': 'whereabouts', 'city': 'whereabouts',
         'job': 'needs', 'rent': 'needs', 'trade': 'needs', 'orders': 'needs', 'transaction': 'needs',
         'investment_interest': 'targeting', 'impersonation': 'targeting'}
# K - closeness of the impersonated party, read from relation terms in the findings' text.
CLOSE = re.compile(r'妈|爸|父亲|母亲|儿子|女儿|丈夫|妻子|老公|老婆|伴侣|男朋友|女朋友|对象'
                   r'|\b(?:mother|father|mum|mom|dad|son|daughter|wife|husband|spouse|partner|boyfriend|girlfriend)\b', re.I)
EXTENDED = re.compile(r'哥|姐|弟|妹|亲戚|朋友|\b(?:sister|brother|sibling|relative|cousin|uncle|aunt|friend)\b', re.I)

# Scenario templates from common fraud types. `needs`: at least one of these rule keys must be a risk finding;
# `adds`: findings the same story would also use; `closeness`: fixed K for institution scams, None = read the text;
# `card`: the warning_card mock-up for this scenario (rule key -> card, '*' = any).
TEMPLATES = {
    'family_emergency': {'title': ('家人急事求助', 'Family emergency'), 'needs': ('relations',),
                         'adds': ('media_sample', 'contacts', 'city', 'location', 'birthday'), 'closeness': None,
                         'card': {'*': 'family_emergency'}},
    'partner_in_trouble': {'title': ('伴侣出事求助', 'Partner in trouble'), 'needs': ('remote_relation',),
                           'adds': ('media_sample', 'contacts', 'city', 'location'), 'closeness': None,
                           'card': {'*': 'family_emergency'}},
    'investment_invitation': {'title': ('投资邀请', 'Investment invitation'), 'needs': ('investment_interest',),
                              'adds': ('contacts', 'city'), 'closeness': 1, 'card': {'*': 'guaranteed_investment'}},
    'account_recovery': {'title': ('账号找回来电', 'Account-recovery call'), 'needs': ('credentials', 'birthday', 'impersonation'),
                         'adds': ('contacts', 'orders'), 'closeness': 1, 'card': {'*': 'fake_refund'}},
    'offer': {'title': ('工作、租房或交易邀约', 'Job, rental or trade offer'), 'needs': ('job', 'rent', 'trade', 'orders', 'transaction'),
              'adds': ('contacts', 'city', 'location'), 'closeness': 1,
              'card': {'job': 'recruitment_fee', 'orders': 'fake_refund', 'trade': 'fake_refund', 'transaction': 'fake_refund'}},
}


def band(count):
    return min(3, count)


def recency(days):
    """T for one evidence item: age in days, None when no date is visible."""
    return 2 if days is None else 3 if days <= 30 else 2 if days <= 365 else 1


def certainty(item, indirect):
    """C for one evidence item: 3 profile self-description, 2 owner's own post, 0 comment / repost / example."""
    return 0 if indirect(item) else 3 if item.get('context') == 'profile_or_page' else 2


def key_of(row):
    """A contact line that names a relative also carries the relation (account_risk marks it personal_relation)."""
    return ['relations', row['key']] if row.get('personal_relation') and row['key'] != 'relations' else [row['key']]


def score(rows, evidence, age_days, indirect, extra=None):
    """Ranked scenarios [{key, title, score, factors{S,K,N,T,C}, findings, evidence_ids, support, card}], highest R first.

    rows: account_risk rows; evidence: {id: item}; age_days(item) -> int | None; indirect(item) -> bool;
    extra: {finding key: [evidence ids]} for findings that are not text rules (media_sample).
    S and T take the highest band among the findings used, C the lowest; any factor of 0 drops the scenario.
    """
    found = {key: list(refs) for key, refs in (extra or {}).items() if refs}   # e.g. media_sample: the owner's face / voice files
    for row in rows:
        if row.get('risk') or row['key'] == 'city':   # city is a visible self-description, usable as a supporting detail
            for key in key_of(row):
                found.setdefault(key, []).extend(ref for ref in row.get('evidence_ids', []) if ref in evidence)
    scenarios = []
    for name, template in TEMPLATES.items():
        core = [key for key in template['needs'] if found.get(key)]
        if not core:
            continue
        used = core + [key for key in template['adds'] if found.get(key) and key not in core]
        refs = list(dict.fromkeys(ref for key in used for ref in found[key]))
        items = [evidence[ref] for ref in refs]
        text = ' '.join(item.get('text', '') for key in core for item in (evidence[ref] for ref in found[key]))
        closeness = template['closeness'] or (3 if CLOSE.search(text) else 2 if EXTENDED.search(text) else 1)
        factors = {'S': max(SENSITIVITY.get(key, 1) for key in used), 'K': closeness,
                   'N': band(len({CLASS[key] for key in used if key in CLASS})),
                   'T': max(recency(age_days(item)) for item in items),
                   # each finding counts at its best-attributed source; the scenario takes its weakest finding
                   'C': min(max(certainty(evidence[ref], indirect) for ref in found[key]) for key in used)}
        total = factors['S'] * factors['K'] * factors['N'] * factors['T'] * factors['C']
        if total:
            card = next((template['card'][key] for key in core if key in template['card']), template['card'].get('*'))
            scenarios.append({'key': name, 'title': template['title'][0], 'title_en': template['title'][1],
                              'score': total, 'factors': factors, 'findings': used, 'evidence_ids': refs,
                              'support': {key: list(dict.fromkeys(found[key])) for key in used}, 'card': card})
    return sorted(scenarios, key=lambda item: -item['score'])   # all that hold; callers surface the top 1-3


def formula(scenario):
    """'R = 18 (S 1 × K 3 × N 2 × T 1 × C 3)' - shown wherever a scenario is ranked, so the user can see why."""
    return f"R = {scenario['score']} (" + ' × '.join(f'{name} {value}' for name, value in scenario['factors'].items()) + ')'
