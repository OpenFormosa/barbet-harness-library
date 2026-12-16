"""Multi-document QA host logic, without a model."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from barbet_inference import doc_qa as Q  # noqa: E402

sys.path.insert(0, str(ROOT / 'experiments' / 'multidoc_v1'))
import make_set  # noqa: E402

DOCS, QS = make_set.build()


def test_set_shape():
    assert [d['id'] for d in DOCS] == ['handbook', 'town', 'washer', 'minutes']
    assert 33000 <= sum(len(d['text']) for d in DOCS) <= 37000
    assert len(QS) == 48 and sum(q['kind'] == 'unanswerable' for q in QS) == 12
    town = next(d for d in DOCS if d['id'] == 'town')['text']
    assert '溫泉' not in town and '7.8' in town


def test_retrieval_finds_the_right_document():
    hits = 0
    for q in QS:
        if q['kind'] != 'answerable':
            continue
        chosen = Q.select_passages(q['question'], DOCS, budget_chars=3000)
        fact = next(f for f in make_set.DOCS[q['doc']]['facts'] if f[1] == q['question'])[0].rstrip('。')
        hits += any(fact in p.text for p in chosen)
    assert hits >= 34, hits                      # the planted sentence is in the 3,000 characters given to the model


def test_number_check_catches_a_borrowed_number():
    q = '松柏社區的電動車充電樁每度收費多少元？'
    bad = Q.check_answer('每度 2,450 元。\n出處：《松柏社區管理委員會第 12 次會議紀錄》', DOCS, q)
    assert not bad['ok'] and bad['problems'][0]['kind'] == 'cross_document' and bad['problems'][0]['found_in'] == ['handbook']
    good = Q.check_answer('每度 7.8 元。\n出處：《青溪鎮誌》', DOCS, '青溪鎮公共充電樁每度收費多少元？')
    assert good['ok'] and good['cited'] == 'town'
    assert Q.check_answer(f'{Q.NOT_FOUND}。', DOCS, q)['ok']
    made_up = Q.check_answer('大約 41 度。\n出處：《青溪鎮誌》', DOCS, '青溪鎮溫泉的泉水溫度大約幾度？')
    assert not made_up['ok'] and made_up['problems'][0]['kind'] == 'unsupported'


def test_retry_with_one_document():
    calls = []

    def fake(prompt):
        calls.append(prompt)
        return '每度 2,450 元。\n出處：《松柏社區管理委員會第 12 次會議紀錄》' if len(calls) == 1 else f'{Q.NOT_FOUND}。'
    r = Q.answer_question('松柏社區的電動車充電樁每度收費多少元？', DOCS, fake, mode='retrieve')
    assert len(calls) == 2 and Q.NOT_FOUND in r['answer'] and r['check']['retried']
    assert '《禾光科技員工手冊》' not in calls[1]          # the second try sees one document only
    assert calls[0].startswith('<s><|system|>') and calls[0].endswith('<|assistant_channel|>')


def test_runner_scoring():
    sys.path.insert(0, str(ROOT / 'experiments' / 'multidoc_v1'))
    import run
    q = next(q for q in QS if q['id'] == 'minutes-none1')
    ok, borrowed = run.score(q, '每度 2,450 元', DOCS)
    assert not ok and borrowed == [dict(number='2450', from_docs=['handbook'])]
    assert run.score(q, '文件中沒有提到。', DOCS)[0]
    q = next(q for q in QS if q['id'] == 'minutes-4')
    assert run.score(q, '改在 3 月 14 日。', DOCS)[0] and not run.score(q, '3 月 9 日', DOCS)[0]
