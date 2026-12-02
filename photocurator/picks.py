"""사진 추천: Google에 올릴 사진을 예산에 맞춰 고르고, 이벤트 단위로 확인하는 페이지를 쓴다.

사진마다 '버림 / PC 보관 / Google에도 올림' 중 하나가 된다.
  - 분석하지 못한 사진, 의미 없는 사진, 다른 라이브러리에 이미 있는 사진: 버림 (화면에 나오지 않는다)
  - 유사 묶음에서 best가 아닌 사진: 버림을 기본값으로 하되 화면에서 되돌릴 수 있다
  - 나머지: 이벤트 안에서 화질이 좋고 서로 다른 장면부터 순서를 매기고, 예산이 차는 데까지 올림
"""
import json
import time
from pathlib import Path

import numpy as np

from . import grouping, junk

EVENT_GAP = 6 * 3600
DIVERSITY = 0.6             # 이미 고른 사진과 다를수록 주는 가산점의 크기
UPLOAD_AVG = 0.74e6         # 긴 변 2560px, 품질 85로 줄였을 때 평균 크기 (표본 150장)
ORIG_AVG = 3.06e6


WITH_PEOPLE = ["a photo of a person", "a photo of a child's face", "a photo of people eating at a table", "a photo of a girl",
               "a photo of a person seen from far away", "a selfie", "a group photo of people", "a photo of a person doing something"]
NO_PEOPLE = ["a photo with no people in it", "a photo of food with no people", "a landscape photo with no people", "a photo of an empty room",
             "a photo of an object", "a photo of a building", "a photo of an animal", "a photo of a drawing or a document"]


def _people_prob(emb):
    """사람이 나온 사진일 확률. 음식·풍경 같은 주제와 겨루지 않게 '사람 있음/없음' 두 쪽으로만 나눠 본다."""
    import open_clip
    import torch

    model, _, _ = open_clip.create_model_and_transforms(junk.MODEL[0], pretrained=junk.MODEL[1])
    tokens = open_clip.get_tokenizer(junk.MODEL[0])(WITH_PEOPLE + NO_PEOPLE)
    with torch.no_grad():
        text = torch.nn.functional.normalize(model.encode_text(tokens).float(), dim=-1).numpy()
    logits = 100.0 * emb @ text.T
    prob = np.exp(logits - logits.max(axis=1, keepdims=True))
    return prob[:, :len(WITH_PEOPLE)].sum(axis=1) / prob.sum(axis=1)


def _quality(items):
    """사진의 절대 점수 (0~1 근처): 사람이 나왔는지, 선명도, 노출."""
    people = _people_prob(np.stack([it["emb"] for it in items]))
    for it, p in zip(items, people):
        exposure = 1.0 - min(1.0, abs(it["brightness"] - 0.45) * 1.5 + it["clip_lo"] + it["clip_hi"])
        it["q"] = 0.5 * float(p) + 0.3 * min(it["sharpness"] / 300, 1.0) + 0.2 * exposure
        it["people"] = float(p)


def _order_event(cands):
    """이벤트 안의 순서: 점수가 높고, 이미 고른 사진들과 장면이 다른 것부터."""
    emb = np.stack([it["emb"] for it in cands])
    q = np.array([it["q"] for it in cands])
    near = np.zeros(len(cands))            # 이미 고른 사진과의 최대 유사도
    left = np.ones(len(cands), dtype=bool)
    order = []
    for _ in range(len(cands)):
        gain = np.where(left, q + DIVERSITY * (1.0 - near), -np.inf)
        i = int(gain.argmax())
        order.append(cands[i])
        left[i] = False
        near = np.maximum(near, emb @ emb[i])
    return order


def build(conn):
    items = grouping.load_items(conn)
    junk_sha = {r[0] for r in conn.execute("SELECT sha256 FROM junk")}
    overlap = {r[0] for r in conn.execute("SELECT item_key FROM overlap")}
    similar = {r["item_key"]: (r["group_id"], r["score"]) for r in conn.execute("SELECT * FROM similar")}
    auto_drop = []
    seen = {it["item_key"] for it in items}
    for r in conn.execute("SELECT item_key, MIN(path) path, size FROM files WHERE kind = 'photo' GROUP BY item_key"):
        if r["item_key"] not in seen:
            auto_drop.append(dict(path=r["path"], decision="drop", why="분석하지 못함"))
    pool = []
    for it in items:
        if it["sha256"] in junk_sha:
            auto_drop.append(dict(path=it["path"], decision="drop", why="의미 없는 사진"))
        elif it["item_key"] in overlap:
            auto_drop.append(dict(path=it["path"], decision="drop", why="Google에 이미 있음"))
        else:
            pool.append(it)
    _quality(pool)
    # 유사 묶음: 남은 사진 중 묶음 점수가 가장 높은 것이 대표다 (원래 best가 위에서 빠졌을 수 있다)
    best = {}
    for it in pool:
        g = similar.get(it["item_key"])
        it["group"] = g[0] if g else 0
        if g and (g[0] not in best or g[1] > similar[best[g[0]]["item_key"]][1]):
            best[g[0]] = it
    for it in pool:
        it["cand"] = not it["group"] or best[it["group"]] is it
    event, prev = -1, None
    events = {}
    for it in pool:                        # load_items가 촬영 시각 순으로 준다
        if prev is None or it["taken_ts"] - prev > EVENT_GAP:
            event += 1
        prev = it["taken_ts"]
        it["event"] = event
        events.setdefault(event, []).append(it)
    for members in events.values():
        cands = [it for it in members if it["cand"]]
        for k, it in enumerate(_order_event(cands) if cands else []):
            it["order"] = k
            it["prio"] = (k + 1) / len(cands) ** 0.5     # 큰 이벤트일수록 많이, 그러나 제곱근만큼만
    for rank, it in enumerate(sorted((it for it in pool if it["cand"]), key=lambda it: it["prio"])):
        it["rank"] = rank
    out = [dict(s=it["sha256"], p=it["path"], t=it["taken_ts"], e=it["event"], g=it["group"],
                z=int(min(it["size"], UPLOAD_AVG * (it["size"] / ORIG_AVG) ** 0.5)), o=it["size"],
                r=it.get("rank", -1), k=it.get("order", -1), h=int(it["people"] > 0.5)) for it in pool]
    return out, auto_drop


