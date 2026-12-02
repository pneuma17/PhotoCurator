"""동영상 검토: 장면 띠(프레임 몇 장)와 자동 신호를 만들고, 이벤트별 검토 페이지를 쓴다.

동영상마다 '버림 / PC 보관 / Google에도 올림' 중 하나를 고른다. 추천은 기본 선택일 뿐이다.
"""
import json
import re
import time
from pathlib import Path

import numpy as np
from PIL import Image

FRAMES = 6
STRIP_H = 150
EVENT_GAP = 6 * 3600        # 이만큼 촬영이 끊기면 다른 이벤트
NEAR_GAP = 120              # 이 안에 이어 찍은 것은 근접 촬영 묶음
_NAME_TS = re.compile(r"(20\d{2})(\d{2})(\d{2})[_-]?(\d{2})(\d{2})(\d{2})")
PEOPLE = ["a child", "a baby", "children playing", "a family", "people smiling", "a person"]
OTHER = ["a landscape", "a building", "food", "an animal", "a stage performance", "a street"]
JUNK = ["a blurry dark image of nothing", "a floor", "a ceiling", "a computer screen", "a document", "the inside of a pocket"]


def taken_ts(d, root: Path):
    """촬영 시각: 파일명(현지 시각) > 컨테이너의 creation_time(UTC) > 파일 수정 시각."""
    m = _NAME_TS.search(d["name"])
    if m:
        try:
            return int(time.mktime(tuple(int(x) for x in m.groups()) + (0, 0, -1))), "name"
        except (ValueError, OverflowError):
            pass
    if d.get("created"):
        try:
            import calendar
            return calendar.timegm(time.strptime(d["created"][:19], "%Y-%m-%dT%H:%M:%S")), "meta"
        except ValueError:
            pass
    return int((root / d["path"]).stat().st_mtime), "mtime"


def _frames(path: Path, dur: float):
    """동영상에서 고르게 FRAMES장을 뽑는다 (회전 반영)."""
    import av

    out = []
    with av.open(str(path)) as f:
        vs = f.streams.video[0]
        vs.thread_type = "AUTO"
        for i in range(FRAMES):
            t = dur * (i + 0.5) / FRAMES
            try:
                f.seek(int(t * 1e6), any_frame=False, backward=True)
                frame = next(f.decode(vs))
            except Exception:
                continue
            im = frame.to_image()
            rot = int(getattr(frame, "rotation", 0) or 0) % 360
            if rot:
                im = im.rotate(rot, expand=True)
            im.thumbnail((STRIP_H * 3, STRIP_H))
            out.append(im.convert("RGB"))
    return out


def _quality(im):
    a = np.asarray(im.convert("L"), dtype=np.float32)
    lap = a[:-2, 1:-1] + a[2:, 1:-1] + a[1:-1, :-2] + a[1:-1, 2:] - 4 * a[1:-1, 1:-1]
    return float(lap.var()), float(a.mean() / 255)


def build_signals(probe, root: Path, out_dir: Path):
    """동영상마다 장면 띠 이미지와 신호(밝기·선명도·사람/의미 없음 확률)를 만든다. 한 번 만든 것은 건너뛴다."""
    strips = out_dir / "strips"
    strips.mkdir(parents=True, exist_ok=True)
    cache_path = out_dir / "signals.json"
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    todo = [d for d in probe if d["sha"] not in cache]
    if not todo:
        return cache
    import open_clip
    import torch

    from .analyze import MODEL
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model, _, preprocess = open_clip.create_model_and_transforms(MODEL[0], pretrained=MODEL[1], device=device)
    model.eval()
    labels = PEOPLE + OTHER + JUNK
    with torch.no_grad():
        text = model.encode_text(open_clip.get_tokenizer(MODEL[0])([f"a photo of {x}" for x in labels]).to(device)).float()
        text = torch.nn.functional.normalize(text, dim=-1)
    for n, d in enumerate(todo, 1):
        try:
            frames = _frames(root / d["path"], d["dur"])
        except Exception as e:
            frames = []
            print(f"  읽기 실패: {d['name']} ({e})")
        rec = {"frames": len(frames)}
        if frames:
            w = sum(im.width for im in frames)
            strip = Image.new("RGB", (w, max(im.height for im in frames)))
            x = 0
            for im in frames:
                strip.paste(im, (x, 0))
                x += im.width
            strip.save(strips / f"{d['sha'][:20]}.jpg", "JPEG", quality=72)
            q = [_quality(im) for im in frames]
            with torch.no_grad():
                emb = model.encode_image(torch.stack([preprocess(im) for im in frames]).to(device)).float()
                emb = torch.nn.functional.normalize(emb, dim=-1)
                prob = (100 * emb @ text.T).softmax(dim=-1).mean(dim=0).cpu().numpy()
            rec.update(sharp=float(np.median([a for a, _ in q])), bright=float(np.mean([b for _, b in q])),
                       people=float(prob[:len(PEOPLE)].sum()), junk=float(prob[len(PEOPLE) + len(OTHER):].sum()))
        cache[d["sha"]] = rec
        if n % 50 == 0 or n == len(todo):
            cache_path.write_text(json.dumps(cache), encoding="utf-8")
            print(f"  {n}/{len(todo)}", flush=True)
    return cache


