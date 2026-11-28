"""삭제 후보를 눈으로 확인하고 결정하는 로컬 HTML 페이지 생성."""
import json
import time
from pathlib import Path

from .junk import KOREAN

GROUP_SQL = """
SELECT s.group_id, s.score, s.is_best, f.item_key, f.sha256, f.name, f.url, f.taken_ts, f.width, f.height,
       a.sharpness
FROM similar s JOIN files f USING (item_key) JOIN analysis a USING (sha256)
GROUP BY s.item_key ORDER BY s.group_id, f.taken_ts, f.name
"""
JUNK_SQL = """
SELECT j.reason, j.value, f.item_key, f.sha256, f.name, f.url, f.taken_ts, f.width, f.height
FROM junk j JOIN files f USING (sha256)
GROUP BY f.item_key ORDER BY j.reason, f.taken_ts, f.name
"""

PAGE = """<!doctype html><meta charset="utf-8"><title>사진 정리 검토</title>
<style>
body{font-family:system-ui,'Malgun Gothic',sans-serif;margin:0;background:#f4f4f2;color:#222}
header{position:sticky;top:0;background:#fff;border-bottom:1px solid #ddd;padding:10px 24px;display:flex;gap:16px;align-items:center;z-index:1}
header b{font-size:15px}#count{flex:1;color:#555;font-size:13px}
button{font:inherit;font-size:13px;padding:6px 12px;border:1px solid #bbb;border-radius:6px;background:#fff;cursor:pointer}
button.main{background:#222;color:#fff;border-color:#222}
main{padding:16px 24px}
h1{font-size:16px;margin:24px 0 4px}.note{color:#666;font-size:13px;margin:0 0 12px}
.g{background:#fff;border-radius:8px;padding:12px 16px;margin-bottom:14px}
.g h2{font-size:13px;margin:0 0 10px;color:#555;font-weight:600;display:flex;gap:12px;align-items:center}
.row{display:flex;flex-wrap:wrap;gap:12px}
.p{width:240px;font-size:12px;color:#555}
.p img{width:240px;height:180px;object-fit:contain;background:#eee;border:4px solid #2e9d57;border-radius:6px;display:block;cursor:pointer;box-sizing:border-box}
.p.del img{border-color:#d9534f;opacity:.55}
.tag{font-weight:700;color:#2e9d57}.p.del .tag{color:#d9534f}
.rec{color:#999}a{color:#36c}
</style>
<header><b>사진 정리 검토</b><span id="count"></span>
<button id="reset">추천값으로 되돌리기</button><button id="export" class="main">삭제 목록 내보내기</button></header>
<main>
<p class="note">사진을 누르면 유지(초록)와 삭제(빨강)가 바뀝니다. 선택은 이 브라우저에 저장됩니다.
이 페이지는 아무것도 삭제하지 않으며, "삭제 목록 내보내기"는 목록 파일(decisions.json)만 만듭니다.</p>
<div id="root"></div></main>
<script>
const DATA = __DATA__;
const KEY = 'photocurator-decisions';
let saved = {};
try { saved = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) {}
const items = new Map();
const isDel = k => (k in saved ? saved[k] : items.get(k).rec) === 'delete';
function card(it) {
  if (!items.has(it.k) || it.rec === 'delete') items.set(it.k, Object.assign({}, items.get(it.k), it));
  const d = document.createElement('div'); d.className = 'p'; d.dataset.k = it.k;
  const img = document.createElement('img'); img.loading = 'lazy'; img.src = 'thumbs/' + it.s + '.jpg';
  img.onclick = () => set(it.k, isDel(it.k) ? 'keep' : 'delete');
  const tag = document.createElement('span'); tag.className = 'tag';
  const info = document.createElement('div');
  info.innerHTML = ' <span class="rec"></span><br>';
  info.querySelector('.rec').textContent = it.info;
  info.prepend(tag);
  info.append(it.n + ' · ');
  if (it.u) { const a = document.createElement('a'); a.href = it.u; a.target = '_blank'; a.textContent = 'Google Photos에서 보기'; info.append(a); }
  d.append(img, info); return d;
}
function paint() {
  document.querySelectorAll('.p').forEach(d => {
    const del = isDel(d.dataset.k); d.classList.toggle('del', del);
    d.querySelector('.tag').textContent = del ? '삭제' : '유지';
  });
  const n = [...items.keys()].filter(isDel).length;
  document.getElementById('count').textContent = `검토 대상 ${items.size}장 중 삭제 ${n}장 · 유지 ${items.size - n}장`;
}
function set(k, v) { saved[k] = v; try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch (e) {} paint(); }
function section(title, note, groups) {
  const root = document.getElementById('root');
  const h = document.createElement('h1'); h.textContent = title; root.append(h);
  const p = document.createElement('p'); p.className = 'note'; p.textContent = note; root.append(p);
  for (const g of groups) {
    const box = document.createElement('div'); box.className = 'g';
    const h2 = document.createElement('h2'); h2.append(g.title);
    if (g.bulk) for (const [label, v] of [['모두 삭제', 'delete'], ['모두 유지', 'keep']]) {
      const b = document.createElement('button'); b.textContent = label;
      b.onclick = () => { g.items.forEach(it => saved[it.k] = v); set(g.items[0].k, v); }; h2.append(b);
    }
    const row = document.createElement('div'); row.className = 'row';
    g.items.forEach(it => row.append(card(it)));
    box.append(h2, row); root.append(box);
  }
}
section(`비슷한 사진 묶음 (${DATA.groups.length}개)`, '묶음마다 가장 잘 나온 1장을 유지로 추천했습니다. 다른 장이 더 좋으면 눌러서 바꾸세요.', DATA.groups);
section(`의미 없는 사진 후보 (${DATA.junk.reduce((a, g) => a + g.items.length, 0)}장)`, '자동 분류가 틀릴 수 있어 기본값은 유지입니다. 지울 것만 누르거나 "모두 삭제"를 쓰세요.', DATA.junk);
paint();
document.getElementById('reset').onclick = () => { if (confirm('직접 바꾼 선택을 모두 지우고 추천값으로 되돌릴까요?')) { saved = {}; try { localStorage.removeItem(KEY); } catch (e) {} paint(); } };
document.getElementById('export').onclick = () => {
  const out = [...items.values()].filter(it => isDel(it.k)).map(it => ({url: it.u, name: it.n, item_key: it.k}));
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify(out, null, 1)], {type: 'application/json'}));
  a.download = 'decisions.json'; a.click();
};
</script>
"""


