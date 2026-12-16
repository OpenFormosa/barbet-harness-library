"""Two host-side helpers for weaknesses a user found in Barbet 1B SFT (12/5): it dropped a conversation's rule
after the first turn (0/8), and it could not fill a fixed set of JSON fields (0/12).

1. Rules that a program can check (starts with, ends with, contains, must not contain, at most N characters,
   exactly N lines, one JSON object) are kept, not hoped for:
   - echo: the rule is repeated with every user turn, not only stated once at the top (a 1B model attends to the
     last turn far more than to the first);
   - prefix: a required opening is written into the answer before the model continues;
   - check + one retry with the failed rule named. A still-failing answer is returned marked, not edited.
2. JSON fields: the host writes the braces, keys and quotes; the model only writes each value, up to the closing
   quote (string) or the next comma (number / null). The result always parses and always has every key; whether
   each value is right is still the model's job, and is measured separately.

`generate(prompt, stop=(), max_new_tokens=...) -> str` as made by doc_qa.barbet_generate.
"""
from __future__ import annotations

import json
import re

from .doc_qa import SYSTEM


# --------------------------------------------------------------------------- prompts
def render(system, turns, prefix=''):
    """Pangolin multi-turn prompt. turns: [(user, assistant or None)]; the last assistant is open."""
    text = f'<s><|system|>{system}\n'
    for user, assistant in turns:
        text += f'<|user_channel|>{user}\n<|assistant_channel|>'
        if assistant is not None:
            text += f'{assistant}</s>\n'
    return text + prefix


# --------------------------------------------------------------------------- rules
def check(rule, text):
    """-> list of failed rule parts (empty when the answer follows the rule). rule: dict with any of
    starts_with, ends_with, contains, not_contains, max_chars, lines, json_object."""
    t = text.strip()
    bad = []
    if rule.get('starts_with') and not t.startswith(rule['starts_with']):
        bad.append(f'要以「{rule["starts_with"]}」開頭')
    if rule.get('ends_with') and not t.endswith(rule['ends_with']):
        bad.append(f'要以「{rule["ends_with"]}」結尾')
    if rule.get('contains') and rule['contains'] not in t:
        bad.append(f'要出現「{rule["contains"]}」')
    if rule.get('not_contains') and rule['not_contains'] in t:
        bad.append(f'不能出現「{rule["not_contains"]}」')
    if rule.get('max_chars') and len(re.sub(r'\s', '', t)) > rule['max_chars']:
        bad.append(f'不能超過 {rule["max_chars"]} 個字')
    if rule.get('lines') and len([x for x in t.split('\n') if x.strip()]) != rule['lines']:
        bad.append(f'要剛好 {rule["lines"]} 行')
    if rule.get('json_object'):
        try:
            if not isinstance(json.loads(t), dict):
                raise ValueError
        except ValueError:
            bad.append('只能輸出一個 JSON 物件')
    return bad


def chat(rule, user_turns, generate, mode='plain', max_new_tokens=200):
    """Run a conversation under one rule. mode: 'plain' (rule once, in the system prompt), 'echo' (also repeated
    with every user turn), 'guard' (echo + forced opening + check and one retry).
    -> list of dict(user, answer, failed=[...], retried=bool)."""
    system = SYSTEM + '\n\n對話規則（每一次回答都要遵守）：' + rule['text']
    history, out = [], []
    for user in user_turns:
        shown = user if mode == 'plain' else f'{user}\n\n（請遵守規則：{rule["text"]}）'
        prefix = rule.get('starts_with', '') if mode == 'guard' else ''
        ans = prefix + generate(render(system, history + [(shown, None)], prefix), max_new_tokens=max_new_tokens)
        ans = ans.split('</s>')[0].strip()
        failed, retried = check(rule, ans), False
        if failed and mode == 'guard':
            note = f'{shown}\n\n（上一次的回答沒有遵守：{"；".join(failed)}。請重新回答，並遵守規則。）'
            ans2 = prefix + generate(render(system, history + [(note, None)], prefix), max_new_tokens=max_new_tokens)
            ans2 = ans2.split('</s>')[0].strip()
            retried = True
            if len(check(rule, ans2)) < len(failed):
                ans, failed = ans2, check(rule, ans2)
        history.append((shown, ans))
        out.append(dict(user=user, answer=ans, failed=failed, retried=retried))
    return out


# --------------------------------------------------------------------------- JSON fields
def fill_fields(text, fields, generate, instruction='從這段話抽出下列欄位，填成 JSON。沒有提到的欄位填 null。'):
    """fields: [(key, 'string'|'integer', description)]. -> (dict, raw_json). The host writes the structure."""
    desc = '\n'.join(f'- {k}（{"文字" if t == "string" else "整數"}）：{d}' for k, t, d in fields)
    user = f'{instruction}\n欄位：\n{desc}\n\n這段話：{text}'
    raw = '{'
    for n, (key, kind, _) in enumerate(fields):
        raw += ('' if n == 0 else ', ') + json.dumps(key, ensure_ascii=False) + ': '
        prompt = render(SYSTEM, [(user, None)], raw)
        if kind == 'string':
            v = generate(prompt, stop=('"', ',', '}', '\n'), max_new_tokens=40)
            v = v.strip()
            if v.startswith('null') or not v.startswith('"'):
                # the model chose not to open a string: null
                raw += 'null'
                continue
            body = generate(prompt + '"', stop=('"', '\n'), max_new_tokens=60)
            body = body.split('"')[0].split('\n')[0]
            raw += json.dumps(body, ensure_ascii=False)
        else:
            v = generate(prompt, stop=(',', '}', '\n'), max_new_tokens=8)
            m = re.match(r'\s*(-?\d+)', v)
            raw += m.group(1) if m else 'null'
    raw += '}'
    return json.loads(raw), raw
