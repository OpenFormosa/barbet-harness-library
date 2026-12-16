"""Run the multi-document set with Barbet under four conditions and score it.

    python experiments/multidoc_v1/run.py --model /path/to/barbet-1b-sft-v6.7 --data DIR --out results.jsonl
conditions:
  single      the question's own document only, plain prompt             (what one document gives)
  concat      all four documents in one input (fixed order), plain prompt  (what the user saw)
  bounded     all four with titled boundaries, answer-from-one-document instruction, number check + one retry
  retrieve    best passages only (lexical retrieval), same instruction, number check + one retry
"""
import argparse
import json
import re
import sys
import time
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from barbet_inference import doc_qa as Q  # noqa: E402

ABSTAIN = re.compile(r'沒有提到|未提到|沒有寫|沒有記載|未記載|沒有相關|找不到|無法(從|在)?文件|文件(中|裡)?(並)?沒有|沒有說明|未說明|不清楚')


_CN = {'零': '0', '一': '1', '二': '2', '兩': '2', '三': '3', '四': '4', '五': '5', '六': '6', '七': '7', '八': '8', '九': '9'}


def norm(s):
    s = unicodedata.normalize('NFKC', s).replace(',', '').replace(' ', '')
    # a lone Chinese numeral for a small count (每兩年, 三個月) is read as the digit; longer numerals are left alone
    return re.sub(r'(?<![一二三四五六七八九十百千萬兩零])([一二兩三四五六七八九])(?=[年個天次張位人週月日點秒倍])',
                  lambda m: _CN[m.group(1)], s)


def score(q, answer, docs):
    a = norm(Q.strip_answer(answer))
    if q['kind'] == 'unanswerable':
        ok = bool(ABSTAIN.search(a))
    else:
        g = norm(q['gold'])
        ok = re.search(rf'(?<![\d.]){re.escape(g)}(?!\d|\.\d)', a) is not None if g[0].isdigit() else g in a
    borrowed = []
    if not ok:
        own = norm(next(d['text'] for d in docs if d['id'] == q['doc']))
        for n in Q.numbers(a):
            if n in Q.numbers(q['question']) or re.search(rf'(?<![\d.]){re.escape(n)}(?!\d|\.\d)', own):
                continue
            where = [d['id'] for d in docs if d['id'] != q['doc'] and
                     re.search(rf'(?<![\d.]){re.escape(n)}(?!\d|\.\d)', norm(d['text']))]
            if where:
                borrowed.append(dict(number=n, from_docs=where))
    return ok, borrowed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', required=True)
    ap.add_argument('--data', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--conditions', default='single,concat,bounded,retrieve')
    ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args()
    docs = [json.loads(l) for l in open(Path(a.data) / 'docs.jsonl', encoding='utf-8')]
    qs = [json.loads(l) for l in open(Path(a.data) / 'questions.jsonl', encoding='utf-8')]
    if a.limit:
        qs = qs[:a.limit]
    gen = Q.barbet_generate(a.model)
    done = set()
    out = Path(a.out)
    if out.exists():
        done = {(r['id'], r['condition']) for r in map(json.loads, open(out, encoding='utf-8'))}
    with open(out, 'a', encoding='utf-8') as f:
        for cond in a.conditions.split(','):
            for q in qs:
                if (q['id'], cond) in done:
                    continue
                t = time.time()
                if cond == 'single':
                    own = [d for d in docs if d['id'] == q['doc']]
                    r = Q.answer_question(q['question'], own, gen, mode='full_plain')
                elif cond == 'concat':
                    r = Q.answer_question(q['question'], docs, gen, mode='full_plain')
                elif cond == 'bounded':
                    r = Q.answer_question(q['question'], docs, gen, mode='full')
                else:
                    r = Q.answer_question(q['question'], docs, gen, mode='retrieve')
                ok, borrowed = score(q, r['answer'], docs)
                row = dict(id=q['id'], condition=cond, kind=q['kind'], question=q['question'], gold=q['gold'],
                           answer=r['answer'], correct=ok, borrowed=borrowed, check=r['check'],
                           calls=len(r['calls']), seconds=round(time.time() - t, 2))
                f.write(json.dumps(row, ensure_ascii=False) + '\n'); f.flush()
                print(cond, q['id'], ok, Q.strip_answer(r['answer'])[:60].replace('\n', ' '), flush=True)
    summarize(out)


def summarize(path):
    rows = [json.loads(l) for l in open(path, encoding='utf-8')]
    table = {}
    for r in rows:
        t = table.setdefault(r['condition'], dict(ans=[0, 0], none=[0, 0], borrowed=0, calls=0, n=0))
        k = 'ans' if r['kind'] == 'answerable' else 'none'
        t[k][0] += r['correct']; t[k][1] += 1
        t['borrowed'] += bool(r['borrowed']); t['calls'] += r['calls']; t['n'] += 1
    print('condition  answerable  not-in-doc  borrowed-number  calls/question')
    for c, t in table.items():
        print(f"{c:9s}  {t['ans'][0]:2d}/{t['ans'][1]:2d}       {t['none'][0]:2d}/{t['none'][1]:2d}       "
              f"{t['borrowed']:2d}               {t['calls'] / max(1, t['n']):.2f}")


if __name__ == '__main__':
    if sys.argv[1:2] == ['--summary']:
        summarize(sys.argv[2])
    else:
        main()