def _item(r, info, rec):
    when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r["taken_ts"])) if r["taken_ts"] else "시각 없음"
    return {"k": r["item_key"], "s": r["sha256"], "n": r["name"], "u": r["url"], "rec": rec,
            "info": f"{when} · {r['width']}×{r['height']} · {info}"}


def write(conn, out: Path):
    groups = {}
    for r in conn.execute(GROUP_SQL):
        groups.setdefault(r["group_id"], []).append(
            _item(r, f"점수 {r['score']:.2f} · 선명도 {r['sharpness']:.0f}", "keep" if r["is_best"] else "delete"))
    junk = {}
    for r in conn.execute(JUNK_SQL):
        junk.setdefault(r["reason"], []).append(_item(r, f"{KOREAN[r['reason']]} {r['value']:.2f}", "keep"))
    data = {
        "groups": [{"title": f"#{gid} · {len(items)}장", "items": items} for gid, items in groups.items()],
        "junk": [{"title": f"{KOREAN[reason]} · {len(items)}장", "items": items, "bulk": True} for reason, items in junk.items()],
    }
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    out.write_text(PAGE.replace("__DATA__", payload), encoding="utf-8")
    drop = sum(1 for items in groups.values() for it in items if it["rec"] == "delete")
    return len(groups), drop, sum(len(v) for v in junk.values())