PAGE = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>사진 추천 - __LIB__</title>
<style>
body{font-family:'Malgun Gothic',sans-serif;margin:0;background:#f4f4f2;color:#222}
header{position:sticky;top:0;background:#fff;border-bottom:1px solid #ccc;padding:8px 16px;z-index:5;display:flex;gap:14px;align-items:center;flex-wrap:wrap}
header b{font-size:15px} input[type=number]{width:60px;padding:3px} select{padding:3px}
button{padding:4px 9px;border:1px solid #888;background:#fff;border-radius:4px;cursor:pointer}
.help{font-size:12px;color:#666;flex-basis:100%}
.ev{margin:12px 16px;background:#fff;border:1px solid #ddd;border-radius:6px}
.evh{padding:7px 12px;background:#eceae4;display:flex;gap:10px;align-items:center;flex-wrap:wrap;border-radius:6px 6px 0 0}
.evh span{color:#555;font-size:13px}
.g{display:flex;flex-wrap:wrap;gap:4px;padding:8px 12px}
.g div{position:relative;height:120px}
.g img{height:120px;display:block;border-radius:3px;cursor:pointer;background:#ddd;box-sizing:border-box}
.g div[data-c=up] img{border:4px solid #3f9a3a}
.g div[data-c=keep] img{border:4px solid #bbb;opacity:.75}
.g div[data-c=drop] img{border:4px solid #c9443c;opacity:.35}
.g div i{position:absolute;left:6px;top:6px;font-style:normal;font-size:11px;background:#000a;color:#fff;padding:0 4px;border-radius:3px}
#pager button.on{background:#333;color:#fff}
</style></head><body>
<header><b>사진 추천 (__LIB__)</b>
<span>Google 예산 <input type="number" id="budget" value="__BUDGET__" min="0" step="0.1">GB <label><input type="checkbox" id="ponly" checked>사람이 나온 사진만</label> <button id="apply">추천 다시 적용</button></span>
<span id="sum"></span><button id="export">결정 내보내기</button>
<span id="pager"></span>
<span class="help">초록 = Google에 올림, 회색 = PC 보관만, 빨강 = 버림. 사진을 누르면 올림 → 보관만 → 버림 순으로 바뀝니다. Alt+클릭은 원본 열기.
"사람이 나온 사진만"을 켜 두면 사람이 없다고 판단한 사진은 추천과 "더 많이 +", "전부 올림"에서 빠집니다(직접 눌러 올림으로 바꿀 수는 있습니다).
이벤트마다 처음에는 올릴 사진만 보입니다. "전체 보기"로 나머지를 펼칩니다. 묶음 표시는 비슷한 사진 묶음이며 대표 1장 외에는 버림이 기본입니다.
분석하지 못한 사진·의미 없는 사진·Google에 이미 있는 사진 __AUTO__장은 버림으로 정해져 화면에 나오지 않습니다.</span></header>
<div id="list"></div>
<script>
const ITEMS = __ITEMS__, AUTO = __AUTODROP__, ROOT = __ROOT__, KEY = 'picks-__LIB__';
let saved = {}; try { saved = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) {}
const gb = n => (n / 1e9).toFixed(2) + 'GB', pad = n => String(n).padStart(2, '0');
const day = t => { const d = new Date(t * 1000); return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()); };
const NEXT = {up: 'keep', keep: 'drop', drop: 'up'};
let rec = {};
let ponly = true;
const can = i => i.k >= 0 && (!ponly || i.h);       // 올림 후보인가
function recommend(budget) {
  rec = {}; let used = 0;
  for (const it of ITEMS) rec[it.s] = it.r < 0 ? 'drop' : 'keep';
  for (const it of ITEMS.filter(can).sort((a, b) => a.r - b.r)) {
    if (used + it.z > budget * 1e9) break;
    rec[it.s] = 'up'; used += it.z;
  }
}
recommend(__BUDGET__);
const choice = s => saved[s] || rec[s];
const events = new Map();
for (const it of ITEMS) { if (!events.has(it.e)) events.set(it.e, []); events.get(it.e).push(it); }
const years = [...new Set(ITEMS.map(it => day(it.t).slice(0, 4)))];
let year = years[0]; const open = new Set();
function summary() {
  const c = {drop: [0, 0, 0], keep: [0, 0, 0], up: [0, 0, 0]};
  for (const it of ITEMS) { const x = c[choice(it.s)]; x[0]++; x[1] += it.z; x[2] += it.o; }
  document.getElementById('sum').textContent = `Google 올림 ${c.up[0]}장 ${gb(c.up[1])}(줄인 크기) / PC 보관 ${c.up[0] + c.keep[0]}장 ${gb(c.up[2] + c.keep[2])} / 버림 ${c.drop[0] + AUTO.length}장 / 직접 고친 것 ${Object.keys(saved).length}장`;
}
function setChoice(s, c) {
  if (rec[s] === c) delete saved[s]; else saved[s] = c;
  try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch (e) {}
}
function head(ev, its) {
  const n = {up: 0, keep: 0, drop: 0}; its.forEach(i => n[choice(i.s)]++);
  return `<b>${day(its[0].t)}</b><span>올림 ${n.up} / 보관만 ${n.keep} / 버림 ${n.drop}</span>`;
}
function drawEvent(ev) {
  const its = events.get(ev), box = document.getElementById('e' + ev);
  box.querySelector('.evh .t').innerHTML = head(ev, its);
  const g = box.querySelector('.g'); g.innerHTML = '';
  const show = open.has(ev) ? its : its.filter(i => choice(i.s) === 'up');
  for (const it of show) {
    const d = document.createElement('div'); d.dataset.c = choice(it.s);
    d.innerHTML = `<img loading="lazy" src="../thumbs/${it.s}.jpg">` + (it.g ? '<i>묶음</i>' : '');
    d.firstChild.onclick = e => {
      if (e.altKey) { window.open(ROOT + it.p.split('/').map(encodeURIComponent).join('/')); return; }
      setChoice(it.s, NEXT[choice(it.s)]); d.dataset.c = choice(it.s);
      box.querySelector('.evh .t').innerHTML = head(ev, its); summary();
    };
    g.appendChild(d);
  }
}
function render() {
  const list = document.getElementById('list'); list.innerHTML = '';
  for (const [ev, its] of events) {
    if (day(its[0].t).slice(0, 4) !== year) continue;
    const box = document.createElement('div'); box.className = 'ev'; box.id = 'e' + ev;
    box.innerHTML = '<div class="evh"><span class="t" style="display:contents"></span></div><div class="g"></div>';
    const h = box.querySelector('.evh');
    const ordered = its.filter(can).sort((a, b) => a.k - b.k);
    const btn = (label, fn) => { const b = document.createElement('button'); b.textContent = label; b.onclick = () => { fn(); drawEvent(ev); summary(); }; h.appendChild(b); };
    btn('더 많이 +', () => { const it = ordered.find(i => choice(i.s) === 'keep'); if (it) setChoice(it.s, 'up'); });
    btn('더 적게 −', () => { const it = [...ordered].reverse().find(i => choice(i.s) === 'up'); if (it) setChoice(it.s, 'keep'); });
    btn('전부 올림', () => ordered.forEach(i => setChoice(i.s, 'up')));
    btn('올리지 않음', () => ordered.forEach(i => { if (choice(i.s) === 'up') setChoice(i.s, 'keep'); }));
    btn('추천으로', () => its.forEach(i => setChoice(i.s, rec[i.s])));
    btn('전체 보기/접기', () => { open.has(ev) ? open.delete(ev) : open.add(ev); });
    list.appendChild(box); drawEvent(ev);
  }
  document.getElementById('pager').innerHTML = '';
  for (const y of years) {
    const b = document.createElement('button'); b.textContent = y; b.className = y === year ? 'on' : '';
    b.onclick = () => { year = y; render(); window.scrollTo(0, 0); };
    document.getElementById('pager').appendChild(b);
  }
  summary();
}
document.getElementById('apply').onclick = () => { ponly = document.getElementById('ponly').checked; recommend(parseFloat(document.getElementById('budget').value) || 0); render(); };
document.getElementById('export').onclick = () => {
  const out = ITEMS.map(it => ({path: it.p, decision: choice(it.s)})).concat(AUTO);
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify(out, null, 1)], {type: 'application/json'}));
  a.download = 'photo-decisions.json'; a.click();
};
render();
</script></body></html>
"""


def write(out: Path, lib: str, items, auto_drop, root: Path, budget: float = 1.0):
    page = (PAGE.replace("__ITEMS__", json.dumps(items, ensure_ascii=False, separators=(",", ":")))
            .replace("__AUTODROP__", json.dumps(auto_drop, ensure_ascii=False, separators=(",", ":")))
            .replace("__AUTO__", str(len(auto_drop)))
            .replace("__ROOT__", json.dumps(root.as_uri() + "/"))
            .replace("__BUDGET__", str(budget))
            .replace("__LIB__", lib))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    return out