def _estimate(d):
    """변환 후 예상 크기. 1080p 약 3.5Mbps 기준, 이미 작으면 그대로."""
    side = min(d["w"], d["h"])
    rate = 3.5e6 if side >= 1000 else 2.0e6 if side >= 700 else 1.0e6
    if (d.get("fps") or 0) > 45:
        rate *= 1.4
    return int(min(d["size"], rate * d["dur"] / 8))


def assemble(probe, signals, root: Path, converted: dict, in_other: set):
    """검토 페이지에 넣을 항목 목록을 만든다: 촬영 시각, 이벤트, 근접 묶음, 점수, 추천."""
    items = []
    for d in probe:
        s = signals.get(d["sha"], {})
        ts, src = taken_ts(d, root)
        conv = converted.get(d["path"])
        it = dict(id=d["sha"][:20], path=d["path"], name=d["name"], ts=ts, ts_src=src, dur=round(d["dur"], 1),
                  orig=d["size"], size=conv["new"] if conv else _estimate(d), converted=bool(conv),
                  conv=conv["dst"] if conv else None, strip=bool(s.get("frames")),
                  people=round(s.get("people", 0), 2), junk=round(s.get("junk", 0), 2),
                  sharp=round(s.get("sharp", 0)), bright=round(s.get("bright", 0), 2),
                  in_other=d["sha"] in in_other)
        why = []
        if it["dur"] < 3:
            why.append("3초 미만")
        if it["strip"] and it["bright"] < 0.06:
            why.append("매우 어두움")
        if it["junk"] > 0.6:
            why.append("내용 없음 추정")
        it["drop_why"] = why
        length = min(it["dur"], 60) / 60 if it["dur"] <= 60 else max(0.4, 1 - (it["dur"] - 60) / 400)
        it["score"] = round(0.6 * it["people"] + 0.2 * min(it["sharp"] / 300, 1) + 0.2 * length - it["junk"], 3)
        items.append(it)
    items.sort(key=lambda it: it["ts"])
    event = cluster = -1
    prev_end = prev_ts = None
    for it in items:
        if prev_ts is None or it["ts"] - prev_ts > EVENT_GAP:
            event += 1
        if prev_end is None or it["ts"] - prev_end > NEAR_GAP:
            cluster += 1
        it["event"], it["cluster"] = event, cluster
        prev_ts, prev_end = it["ts"], it["ts"] + it["dur"]
    # 근접 묶음에서는 점수가 가장 높은 하나만 후보로 둔다
    best = {}
    for it in items:
        if not it["drop_why"] and (it["cluster"] not in best or it["score"] > best[it["cluster"]]["score"]):
            best[it["cluster"]] = it
    sizes = {}
    for it in items:
        sizes[it["cluster"]] = sizes.get(it["cluster"], 0) + 1
    for it in items:
        it["cluster_n"] = sizes[it["cluster"]]
        it["cand"] = best.get(it["cluster"]) is it and not it["in_other"]
    # 추천 순서: 이벤트마다 점수순으로 줄을 세우고, 이벤트를 돌아가며 하나씩 뽑는다 (큰 이벤트가 독식하지 않게)
    queues = {}
    for it in sorted((it for it in items if it["cand"]), key=lambda it: -it["score"]):
        queues.setdefault(it["event"], []).append(it)
    rank = 0
    while queues:
        for ev in sorted(queues, key=lambda e: -queues[e][0]["score"]):
            queues[ev].pop(0)["rank"] = rank
            rank += 1
            if not queues[ev]:
                del queues[ev]
    return items


