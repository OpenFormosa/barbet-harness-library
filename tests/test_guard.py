"""Rule checks and host-written JSON, with a scripted fake model."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from barbet_inference import guard as G  # noqa: E402


def test_checks():
    assert G.check(dict(starts_with='報告老師：'), '報告老師：好的') == []
    assert G.check(dict(not_contains='的'), '我的天') == ['不能出現「的」']
    assert G.check(dict(max_chars=5), '一 二 三 四 五') == []
    assert G.check(dict(lines=3), 'a\nb\nc') == [] and G.check(dict(lines=3), 'a\nb')
    assert G.check(dict(json_object=True), '{"a": 1}') == [] and G.check(dict(json_object=True), '好的 {"a":1}')


def test_guard_forces_the_opening_and_retries():
    seen = []

    def fake(prompt, stop=(), max_new_tokens=0):
        seen.append(prompt)
        return '夜市很熱鬧。</s>' if len(seen) % 2 else '夜市很熱鬧，完畢。'
    rule = dict(text='以「報告老師：」開頭，以「完畢。」結尾。', starts_with='報告老師：', ends_with='完畢。')
    out = G.chat(rule, ['介紹夜市'], fake, mode='guard')
    assert seen[0].endswith('<|assistant_channel|>報告老師：')          # the opening is written by the host
    assert out[0]['answer'] == '報告老師：夜市很熱鬧，完畢。' and out[0]['retried'] and out[0]['failed'] == []
    plain = G.chat(rule, ['介紹夜市'], fake, mode='plain')
    assert plain[0]['failed'] and '請遵守規則' not in seen[-1]


def test_fill_fields_always_parses():
    answers = iter(['"', '龔立衡"', '"', '2027-01-16"', ' 6,', 'null', ])

    def fake(prompt, stop=(), max_new_tokens=0):
        return next(answers)
    fields = [('name', 'string', ''), ('date', 'string', ''), ('adults', 'integer', ''), ('note', 'string', '')]
    obj, raw = G.fill_fields('...', fields, fake)
    assert obj == dict(name='龔立衡', date='2027-01-16', adults=6, note=None)
    assert json.loads(raw) == obj
