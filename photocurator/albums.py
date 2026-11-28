"""이벤트별 앨범 이름을 정하고 Google Photos에 옮겨 적을 때 쓰는 작업 페이지 생성."""
import json
from pathlib import Path

PAGE = """<!doctype html><meta charset="utf-8"><title>앨범 만들기</title>
<style>
body{font-family:system-ui,'Malgun Gothic',sans-serif;margin:0;background:#f4f4f2;color:#222}
header{position:sticky;top:0;background:#fff;border-bottom:1px solid #ddd;padding:10px 24px;display:flex;gap:16px;align-items:center;z-index:1}
header b{font-size:15px}#count{flex:1;color:#555;font-size:13px}
button{font:inherit;font-size:13px;padding:5px 10px;border:1px solid #bbb;border-radius:6px;background:#fff;cursor:pointer}
button.main{background:#222;color:#fff;border-color:#222}
main{padding:16px 24px;max-width:1500px}
.how{background:#fff;border-radius:8px;padding:12px 20px;font-size:13px;color:#444;line-height:1.7}
h1{font-size:18px;margin:28px 0 10px}
.e{background:#fff;border-radius:8px;padding:12px 16px;margin-bottom:12px}
.e.off{opacity:.5}.e.done{background:#eef6ef}
.top{display:flex;flex-wrap:wrap;gap:10px;align-items:center;font-size:13px;color:#555}
.top input[type=text]{font:inherit;font-size:15px;font-weight:600;padding:5px 8px;border:1px solid #ccc;border-radius:6px;width:300px;color:#222}
.top label{display:flex;gap:4px;align-items:center;cursor:pointer}.meta{flex:1;min-width:260px}
.strip{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}
.strip img{width:110px;height:83px;object-fit:cover;border:3px solid transparent;border-radius:5px;cursor:pointer;box-sizing:border-box;background:#eee}
.strip img.b{border-color:#e0a100}
.best{background:#fffaf0;border:1px solid #f0dfb0}
.best .strip a{position:relative;display:block}.best .strip img{cursor:pointer}
a{color:#36c}
</style>
<header><b id="title"></b><span id="count"></span><button id="export" class="main">작업 내용 내보내기</button></header>
<main>
<div class="how"><b>사용법</b><br>
1. 이벤트마다 앨범 이름을 고칩니다. 앨범으로 만들 필요가 없으면 "앨범 만들기"를 끕니다. <b>이름을 똑같이 쓰면 한 앨범으로 합쳐집니다.</b><br>
2. 사진을 누르면 그해 "베스트" 후보(노란 테두리)로 넣거나 뺍니다. 처음 표시된 것은 선명도 기준 추천일 뿐입니다.<br>
3. Google Photos에 옮기기: "첫 사진"을 열어 날짜를 확인 → 사진 목록에서 그 사진을 선택 → 마지막 사진을 Shift+클릭 → + → 앨범 → 새 앨범 → "복사"한 이름 붙여넣기. 끝나면 "반영 완료"를 켭니다.<br>
4. 이름과 선택은 이 브라우저에 저장됩니다. "작업 내용 내보내기"로 받은 albums.json 을 이 페이지와 같은 폴더에 두면 페이지를 다시 만들어도 이어집니다.</div>
<div id="root"></div></main>
<script>
const DATA = __DATA__;
const KEY = 'photocurator-albums-' + DATA.lib;
let st = {t: {}, on: {}, done: {}, best: {}};
try { const s = JSON.parse(localStorage.getItem(KEY) || 'null') || DATA.seed; if (s) st = Object.assign(st, s); } catch (e) {}
const save = () => { try { localStorage.setItem(KEY, JSON.stringify(st)); } catch (e) {} summary(); };
const titleOf = e => e.id in st.t ? st.t[e.id] : e.title;
const isOn = e => e.id in st.on ? st.on[e.id] : true;
const isBest = p => p.k in st.best ? st.best[p.k] : p.b;
document.getElementById('title').textContent = '앨범 만들기 · ' + DATA.lib;
function el(tag, props, ...kids) { const x = Object.assign(document.createElement(tag), props || {}); x.append(...kids); return x; }
function link(href, text) { return el('a', {href, target: '_blank', textContent: text}); }
function check(text, on, fn) { const c = el('input', {type: 'checkbox', checked: on}); c.onchange = () => fn(c.checked); return el('label', null, c, text); }

const years = [...new Set(DATA.events.map(e => e.year))];
const bestBox = {};
function drawBest(year) {
  const box = bestBox[year]; box.replaceChildren();
  const picks = DATA.events.filter(e => e.year === year).flatMap(e => e.photos.filter(isBest));
  const name = year + ' 베스트', id = 'best-' + year;
  const copy = el('button', {textContent: '복사'}); copy.onclick = () => navigator.clipboard.writeText(name);
  box.append(el('div', {className: 'top'}, el('b', {textContent: name + ' · ' + picks.length + '장'}), copy,
    el('span', {className: 'meta', textContent: '사진을 눌러 Google Photos에서 연 뒤 ⋮ → 앨범에 추가'}),
    check('반영 완료', !!st.done[id], v => { st.done[id] = v; save(); box.classList.toggle('done', v); })));
  box.classList.toggle('done', !!st.done[id]);
  const strip = el('div', {className: 'strip'});
  picks.forEach(p => { const img = el('img', {loading: 'lazy', src: 'thumbs/' + p.s + '.jpg', title: p.n, className: 'b'});
    strip.append(p.u ? el('a', {href: p.u, target: '_blank'}, img) : img); });
  box.append(strip);
}
function summary() {
  const on = DATA.events.filter(isOn), names = new Set(on.map(titleOf));
  const done = on.filter(e => st.done[e.id]).length;
  const best = DATA.events.flatMap(e => e.photos).filter(isBest).length;
  document.getElementById('count').textContent = `이벤트 ${DATA.events.length}개 → 앨범 ${names.size}개 (반영 완료 ${done}/${on.length}) · 베스트 ${best}장 · 앨범에 들어가는 항목 ${on.reduce((a, e) => a + e.count, 0)}/${DATA.total}`;
}
const root = document.getElementById('root');
for (const year of years) {
  root.append(el('h1', {textContent: year + '년'}));
  for (const e of DATA.events.filter(e => e.year === year)) {
    const box = el('div', {className: 'e'});
    const input = el('input', {type: 'text', value: titleOf(e)});
    input.oninput = () => { st.t[e.id] = input.value; save(); };
    const copy = el('button', {textContent: '복사'}); copy.onclick = () => navigator.clipboard.writeText(input.value);
    const where = e.km ? ` · 집에서 ${e.km}km` : '';
    const meta = el('span', {className: 'meta', textContent: `${e.start} ~ ${e.end} · ${e.count}개 (동영상 ${e.videos})${where} · `});
    if (e.first) meta.append(link(e.first, '첫 사진'), ' · ', link(e.last, '마지막 사진'));
    const paint = () => { box.classList.toggle('off', !isOn(e)); box.classList.toggle('done', !!st.done[e.id]); };
    box.append(el('div', {className: 'top'},
      check('앨범 만들기', isOn(e), v => { st.on[e.id] = v; save(); paint(); }), input, copy, meta,
      check('반영 완료', !!st.done[e.id], v => { st.done[e.id] = v; save(); paint(); })));
    const strip = el('div', {className: 'strip'});
    for (const p of e.photos) {
      const img = el('img', {loading: 'lazy', src: 'thumbs/' + p.s + '.jpg', title: p.n});
      img.classList.toggle('b', isBest(p));
      img.onclick = () => { st.best[p.k] = !isBest(p); img.classList.toggle('b', isBest(p)); save(); drawBest(year); };
      strip.append(img);
    }
    box.append(strip); paint(); root.append(box);
  }
  bestBox[year] = el('div', {className: 'e best'}); root.append(bestBox[year]); drawBest(year);
}
summary();
document.getElementById('export').onclick = () => {
  const albums = {};
  DATA.events.filter(isOn).forEach(e => (albums[titleOf(e)] = albums[titleOf(e)] || []).push(
    {start: e.start, end: e.end, count: e.count, first: e.first, last: e.last}));
  const best = {};
  years.forEach(y => best[y + ' 베스트'] = DATA.events.filter(e => e.year === y).flatMap(e => e.photos.filter(isBest)).map(p => ({name: p.n, url: p.u, item_key: p.k})));
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify({state: st, albums, best}, null, 1)], {type: 'application/json'}));
  a.download = 'albums.json'; a.click();
};
</script>
"""


def write(out: Path, lib: str, events, total: int):
    seed_file = out.parent / "albums.json"
    seed = json.loads(seed_file.read_text(encoding="utf-8")).get("state") if seed_file.exists() else None
    data = {"lib": lib, "events": events, "total": total, "seed": seed}
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    out.write_text(PAGE.replace("__DATA__", payload), encoding="utf-8")