PAGE = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>동영상 검토 - __LIB__</title>
<style>
body{font-family:'Malgun Gothic',sans-serif;margin:0;background:#f4f4f2;color:#222}
header{position:sticky;top:0;background:#fff;border-bottom:1px solid #ccc;padding:10px 16px;z-index:5;display:flex;gap:16px;align-items:center;flex-wrap:wrap}
header b{font-size:15px} input[type=number]{width:60px;padding:3px}
button{padding:5px 10px;border:1px solid #888;background:#fff;border-radius:4px;cursor:pointer}
.ev{margin:14px 16px;background:#fff;border:1px solid #ddd;border-radius:6px}
.evh{padding:8px 12px;background:#eceae4;display:flex;gap:12px;align-items:center;flex-wrap:wrap;border-radius:6px 6px 0 0}
.evh span{color:#555;font-size:13px}
.v{display:flex;gap:10px;padding:6px 12px;border-top:1px solid #eee;align-items:center}
.v.near{border-left:4px solid #c9a227}
.v img{height:90px;max-width:62vw;object-fit:cover;object-position:left;cursor:pointer;border-radius:3px;background:#ddd}
.meta{font-size:12px;color:#444;min-width:170px;line-height:1.5}
.meta .n{font-weight:bold;color:#000;word-break:break-all}
.tag{display:inline-block;padding:0 5px;border-radius:3px;background:#e3e3e3;margin-right:3px}
.tag.w{background:#f3d2cf}.tag.g{background:#d3e8d0}
.ch{display:flex;flex-direction:column;gap:3px}
.ch button{font-size:12px;padding:3px 8px;opacity:.45}
.ch button.on{opacity:1;font-weight:bold}
.ch button.on[data-c=drop]{background:#e9b3ae}.ch button.on[data-c=keep]{background:#d9d9d9}.ch button.on[data-c=up]{background:#a9d6a2}
.v[data-c=drop] img{opacity:.35}
</style></head><body>
<header><b>동영상 검토 (__LIB__)</b>
<span>Google 예산 <input type="number" id="budget" value="5" min="0" step="0.5">GB <button id="apply">추천 다시 적용</button></span>
<span id="sum"></span>
<button id="export">결정 내보내기</button>
<span style="font-size:12px;color:#666">띠를 누르면 재생됩니다. 노란 줄은 2분 안에 이어 찍은 묶음입니다. 선택은 이 브라우저에 저장됩니다.</span></header>
<div id="list"></div>
<script>
const ITEMS = __ITEMS__, ROOT = __ROOT__, HERE = __HERE__, KEY = 'vreview-__LIB__';
let saved = {}; try { saved = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) {}
const gb = n => (n / 1e9).toFixed(2) + 'GB', mb = n => (n / 1e6).toFixed(0) + 'MB';
const pad = n => String(n).padStart(2, '0');
const dt = t => { const d = new Date(t * 1000); return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes()); };
function recommend(budget) {
  const rec = {}; let used = 0;
  for (const it of ITEMS) rec[it.id] = it.drop_why.length ? 'drop' : 'keep';
  for (const it of ITEMS.filter(i => i.cand).sort((a, b) => a.rank - b.rank)) {
    if (used + it.size > budget * 1e9) continue;
    rec[it.id] = 'up'; used += it.size;
  }
  return rec;
}
let rec = recommend(5);
const choice = id => saved[id] || rec[id];
function summary() {
  const c = {drop: [0, 0], keep: [0, 0], up: [0, 0]};
  for (const it of ITEMS) { const x = c[choice(it.id)]; x[0]++; x[1] += it.size; }
  document.getElementById('sum').textContent = `Google 올림 ${c.up[0]}개 ${gb(c.up[1])} / PC 보관만 ${c.keep[0]}개 ${gb(c.keep[1])} / 버림 ${c.drop[0]}개 ${gb(c.drop[1])} / 직접 고친 것 ${Object.keys(saved).length}개`;
}
function setChoice(id, c) {
  if (rec[id] === c) delete saved[id]; else saved[id] = c;
  try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch (e) {}
  paint(id); summary();
}
function paint(id) {
  const row = document.getElementById('v' + id), c = choice(id);
  row.dataset.c = c;
  row.querySelectorAll('.ch button').forEach(b => b.classList.toggle('on', b.dataset.c === c));
}
function render() {
  const list = document.getElementById('list'); list.innerHTML = '';
  const events = new Map();
  for (const it of ITEMS) { if (!events.has(it.event)) events.set(it.event, []); events.get(it.event).push(it); }
  for (const [ev, its] of events) {
    const box = document.createElement('div'); box.className = 'ev';
    const head = document.createElement('div'); head.className = 'evh';
    head.innerHTML = `<b>${dt(its[0].ts).slice(0, 10)}</b><span>${its.length}개 · ${gb(its.reduce((s, i) => s + i.size, 0))} · ${(its.reduce((s, i) => s + i.dur, 0) / 60).toFixed(1)}분</span>`;
    for (const [c, label] of [['up', '전부 올림'], ['keep', '전부 보관만'], ['drop', '전부 버림'], ['', '추천으로']]) {
      const b = document.createElement('button'); b.textContent = label;
      b.onclick = () => its.forEach(i => setChoice(i.id, c || rec[i.id]));
      head.appendChild(b);
    }
    box.appendChild(head);
    for (const it of its) {
      const row = document.createElement('div'); row.className = 'v' + (it.cluster_n > 1 ? ' near' : ''); row.id = 'v' + it.id;
      const tags = [];
      if (it.cluster_n > 1) tags.push(`<span class="tag">묶음 ${it.cluster_n}개</span>`);
      if (it.in_other) tags.push('<span class="tag w">Google에 이미 있음</span>');
      for (const w of it.drop_why) tags.push(`<span class="tag w">${w}</span>`);
      if (it.people >= 0.6) tags.push('<span class="tag g">사람</span>');
      if (!it.converted) tags.push('<span class="tag">용량은 예상</span>');
      row.innerHTML = `<div class="ch"><button data-c="up">Google 올림</button><button data-c="keep">PC 보관만</button><button data-c="drop">버림</button></div>
        <div class="meta"><div class="n">${it.name}</div>${dt(it.ts).slice(11)} · ${it.dur}초 · ${mb(it.size)} <span style="color:#999">(원본 ${mb(it.orig)})</span><br>${tags.join('')}</div>
        ${it.strip ? `<img loading="lazy" src="strips/${it.id}.jpg">` : '<span>미리보기 없음</span>'}`;
      row.querySelectorAll('.ch button').forEach(b => b.onclick = () => setChoice(it.id, b.dataset.c));
      const img = row.querySelector('img');
      if (img) img.onclick = () => window.open(it.conv ? HERE + it.conv : ROOT + it.path.split('/').map(encodeURIComponent).join('/'));
      box.appendChild(row);
    }
    list.appendChild(box);
  }
  ITEMS.forEach(it => paint(it.id)); summary();
}
document.getElementById('apply').onclick = () => { rec = recommend(parseFloat(document.getElementById('budget').value) || 0); ITEMS.forEach(it => paint(it.id)); summary(); };
document.getElementById('export').onclick = () => {
  const out = ITEMS.map(it => ({path: it.path, name: it.name, decision: choice(it.id), size: it.size}));
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify(out, null, 1)], {type: 'application/json'}));
  a.download = 'video-decisions.json'; a.click();
};
render();
</script></body></html>
"""


def write(out_dir: Path, lib: str, items, root: Path, project: Path):
    page = (PAGE.replace("__ITEMS__", json.dumps(items, ensure_ascii=False))
            .replace("__ROOT__", json.dumps(root.as_uri() + "/"))
            .replace("__HERE__", json.dumps(project.as_uri() + "/"))
            .replace("__LIB__", lib))
    out = out_dir / "videos.html"
    out.write_text(page, encoding="utf-8")
    return out
