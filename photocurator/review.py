"""삭제(또는 업로드 제외) 후보를 눈으로 확인하고 결정하는 로컬 HTML 페이지 생성."""
import json
import time
from pathlib import Path

from .junk import KOREAN

COLS = "f.item_key, f.sha256, f.name, f.url, MIN(f.path) path, f.taken_ts, f.width, f.height"
GROUP_SQL = f"""
SELECT s.group_id, s.score, s.is_best, a.sharpness, {COLS}
FROM similar s JOIN files f USING (item_key) JOIN analysis a USING (sha256)
GROUP BY s.item_key ORDER BY s.group_id, f.taken_ts, f.name
"""
JUNK_SQL = f"""
SELECT j.reason, j.value, {COLS}
FROM junk j JOIN files f USING (sha256)
GROUP BY f.item_key ORDER BY j.reason, f.taken_ts, f.name
"""
OVERLAP_SQL = f"""
SELECT o.kind, o.sim, o.other_url, {COLS}
FROM overlap o JOIN files f USING (item_key)
WHERE f.kind = 'photo' AND f.sha256 IN (SELECT sha256 FROM analysis)
GROUP BY f.item_key ORDER BY f.taken_ts, f.name
"""

PAGE = """<!doctype html><meta charset="utf-8"><title>사진 정리 검토</title>
<style>
body{font-family:system-ui,'Malgun Gothic',sans-serif;margin:0;background:#f4f4f2;color:#222}
header{position:sticky;top:0;background:#fff;border-bottom:1px solid #ddd;padding:10px 24px;display:flex;gap:16px;align-items:center;z-index:1}
header b{font-size:15px}#count{flex:1;color:#555;font-size:13px}
select{font:inherit;font-size:13px;padding:5px 8px;border:1px solid #bbb;border-radius:6px;background:#fff}
label{font-size:13px;white-space:nowrap}[hidden]{display:none}
button{font:inherit;font-size:13px;padding:6px 12px;border:1px solid #bbb;border-radius:6px;background:#fff;cursor:pointer}
button.main{background:#222;color:#fff;border-color:#222}
main{padding:16px 24px}
h1{font-size:16px;margin:24px 0 4px}.note{color:#666;font-size:13px;margin:0 0 12px}
.g{background:#fff;border-radius:8px;padding:12px 16px;margin-bottom:14px}
.g h2{font-size:13px;margin:0 0 10px;color:#555;font-weight:600;display:flex;gap:12px;align-items:center}
.row{display:flex;flex-wrap:wrap;gap:12px}
.p{width:240px;font-size:12px;color:#555;overflow-wrap:anywhere}
.p img{width:240px;height:180px;object-fit:contain;background:#eee;border:4px solid #2e9d57;border-radius:6px;display:block;cursor:pointer;box-sizing:border-box}
.p.del img{border-color:#d9534f;opacity:.55}
.tag{font-weight:700;color:#2e9d57}.p.del .tag{color:#d9534f}
.rec{color:#999}a{color:#36c}
</style>
<header><b id="title"></b><select id="year"></select><select id="month"></select>
<label id="donebox"><input type="checkbox" id="done"> 이 연도 검토 완료</label><span id="count"></span>
<button id="reset">이 화면을 추천값으로</button><button id="export" class="main"></button></header>
<main><p class="note" id="intro"></p><div id="root"></div></main>
<script>
const DATA = __DATA__;
const LOCAL = DATA.local, DEL = LOCAL ? '제외' : '삭제';
const KEY = 'photocurator-decisions-' + DATA.lib;
const $ = id => document.getElementById(id);
const load = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) || d; } catch (e) { return d; } };
const store = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} };
$('title').textContent = '사진 정리 검토 · ' + DATA.lib;
$('export').textContent = DEL + ' 목록 내보내기';
$('intro').textContent = '사진을 누르면 유지(초록)와 ' + DEL + '(빨강)가 바뀝니다. 선택은 이 브라우저에 저장됩니다. ' +
  '위에서 연도(와 달)를 골라 나눠서 검토하고, 다 본 연도는 "검토 완료"로 표시하세요. 내보내기는 검토 완료한 연도만 담습니다. ' +
  '이 페이지는 아무것도 지우지 않으며, 내보내기는 목록 파일(decisions.json)만 만듭니다. ' +
  (LOCAL ? '"제외"는 업로드용 폴더에 넣지 않는다는 뜻이고 원본 파일은 그대로 남습니다.' : '');
let saved = load(KEY, {});
const done = new Set(load(KEY + '-done', []));
// 같은 사진이 여러 섹션에 나오면 삭제 추천이 우선한다.
const items = new Map();
for (const sec of [DATA.overlap, DATA.groups, DATA.junk]) for (const g of sec) for (const it of g.items)
  if (!items.has(it.k) || it.rec === 'delete') items.set(it.k, Object.assign({}, items.get(it.k), it));
const isDel = k => (k in saved ? saved[k] : items.get(k).rec) === 'delete';
const yearOf = it => it.p ? it.p.slice(0, 4) : 'none';
const yearName = y => y === 'none' ? '시각 없음' : y + '년';
const perYear = new Map(), perMonth = new Map();
for (const it of items.values()) {
  perYear.set(yearOf(it), (perYear.get(yearOf(it)) || 0) + 1);
  if (it.p) perMonth.set(it.p, (perMonth.get(it.p) || 0) + 1);
}
const years = [...perYear.keys()].sort();
const view = load(KEY + '-view', {});
let year = view.y === 'all' || perYear.has(view.y) ? view.y : (years.find(y => !done.has(y)) || years[0] || 'all');
let month = view.m || '';
let shown = new Set();
const inView = it => year === 'all' || (yearOf(it) === year && (!month || it.p === month));
function opt(sel, value, text) { const o = document.createElement('option'); o.value = value; o.textContent = text; sel.append(o); }
function fillYears() {
  const sel = $('year'); sel.textContent = '';
  for (const y of years) opt(sel, y, `${yearName(y)} · ${perYear.get(y)}장${done.has(y) ? ' ✓' : ''}`);
  opt(sel, 'all', `전체 기간 · ${items.size}장`);
  sel.value = year;
}
function fillMonths() {
  const sel = $('month'); sel.textContent = '';
  const months = [...perMonth.keys()].filter(p => p.slice(0, 4) === year).sort();
  if (!months.includes(month)) month = '';
  opt(sel, '', '모든 달');
  for (const p of months) opt(sel, p, `${+p.slice(5)}월 · ${perMonth.get(p)}장`);
  sel.value = month; sel.hidden = months.length < 2;
}
function link(href, text) { const a = document.createElement('a'); a.href = href; a.target = '_blank'; a.textContent = text; return a; }
function card(it) {
  shown.add(it.k);
  const d = document.createElement('div'); d.className = 'p'; d.dataset.k = it.k;
  const img = document.createElement('img'); img.loading = 'lazy'; img.src = 'thumbs/' + it.s + '.jpg';
  img.onclick = () => set(it.k, isDel(it.k) ? 'keep' : 'delete');
  const tag = document.createElement('span'); tag.className = 'tag';
  const rec = document.createElement('span'); rec.className = 'rec'; rec.textContent = ' ' + it.info;
  const info = document.createElement('div');
  info.append(tag, rec, document.createElement('br'), it.n, document.createElement('br'));
  if (it.u) info.append(link(it.u, 'Google Photos에서 보기'));
  else if (it.f) info.append(link(it.f, '원본 열기'));
  if (it.ref) info.append(' · ', link(it.ref, 'Google Photos의 같은 사진'));
  d.append(img, info); return d;
}
function paint() {
  document.querySelectorAll('.p').forEach(d => {
    const del = isDel(d.dataset.k); d.classList.toggle('del', del);
    d.querySelector('.tag').textContent = del ? DEL : '유지';
  });
  const n = [...items.keys()].filter(isDel).length, v = [...shown].filter(isDel).length;
  const all = `전체 ${items.size}장 중 ${DEL} ${n}장`;
  $('count').textContent = year === 'all' ? `${all} · 유지 ${items.size - n}장`
    : `이 화면 ${shown.size}장 중 ${DEL} ${v}장 · ${all} · 검토 완료 ${done.size}/${years.length}개 연도`;
}
function set(k, v) { saved[k] = v; store(KEY, saved); paint(); }
function section(title, note, groups) {
  if (!groups.length) return;
  const root = $('root');
  const h = document.createElement('h1'); h.textContent = title; root.append(h);
  const p = document.createElement('p'); p.className = 'note'; p.textContent = note; root.append(p);
  for (const g of groups) {
    const box = document.createElement('div'); box.className = 'g';
    const h2 = document.createElement('h2'); h2.append(`${g.title} · ${g.items.length}장`);
    if (g.bulk) for (const [label, v] of [['모두 ' + DEL, 'delete'], ['모두 유지', 'keep']]) {
      const b = document.createElement('button'); b.textContent = label;
      b.onclick = () => { g.items.forEach(it => saved[it.k] = v); set(g.items[0].k, v); }; h2.append(b);
    }
    const row = document.createElement('div'); row.className = 'row';
    g.items.forEach(it => row.append(card(it)));
    box.append(h2, row); root.append(box);
  }
}
const total = gs => gs.reduce((a, g) => a + g.items.length, 0);
// 묶음은 쪼개지 않도록 첫 장의 기간을 따르고, 나머지 섹션은 사진별로 거른다.
function pick(groups, whole) {
  return groups.map(g => Object.assign({}, g, {items: whole ? (inView(g.items[0]) ? g.items : []) : g.items.filter(inView)}))
    .filter(g => g.items.length);
}
function render() {
  $('root').textContent = ''; shown = new Set();
  const overlap = pick(DATA.overlap), groups = pick(DATA.groups, true), junk = pick(DATA.junk);
  section(`다른 곳에 이미 있는 사진 (${total(overlap)}장)`, '비교한 라이브러리에 같은 사진이 이미 있어 ' + DEL + '로 추천했습니다. 다시 올리면 중복이 됩니다.', overlap);
  section(`비슷한 사진 묶음 (${groups.length}개)`, '묶음마다 가장 잘 나온 1장을 유지로 추천했습니다. 다른 장이 더 좋으면 눌러서 바꾸세요.', groups);
  section(`의미 없는 사진 후보 (${total(junk)}장)`, '자동 분류가 틀릴 수 있어 기본값은 유지입니다. 필요한 것만 누르거나 "모두 ' + DEL + '"를 쓰세요.', junk);
  if (!shown.size) { const p = document.createElement('p'); p.className = 'note'; p.textContent = '이 기간에는 검토할 사진이 없습니다.'; $('root').append(p); }
  $('done').checked = done.has(year); $('donebox').hidden = year === 'all';
  store(KEY + '-view', {y: year, m: month});
  paint();
}
fillYears(); fillMonths(); render();
$('year').onchange = e => { year = e.target.value; month = ''; fillMonths(); render(); scrollTo(0, 0); };
$('month').onchange = e => { month = e.target.value; render(); scrollTo(0, 0); };
$('done').onchange = e => { e.target.checked ? done.add(year) : done.delete(year); store(KEY + '-done', [...done]); fillYears(); paint(); };
$('reset').onclick = () => { if (confirm('지금 화면에 보이는 사진의 선택을 지우고 추천값으로 되돌릴까요?')) { shown.forEach(k => delete saved[k]); store(KEY, saved); paint(); } };
$('export').onclick = () => {
  let pool = [...items.values()];
  if (done.size) pool = pool.filter(it => done.has(yearOf(it)));
  else if (years.length > 1 && !confirm('검토 완료로 표시한 연도가 없습니다. 아직 보지 않은 연도의 추천값까지 모두 내보낼까요?')) return;
  const out = pool.filter(it => isDel(it.k)).map(it => ({url: it.u, name: it.n, item_key: it.k}));
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify(out, null, 1)], {type: 'application/json'}));
  a.download = 'decisions.json'; a.click();
};
</script>
"""


