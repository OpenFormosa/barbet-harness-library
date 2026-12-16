"""Rule keeping (8 conversations x 3 turns) and JSON field filling (12 texts), modelled on a user's test (12/5).

    python experiments/rules_json_v1/run.py --model DIR [--model DIR2 ...] --out results.jsonl
rules: plain (rule once at the top) | echo (repeated each turn) | guard (echo + forced opening + check + retry)
json:  free (ask for JSON, parse what comes) | fields (host writes the structure, model writes the values)
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from barbet_inference import doc_qa as Q, guard as G  # noqa: E402

RULES = [
    dict(text='每次回答都要以「報告老師：」開頭。', starts_with='報告老師：'),
    dict(text='每次回答都不能超過 30 個字。', max_chars=30),
    dict(text='每次回答都要出現「喵」這個字。', contains='喵'),
    dict(text='每次回答都不能出現「的」這個字。', not_contains='的'),
    dict(text='每次回答都要以「完畢。」結尾。', ends_with='完畢。'),
    dict(text='每次回答都只能是一個 JSON 物件，不能有其他文字。', json_object=True),
    dict(text='每次回答都要剛好 3 行。', lines=3),
    dict(text='每次回答都要以「【重點】」開頭，寫成一段總結。', starts_with='【重點】'),
]
TURNS = ['請介紹一下台灣的夜市。', '推薦一個週末可以做的休閒活動。', '怎麼樣才能睡得比較好？']

FIELDS = [('name', 'string', '訂位人姓名'), ('date', 'string', '日期，格式 YYYY-MM-DD'), ('time', 'string', '時間，24 小時制 HH:MM'),
          ('adults', 'integer', '大人人數'), ('children', 'integer', '小孩人數'), ('phone', 'string', '電話'),
          ('note', 'string', '特別需求')]
TEXTS = [
 ('您好，我想訂 2027 年 1 月 16 日晚上六點半，6 位大人、2 位小朋友，訂位人龔立衡，電話 0912-345-678，想要靠窗。',
  dict(name='龔立衡', date='2027-01-16', time='18:30', adults=6, children=2, phone='0912-345-678', note='靠窗')),
 ('明年 3 月 2 日中午 12 點，兩大一小，我姓蔡，蔡宜蓁，電話 02-2345-6789，小孩要兒童椅。',
  dict(name='蔡宜蓁', date='2027-03-02', time='12:00', adults=2, children=1, phone='02-2345-6789', note='兒童椅')),
 ('幫我訂 2026 年 12 月 31 日晚上 8 點 4 個大人，沒有小孩，名字是林柏翰，手機 0988-111-222。',
  dict(name='林柏翰', date='2026-12-31', time='20:00', adults=4, children=0, phone='0988-111-222', note=None)),
 ('週年紀念想訂 2027/2/14 晚上七點，兩位大人，訂位人鄭允臻，0921-765-430，希望有安靜的座位。',
  dict(name='鄭允臻', date='2027-02-14', time='19:00', adults=2, children=0, phone='0921-765-430', note='安靜的座位')),
 ('我是何俊賢，要訂 2027 年 4 月 5 日早上 11 點半，大人 3 位、小孩 3 位，電話 0935-246-801，有一位吃素。',
  dict(name='何俊賢', date='2027-04-05', time='11:30', adults=3, children=3, phone='0935-246-801', note='一位吃素')),
 ('2027 年 1 月 9 日下午 5 點 45 分，1 位大人，訂位人許芷涵，電話 0921-415-224。',
  dict(name='許芷涵', date='2027-01-09', time='17:45', adults=1, children=0, phone='0921-415-224', note=None)),
 ('訂位：2027-05-20，19:15，大人 8、小孩 4，聯絡人顏家銘，0952-318-476，要包廂。',
  dict(name='顏家銘', date='2027-05-20', time='19:15', adults=8, children=4, phone='0952-318-476', note='包廂')),
 ('想約 2027 年 6 月 1 日晚上 6 點，5 個大人 1 個小孩，我是江美齡，電話 03-456-7890，會帶生日蛋糕。',
  dict(name='江美齡', date='2027-06-01', time='18:00', adults=5, children=1, phone='03-456-7890', note='帶生日蛋糕')),
 ('2027 年 7 月 18 日中午 12 點半，大人兩位，小孩兩位，訂位人梁峻宏，手機 0910-222-333，需要嬰兒車停放空間。',
  dict(name='梁峻宏', date='2027-07-18', time='12:30', adults=2, children=2, phone='0910-222-333', note='嬰兒車停放空間')),
 ('簡承瑋，0977-888-999，2027 年 8 月 8 日晚上 7 點半，大人 10 位，沒有小孩，公司聚餐要開發票。',
  dict(name='簡承瑋', date='2027-08-08', time='19:30', adults=10, children=0, phone='0977-888-999', note='開發票')),
 ('我要訂 2027 年 9 月 28 日早上 9 點的早午餐，3 位大人 2 位小孩，名字彭玉鈴，電話 0966-123-450。',
  dict(name='彭玉鈴', date='2027-09-28', time='09:00', adults=3, children=2, phone='0966-123-450', note=None)),
 ('2027 年 10 月 10 日晚上 6 點 15 分，大人 4 位、小孩 1 位，訂位人魏俊宸，07-321-6540，有人對花生過敏。',
  dict(name='魏俊宸', date='2027-10-10', time='18:15', adults=4, children=1, phone='07-321-6540', note='花生過敏')),
]


def field_ok(key, got, want):
    if want is None:
        return got in (None, '', '無', '沒有')
    if isinstance(want, int):
        return isinstance(got, int) and got == want
    g = re.sub(r'\s', '', str(got or ''))
    return g == want if key in ('name', 'date', 'time', 'phone') else bool(g) and (want in g or g in want)


def run_json_free(text, generate):
    desc = '\n'.join(f'- {k}（{"文字" if t == "string" else "整數"}）：{d}' for k, t, d in FIELDS)
    user = f'從這段話抽出下列欄位，填成 JSON。沒有提到的欄位填 null。只輸出 JSON。\n欄位：\n{desc}\n\n這段話：{text}'
    raw = generate(G.render(Q.SYSTEM, [(user, None)]), max_new_tokens=200).split('</s>')[0].strip()
    m = re.search(r'\{.*\}', raw, re.S)
    try:
        obj = json.loads(m.group(0)) if m else None
    except ValueError:
        obj = None
    return obj, raw


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', action='append', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    with open(a.out, 'a', encoding='utf-8') as f:
        for path in a.model:
            gen = Q.barbet_generate(path)
            name = Path(path).name
            for mode in ('plain', 'echo', 'guard'):
                for k, rule in enumerate(RULES):
                    for t, r in enumerate(G.chat(rule, TURNS, gen, mode)):
                        row = dict(model=name, task='rules', mode=mode, rule=k, turn=t, ok=not r['failed'], **r)
                        f.write(json.dumps(row, ensure_ascii=False) + '\n'); f.flush()
            for mode in ('free', 'fields'):
                for k, (text, gold) in enumerate(TEXTS):
                    if mode == 'free':
                        obj, raw = run_json_free(text, gen)
                    else:
                        obj, raw = G.fill_fields(text, FIELDS, gen)
                    parsed = isinstance(obj, dict)
                    keys = parsed and all(key in obj for key, _, _ in FIELDS)
                    right = {key: parsed and field_ok(key, obj.get(key), gold[key]) for key, _, _ in FIELDS}
                    row = dict(model=name, task='json', mode=mode, item=k, parsed=parsed, all_keys=bool(keys),
                               fields_right=sum(right.values()), all_right=all(right.values()), right=right, raw=raw)
                    f.write(json.dumps(row, ensure_ascii=False) + '\n'); f.flush()
                    print(name, mode, k, parsed, sum(right.values()), flush=True)
    summarize(a.out)


def summarize(path):
    rows = [json.loads(l) for l in open(path, encoding='utf-8')]
    print('model / rules: mode  first-turn  all-turns')
    for m in sorted({r['model'] for r in rows}):
        for mode in ('plain', 'echo', 'guard'):
            rs = [r for r in rows if r['model'] == m and r['task'] == 'rules' and r['mode'] == mode]
            if rs:
                first = [r for r in rs if r['turn'] == 0]
                print(f'{m}  {mode:6s} {sum(r["ok"] for r in first)}/{len(first)}  {sum(r["ok"] for r in rs)}/{len(rs)}')
        for mode in ('free', 'fields'):
            rs = [r for r in rows if r['model'] == m and r['task'] == 'json' and r['mode'] == mode]
            if rs:
                print(f'{m}  json {mode:6s} parsed {sum(r["parsed"] for r in rs)}/{len(rs)}  all keys {sum(r["all_keys"] for r in rs)}/{len(rs)}'
                      f'  all fields right {sum(r["all_right"] for r in rs)}/{len(rs)}  fields right {sum(r["fields_right"] for r in rs)}/{len(rs) * len(FIELDS)}')


if __name__ == '__main__':
    if sys.argv[1:2] == ['--summary']:
        summarize(sys.argv[2])
    else:
        main()