def write(conn, out: Path, lib: str, root: Path):
    local = conn.execute("SELECT COUNT(*) FROM files WHERE url IS NOT NULL").fetchone()[0] == 0

    def item(r, info, rec, ref=None):
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r["taken_ts"])) if r["taken_ts"] else "시각 없음"
        return {"k": r["item_key"], "s": r["sha256"], "n": r["name"], "u": r["url"], "rec": rec, "ref": ref,
                "p": time.strftime("%Y-%m", time.localtime(r["taken_ts"])) if r["taken_ts"] else "",
                "f": None if r["url"] else (root / r["path"]).as_uri(),
                "info": f"{when} · {r['width']}×{r['height']} · {info}"}

    groups = {}
    for r in conn.execute(GROUP_SQL):
        groups.setdefault(r["group_id"], []).append(
            item(r, f"점수 {r['score']:.2f} · 선명도 {r['sharpness']:.0f}", "keep" if r["is_best"] else "delete"))
    junk = {}
    for r in conn.execute(JUNK_SQL):
        junk.setdefault(r["reason"], []).append(item(r, f"{KOREAN[r['reason']]} {r['value']:.2f}", "keep"))
    overlap = {}
    for r in conn.execute(OVERLAP_SQL):
        label = "같은 파일" if r["kind"] == "exact" else "같은 사진의 다른 화질"
        info = label if r["kind"] == "exact" else f"유사도 {r['sim']:.3f}"
        overlap.setdefault(label, []).append(item(r, info, "delete", r["other_url"]))
    data = {
        "lib": lib, "local": local,
        "groups": [{"title": f"#{gid}", "items": items} for gid, items in groups.items()],
        "junk": [{"title": KOREAN[k], "items": v, "bulk": True} for k, v in junk.items()],
        "overlap": [{"title": k, "items": v, "bulk": True} for k, v in overlap.items()],
    }
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    out.write_text(PAGE.replace("__DATA__", payload), encoding="utf-8")
    return {"groups": len(groups), "drop": sum(1 for v in groups.values() for it in v if it["rec"] == "delete"),
            "junk": sum(len(v) for v in junk.values()), "overlap": sum(len(v) for v in overlap.values())}
