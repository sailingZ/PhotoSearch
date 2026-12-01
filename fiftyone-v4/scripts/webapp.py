"""Local web UI for Jina v4 multi-vector (MaxSim) text-to-image search.

http://127.0.0.1:5152

- Encodes the Chinese/English query with return_multivector=True + retrieval
  `query` prompt, searches Qdrant with late interaction (MaxSim).
- Renders results in Qdrant's returned order.
- "Open in FiftyOne" writes an ordered saved view back into the running FiftyOne
  dataset so the gallery itself stays FiftyOne.
"""
import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import threading

import v4_common as C
from flask import Flask, Response, abort, jsonify, request, send_file

THUMB_DIR = os.path.join(C.V4_ROOT, "cache", "thumbs")
os.makedirs(THUMB_DIR, exist_ok=True)
V2_PY = os.path.join(C.FO_ROOT, "venv", "Scripts", "python.exe")
SCRIPTS = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)
_model = None
_model_lock = threading.Lock()
_gpu_lock = threading.Lock()


def get_model():
    global _model
    with _model_lock:
        if _model is None:
            C.log("loading jina-embeddings-v4 (first query pays this once)")
            _model = C.load_model()
            C.log("model ready")
        return _model


PAGE = """<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Jina v4 MaxSim 图库检索</title><style>
:root{color-scheme:dark light}
body{margin:0;font:15px/1.5 "Segoe UI",system-ui,sans-serif;background:#111418;color:#e6e8eb}
header{position:sticky;top:0;background:#171b21;border-bottom:1px solid #262c35;padding:14px 20px;z-index:5}
h1{font-size:16px;margin:0 0 10px;font-weight:600}
h1 small{font-weight:400;color:#8b96a5;margin-left:8px}
form{display:flex;flex-direction:column;gap:10px}
.row1{display:flex;gap:8px;align-items:center}
input[type=text]{flex:1;min-width:280px;padding:10px 12px;border-radius:6px;border:1px solid #2d3540;background:#0d1014;color:#e6e8eb;font-size:15px}
select,button{padding:8px 12px;border-radius:6px;border:1px solid #2d3540;background:#232a33;color:#e6e8eb;cursor:pointer;font-size:14px}
button.primary{background:#ff6d04;border-color:#ff6d04;color:#101010;font-weight:600;padding:10px 22px}
/* Each control gets its own caption. The bar used to be one undifferentiated run
   of dropdowns whose labels were bare numbers - you had to already know what
   0.55 meant to use it. */
.bar{display:flex;gap:16px;flex-wrap:wrap;align-items:flex-end}
.fld{display:flex;flex-direction:column;gap:3px}
.fld>span{font-size:11px;color:#6f7c8c;padding-left:2px}
.fld select{min-width:132px}
.sep{width:1px;align-self:stretch;background:#2a313b;margin:2px 2px 4px}
.chk{display:flex;align-items:center;gap:6px;color:#9aa5b4;font-size:13px;padding-bottom:9px;cursor:pointer}
details.help{margin-top:2px}
details.help summary{color:#6f7c8c;font-size:12px;cursor:pointer;list-style:none;user-select:none}
details.help summary::before{content:"▸ ";}
details.help[open] summary::before{content:"▾ ";}
details.help div{color:#8b96a5;font-size:12.5px;line-height:1.75;padding:8px 0 2px;max-width:920px}
details.help b{color:#c3ccd8}
/* Style lives in its own rail rather than the top bar: 43 controlled terms in a
   dropdown means two clicks and no overview, and the bar was already crowded. As
   chips they are all visible at once, tick several to AND them. */
.main{display:flex;align-items:flex-start}
#side{position:sticky;top:0;flex:0 0 246px;max-height:100vh;overflow:auto;
  padding:16px 14px 40px 20px;border-right:1px solid #222831}
#side h2{font-size:11px;color:#6f7c8c;margin:0;font-weight:600;letter-spacing:.06em;
  display:flex;justify-content:space-between;align-items:center}
#side h2 button{padding:2px 8px;font-size:11px;border-radius:4px}
/* Density was the complaint: 43 bordered pills stacked in one column read as
   noise. Borders dropped, breathing room between groups, most-used first, and
   anything under 10 images folded away - that is 13 of the 43 hidden by default. */
#side .grp{font-size:11px;color:#8b96a5;font-weight:600;margin:22px 0 8px;
  padding-bottom:5px;border-bottom:1px solid #222831}
.tag{display:inline-block;font-size:13px;line-height:1.7;padding:3px 10px;margin:0 5px 7px 0;
  border-radius:13px;border:1px solid transparent;background:#1e242c;color:#c3ccd8;
  cursor:pointer;user-select:none}
.tag:hover{background:#28313b}
.tag.on{background:#ff6d04;color:#101010;font-weight:600}
.tag em{font-style:normal;color:#5f6b7a;font-size:11px;margin-left:4px}
.tag.on em{color:#8a4a06}
.more{display:block;font-size:11.5px;color:#5f6b7a;cursor:pointer;margin:1px 0 2px;
  user-select:none}
.more:hover{color:#8ab4ff}
#content{flex:1;min-width:0}
#meta{padding:10px 20px;color:#8b96a5;font-size:13px}
#grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:12px;padding:0 20px 40px}
figure{margin:0;background:#191d23;border:1px solid #262c35;border-radius:8px;overflow:hidden}
figure img{width:100%;height:190px;object-fit:cover;display:block;background:#0d1014}
figcaption{padding:7px 9px;font-size:12px;color:#9aa5b4;word-break:break-all}
.score{color:#ff9d4d;font-weight:600}
.rank{color:#5f6b7a}
.kw{color:#101010;background:#7bd88f;border-radius:3px;padding:0 5px;font-weight:600}
a{color:#8ab4ff}
</style></head><body>
<header>
<h1>Jina Embeddings v4 · 多向量 late interaction (MaxSim)<small id="stat"></small></h1>
<form id="f" onsubmit="go(event)">
<div class="row1">
 <input type="text" id="q" placeholder="每个条件用逗号分开，例如：透明材质的化妆品，硬光投影，大特写" autofocus>
 <button class="primary" type="submit">检索</button>
 <button type="button" onclick="toFiftyOne()">在 FiftyOne 中打开</button>
</div>
<div class="bar">
 <label class="fld"><span>一级目录</span>
  <select id="cat" onchange="fillSubs()"><option value="">全部目录</option></select></label>
 <label class="fld"><span>二级目录</span>
  <select id="sub"><option value="">不限</option></select></label>
 <div class="sep"></div>
 <label class="fld"><span>色调（按实测数值，不受白底影响）</span>
  <select id="tone">
   <option value="">不限</option>
   <option value="sat_high">主体色彩浓 · 前 25%</option>
   <option value="sat_vhigh">主体色彩最浓 · 前 10%</option>
   <option value="sat_low">主体色彩淡 · 后 25%</option>
   <option value="sat_vlow">主体色彩最淡 · 后 10%</option>
   <option value="bright">整体明亮 · 前 25%</option>
   <option value="dark">整体暗调 · 后 25%</option>
   <option value="vivid">色彩丰富 · 前 25%</option>
   <option value="muted">色彩寡淡 · 后 25%</option>
  </select></label>
 <div class="sep"></div>
 <label class="fld"><span>像不像（搜不到就返回 0 张）</span>
  <select id="floor">
   <option value="0">不限 · 硬凑也要看</option>
   <option value="0.52">宽松 · 找抽象风格用</option>
   <option value="0.55" selected>标准（推荐）</option>
   <option value="0.58">严格 · 只要挺像的</option>
   <option value="0.61">最严 · 只要最像的</option>
  </select></label>
 <label class="fld"><span>再按库内排名筛一道</span>
  <select id="strict">
   <option value="0.50">不限</option>
   <option value="0.80">前 20%</option>
   <option value="0.92" selected>前 8%（推荐）</option>
   <option value="0.97">前 3%</option>
   <option value="0.99">前 1%</option>
  </select></label>
 <div class="sep"></div>
 <label class="fld"><span>最多显示</span>
  <select id="limit"><option>25</option><option selected>60</option>
   <option>120</option><option>400</option></select></label>
 <label class="chk"><input type="checkbox" id="kw" checked>文字标签参与</label>
 <a href="http://127.0.0.1:5151" target="_blank" style="padding-bottom:9px">FiftyOne →</a>
</div>
<details class="help"><summary>这些选项分别是什么意思</summary><div>
<b>像不像</b> —— 最常用的一个。以前只有排名筛选，那是纯相对的：不管匹配多烂，永远返回池子的
8%，搜「宇航员在月球上骑马」也会硬凑 97 张出来。现在这一栏看的是绝对匹配度，实测<b>库里确实有的
东西能到 0.63–0.68，库里没有的最高只到 0.46–0.56</b>，所以「标准」档能把硬凑变成老实返回 0 张，
并告诉你卡在哪个词上。搜抽象风格词（这类词分数天生偏低）时调「宽松」；结果太杂时调「严格」。
纯英文条件会自动加 0.085，因为英文整体分数偏高约 0.09，不用手动调。<br>
<b>再按库内排名筛一道</b> —— 在上面那道之后再卡一次，要求每个条件都进全库前 N%。
两道是叠加的，一般不用动。<br>
<b>色调</b> —— 按实测像素数值筛，不是让模型看的。饱和度看的是<b>主体</b>（第 90 百分位），
所以白底上摆几个艳色物件也算「色彩浓」，不会被大片白色拉平。<br>
<b>左侧的风格标签</b> —— 受控词表，列出来的就是图上可能有的词，后面的数字是有多少张图带这个标签。
可以多选，勾几个就要求同时满足。这类全局调性向量基本搜不到（在「高级极简」目录里搜「高级极简」，
向量最高分只有 0.475），所以这一栏走标签精确匹配，不走向量。<br>
<b>文字标签参与</b> —— 把文件名和 AI 生成的关键词也算作证据。命中的图排最前，
并且能救回向量分不够但文字明确对上的图。关掉就是纯向量检索。<br>
逗号分隔的每个条件都会<b>单独检索</b>，只有每一条都达标的图才返回，不够就返回少的，不补齐。
第一次检索要等模型加载。
</div></details>
</form></header>
<div class="main">
<aside id="side">
 <h2>风格标签 <button type="button" onclick="clearStyles()">清空</button></h2>
 <div id="tags"></div>
</aside>
<section id="content">
<div id="meta">输入要找的画面，多个条件用逗号分开。第一次检索要等模型加载。</div>
<div id="grid"></div>
</section>
</div>
<script>
let last=[],folders=[];
async function stat(){const r=await fetch('/api/status');const j=await r.json();
 document.getElementById('stat').textContent=` · ${j.points} 张已索引 / ${j.total} 张 · ${j.comparator}`;}
stat();setInterval(stat,15000);
async function loadFolders(){const r=await fetch('/api/folders');const j=await r.json();
 folders=j.categories||[];
 const cat=document.getElementById('cat');
 cat.innerHTML='<option value="">全部目录</option>'+folders.map(c=>
  `<option value="${c.name}">${c.name} (${c.count})</option>`).join('');
 fillSubs();}
function fillSubs(){const cat=document.getElementById('cat').value;
 const sub=document.getElementById('sub');
 const c=folders.find(x=>x.name===cat);
 sub.innerHTML='<option value="">不限</option>'+(c?c.subs:[]).map(s=>
  `<option value="${s.name}">${s.name} (${s.count})</option>`).join('');
 sub.disabled=!c||!c.subs.length;}
loadFolders();
let picked=new Set();
const MIN_SHOWN=10;   // below this a term is folded away rather than deleted
function chip(t){return `<span class="tag" data-t="${t.name}">${t.name}<em>${t.count}</em></span>`;}
async function loadStyles(){const r=await fetch('/api/styles');const j=await r.json();
 let html='';
 for(const [g,terms] of Object.entries(j.groups||{})){
  const live=terms.filter(t=>t.count>0).sort((a,b)=>b.count-a.count);
  if(!live.length) continue;
  const main=live.filter(t=>t.count>=MIN_SHOWN), rest=live.filter(t=>t.count<MIN_SHOWN);
  html+=`<div class="grp">${g}</div>`+(main.length?main:rest).map(chip).join('');
  if(main.length&&rest.length)
   html+=`<span class="more" onclick="expand(this)" data-html="${
     encodeURIComponent(rest.map(chip).join(''))}">+ ${rest.length} 个少见的</span>`;}
 document.getElementById('tags').innerHTML=html;
 bindTags();}
function expand(el){el.insertAdjacentHTML('beforebegin',
  decodeURIComponent(el.dataset.html)); el.remove(); bindTags();}
function bindTags(){document.querySelectorAll('#tags .tag').forEach(el=>{
  el.onclick=()=>{const t=el.dataset.t;
   if(picked.has(t)){picked.delete(t);el.classList.remove('on');}
   else{picked.add(t);el.classList.add('on');}
   if(document.getElementById('q').value.trim()) go(new Event('x'));};
  el.classList.toggle('on',picked.has(el.dataset.t));});}
function clearStyles(){picked.clear();
 document.querySelectorAll('#tags .tag.on').forEach(e=>e.classList.remove('on'));
 if(document.getElementById('q').value.trim()) go(new Event('x'));}
loadStyles();
async function go(e){if(e&&e.preventDefault)e.preventDefault();
 const q=document.getElementById('q').value.trim();if(!q)return;
 const n=document.getElementById('limit').value;
 const s=document.getElementById('strict').value;
 const tone=document.getElementById('tone');
 const cat=document.getElementById('cat').value, sub=document.getElementById('sub').value;
 document.getElementById('meta').textContent='检索中…';
 const t=performance.now();
 const fl=document.getElementById('floor').value;
 const r=await fetch('/api/multi?q='+encodeURIComponent(q)+'&limit='+n+'&strict='+s+'&tone='+tone.value
  +'&cat='+encodeURIComponent(cat)+'&sub='+encodeURIComponent(sub)+'&floor='+fl
  +'&kw='+(document.getElementById('kw').checked?1:0)
  +'&style='+encodeURIComponent([...picked].join(',')));
 const j=await r.json();
 if(j.error){document.getElementById('meta').textContent='错误: '+j.error;return;}
 last=j.results;
 const gate=Math.round((1-j.strict)*100);
 const parts=[];
 if(j.category) parts.push(j.subcategory? j.category+' / '+j.subcategory : j.category);
 if(j.style) parts.push('风格 '+j.style.split(',').join(' + '));
 if(j.tone) parts.push(tone.options[tone.selectedIndex].text);
 const scope=parts.length?`${parts.join(' + ')}（${j.pool} 张）`:'全库';
 let msg=`${j.concepts.length} 个条件：`+j.concepts.map(c=>`<b>${c}</b>`).join(' <span class="rank">AND</span> ')+
  ` · 范围 ${scope} · 每条都要进${parts.length?'该范围内':'全库'}前 ${gate}%`+
  (j.floor?` 且匹配度 ≥ ${[...new Set(j.floors)].join(' / ')}`:'')+` · 全部达标 <b>${j.total_passed}</b> 张`;
 if(j.truncated) msg+=`（只显示前 ${j.results.length} 张）`;
 if(j.total_passed===0){
  const weak=j.best_per_concept||[], fl=j.floors||[];
  const slack=weak.map((v,i)=>v-(fl[i]||0));
  const worst=slack.length?slack.indexOf(Math.min(...slack)):-1;
  const ceilings=weak.map((v,i)=>`${j.concepts[i]} ${v}/${fl[i]}`).join('、');
  if(j.floor && worst>=0 && slack[worst]<0){
   msg+= weak.length>1
    ? ` —— 卡在 <b>${j.concepts[worst]}</b> 上：全库最像的也只有 ${weak[worst]}，低于它的下限 ${fl[worst]}（各条 上限/下限 ${ceilings}）。去掉它，或把下限放宽。`
    : ` —— <b>库里没有这个东西</b>。全库最像的一张也只有 ${weak[worst]}，低于下限 ${fl[worst]}。`;
  } else if(weak.length>1){
   msg+=` —— 每个条件单独都有图（各条上限 ${ceilings}），但<b>没有一张同时满足</b>。去掉一个条件，或把下限放宽。`;
  } else {
   msg+=` —— 一张都没有。把排名或下限放宽。`;
  }
 } else {
  if(j.kw_admitted) msg+=` <span class="rank">（其中 ${j.kw_admitted} 张是靠<b>文件名文字</b>救回来的，向量分不够）</span>`;
  if(j.cut_by_floor) msg+=` <span class="rank">（另有 ${j.cut_by_floor} 张排名够、但匹配度不到下限，已丢弃）</span>`;
  if(j.total_passed<10) msg+=` —— 库里就这么多，没有拿次一档的图补齐。`;
 }
 msg+=` <span class="rank">（${j.elapsed_ms} ms / 往返 ${Math.round(performance.now()-t)} ms）</span>`;
 document.getElementById('meta').innerHTML=msg;
 document.getElementById('grid').innerHTML=j.results.map(x=>
  `<figure><img loading="lazy" src="/thumb/${x.sample_id}" title="${x.filepath}">
   <figcaption><span class="rank">#${x.rank}</span> 匹配度 <span class="score">${x.min_score.toFixed(3)}</span>
   ${x.kw_hits?`<span class="kw">文字${x.by_kw?'救回':'命中'}</span>`:''}
   <span class="rank">· 排名 ${(x.min_pct*100).toFixed(1)}%</span>
   <br><span class="rank">${x.per_concept_score.map(p=>p.toFixed(2)).join(' / ')}
   · 饱和 ${x.saturation==null?'-':x.saturation.toFixed(0)}</span>
   <br>${x.filename}</figcaption></figure>`).join('');
}
async function toFiftyOne(){
 if(!last.length){alert('先执行一次检索');return;}
 document.getElementById('meta').textContent='正在写入 FiftyOne 保存视图…';
 const r=await fetch('/api/to-fiftyone',{method:'POST',headers:{'Content-Type':'application/json'},
  body:JSON.stringify({sample_ids:last.map(x=>x.sample_id),query:document.getElementById('q').value})});
 const j=await r.json();
 document.getElementById('meta').innerHTML= j.ok
  ? `已保存视图 <b>${j.view}</b>（${j.count} 张，按 MaxSim 排序）。在 <a href="http://127.0.0.1:5151" target="_blank">FiftyOne</a> 左上角的视图选择器中打开它。`
  : '写入失败: '+(j.error||'');
}
</script></body></html>"""


@app.route("/")
def index():
    return Response(PAGE, mimetype="text/html; charset=utf-8")


@app.route("/api/status")
def status():
    cl = C.qdrant_client(timeout=10)
    try:
        info = cl.get_collection(C.COLLECTION)
        vp = info.config.params.vectors[C.VECTOR_NAME]
        points = info.points_count
        comparator = "%s·%dd·%s" % (vp.multivector_config.comparator.value,
                                    vp.size, vp.distance.value)
    except Exception as e:  # noqa: BLE001
        points, comparator = 0, "unavailable (%s)" % e
    total = 0
    if os.path.exists(C.SAMPLES_JSON):
        with open(C.SAMPLES_JSON, encoding="utf-8") as f:
            total = len(json.load(f))
    return jsonify(points=points, total=total, comparator=comparator)


@app.route("/api/search", methods=["GET", "POST"])
def api_search():
    import time

    from qdrant_client import models

    if request.method == "POST":
        body = request.get_json(force=True) or {}
        q = (body.get("q") or "").strip()
        limit = min(int(body.get("limit") or 40), 5000)
        candidates = body.get("sample_ids") or None
        category = (body.get("cat") or "").strip()
        subcategory = (body.get("sub") or "").strip()
    else:
        q = (request.args.get("q") or "").strip()
        limit = min(int(request.args.get("limit", 40)), 400)
        candidates = None
        category = (request.args.get("cat") or "").strip()
        subcategory = (request.args.get("sub") or "").strip()

    if not q:
        return jsonify(error="empty query"), 400

    t0 = time.time()
    model = get_model()
    with _gpu_lock:
        qvec = C.encode_query_multivector(model, q)

    # Restrict to the caller's candidate set (used by the FiftyOne brain
    # backend so the magnifier composes with the current view/filters) and/or
    # to one folder.
    query_filter = build_tone_filter(None, sample_ids=candidates,
                                     category=category, subcategory=subcategory)

    cl = C.qdrant_client()
    hits = cl.query_points(
        collection_name=C.COLLECTION,
        query=qvec.tolist(),
        using=C.VECTOR_NAME,
        limit=limit,
        with_payload=True,
        query_filter=query_filter,
        # Exact MaxSim. At this collection size it costs ~50 ms over HNSW and
        # gives identical unfiltered results, but filtered HNSW traversal
        # returns only a fraction of a small candidate set (1 of 60 measured).
        search_params=models.SearchParams(exact=True),
    ).points

    return jsonify(
        query=q,
        query_vectors=int(qvec.shape[0]),
        sub_dim=int(qvec.shape[1]),
        elapsed_ms=int((time.time() - t0) * 1000),
        results=[{
            "rank": i + 1,
            "score": float(h.score),
            "sample_id": h.payload["sample_id"],
            "filename": h.payload.get("filename", ""),
            "filepath": h.payload["filepath"],
        } for i, h in enumerate(hits)],
    )


CONCEPT_SPLIT = re.compile(r"[，,;；、\n]+")
CJK = re.compile(r"[一-鿿㐀-䶿]")

# Measured 2026-08-05 on this library: an English prompt scores higher than its
# Chinese equivalent for the *same* image. Mean top-1, present vs absent
# concepts - zh 0.657 / 0.497, en 0.778 / 0.565. The margin is wider in English
# (0.213 vs 0.160), i.e. English genuinely discriminates better, but the whole
# scale shifts up, so one fixed floor cannot serve both: without an offset
# "an MRI scanner" (0.616) sails past the 0.58 gate that correctly rejects
# 核磁共振扫描仪 (0.479).
#
# The offset places the floor at the same *relative* position between the two
# distributions. The Chinese default 0.55 sits 33% of the way from absent to
# present; the English equivalent is 0.565 + 0.33 * 0.213 = 0.635, so +0.085.
LATIN_FLOOR_OFFSET = 0.085


def split_concepts(q):
    return [c.strip() for c in CONCEPT_SPLIT.split(q) if c.strip()]


def mn_hits(per_kw):
    """How many of the concepts the filename text confirms."""
    return sum(1 for k in per_kw if k >= KW_HIT)


def concept_floor(concept, floor):
    """Floor adjusted for the concept's script. Any CJK -> treat as Chinese."""
    if not floor or CJK.search(concept):
        return floor
    return floor + LATIN_FLOOR_OFFSET


# Measured library distribution (color_to_qdrant.py, n=3217), used for the
# tonality presets. These are percentile cut points, not absolute judgements.
#
# Saturation reads `sat_p90`, not the mean. The mean answers "how colourful is
# the average pixel", which a white product background drags to the floor - a
# vivid crayon shot scored 26.5, indistinguishable from a genuinely muted beach
# shot at 36.6. The 90th percentile answers "is there a large vivid region",
# which is what people mean: those two are 134 vs 76. Kept as percentile bands
# rather than fixed-threshold tags because the honest absolute cut (p90>=134)
# covers 63% of this library - useful as a judgement, useless as a filter.
TONE_PRESETS = {
    "":            None,
    "sat_high":    ("sat_p90", 198, None),      # top 25%
    "sat_vhigh":   ("sat_p90", 233, None),      # top 10%
    "sat_low":     ("sat_p90", None, 109),      # bottom 25%
    "sat_vlow":    ("sat_p90", None, 68),       # bottom 10%
    "bright":      ("brightness", 217, None),   # top 25%
    "dark":        ("brightness", None, 166),   # bottom 25%
    "vivid":       ("colorfulness", 61, None),  # top 25%
    "muted":       ("colorfulness", None, 35),  # bottom 25%
}


def build_tone_filter(tone, sample_ids=None, category=None, subcategory=None,
                      style=None):
    """Qdrant filter for a tonality preset, a folder, a style tag, or a candidate set."""
    from qdrant_client import models

    must = []
    if style:
        # The vocabulary is controlled and tags are stored verbatim, so this is an
        # exact match on an array field - no fuzzy matching needed. It is a filter
        # rather than a query concept on purpose: the vectors cannot rank these
        # (0.475 for 高级极简 inside the 高级极简 folder), so asking them to would
        # only add noise. Style narrows the pool; the query text ranks within it.
        # Several ticked chips AND together, so 硬光投影 + 大特写 means both.
        for term in [t.strip() for t in style.split(",") if t.strip()]:
            must.append(models.FieldCondition(
                key="keywords", match=models.MatchValue(value=term)))
    spec = TONE_PRESETS.get(tone or "")
    if spec:
        field, lo, hi = spec
        must.append(models.FieldCondition(
            key=field, range=models.Range(gte=lo, lte=hi)))
    if category:
        must.append(models.FieldCondition(
            key="category", match=models.MatchValue(value=category)))
    if subcategory:
        must.append(models.FieldCondition(
            key="subcategory", match=models.MatchValue(value=subcategory)))
    if sample_ids:
        must.append(models.FieldCondition(
            key="sample_id", match=models.MatchAny(any=list(sample_ids))))
    return models.Filter(must=must) if must else None


_folders_cache = {"points": -1, "tree": None}
_folders_lock = threading.Lock()


def folder_tree():
    """[{name, count, subs: [{name, count}]}] built from the Qdrant payloads.

    Cached against the collection's point count so a re-index invalidates it.
    """
    cl = C.qdrant_client(timeout=30)
    points = cl.get_collection(C.COLLECTION).points_count or 0
    with _folders_lock:
        if _folders_cache["points"] == points and _folders_cache["tree"]:
            return _folders_cache["tree"]

        counts = {}
        offset = None
        while True:
            pts, offset = cl.scroll(
                C.COLLECTION, limit=1024, offset=offset,
                with_payload=["category", "subcategory"], with_vectors=False)
            for p in pts:
                category = p.payload.get("category")
                if not category:
                    continue
                subs = counts.setdefault(category, {})
                subs[p.payload.get("subcategory") or ""] = \
                    subs.get(p.payload.get("subcategory") or "", 0) + 1
            if offset is None:
                break

        tree = [{
            "name": category,
            "count": sum(subs.values()),
            "subs": [{"name": s, "count": n}
                     for s, n in sorted(subs.items()) if s],
        } for category, subs in sorted(counts.items())]
        _folders_cache.update(points=points, tree=tree)
        return tree


# ---------------------------------------------------------------- keyword side
# 89% of this library's filenames carry >=5 Chinese characters of human-written
# description ("产品摄影-建构模型类-光影投射效果", "模拟海滩度假场景，充满夏日活力"),
# and until now search never looked at them. That text is free ground truth: it
# says what the shot IS, where MaxSim only says what it looks like.
#
# Matching is character-bigram coverage rather than substring, so 小孩在画画 still
# hits 小朋友绘画的动作 partially and 圣诞 hits 圣诞节 exactly, with no segmenter
# dependency (jieba is not installed in this venv and Chinese has no spaces).
NOISE = re.compile(r"通过|未通过|待定|副本|参考|\bcopy\b", re.I)
SEP = re.compile(r"[-_.·、,，\s]+")
# Web-scrape debris: dimensions, format/width hints, cache-buster hashes. These
# are "rare" by construction, so an unweighted scheme mistakes them for content -
# `3000x2400_uzpHDvg.format-webp.width-2800_lv2Fqrg` looks information-rich and
# is worth nothing. Latin tokens must be alphabetic and short to survive.
JUNK_LATIN = re.compile(r"^(?:\d|.*\d.*\d|format|webp|width|scaled|banner|jpg|png|"
                        r"jpeg|img|image|photo|pin|shop|collection)$", re.I)
KW_HIT = 0.75          # idf-weighted coverage that counts as a real keyword match
_text_cache = {"points": -1, "docs": None, "idf": None}
_text_lock = threading.Lock()


def bigrams(s):
    """Character bigrams for CJK runs, whole words for latin runs."""
    s = SEP.sub(" ", NOISE.sub(" ", s.lower()))
    out = set()
    for chunk in s.split():
        if CJK.search(chunk):
            if len(chunk) == 1:
                out.add(chunk)
            out.update(chunk[i:i + 2] for i in range(len(chunk) - 1))
        elif 2 < len(chunk) <= 20 and not JUNK_LATIN.match(chunk):
            out.add(chunk)
    return out


def text_docs():
    """({sample_id: set(bigrams)}, {bigram: idf}) over the filenames."""
    import math

    cl = C.qdrant_client(timeout=30)
    points = cl.get_collection(C.COLLECTION).points_count or 0
    with _text_lock:
        if _text_cache["points"] == points and _text_cache["docs"]:
            return _text_cache["docs"], _text_cache["idf"]
        docs, df = {}, {}
        offset = None
        while True:
            pts, offset = cl.scroll(
                C.COLLECTION, limit=1024, offset=offset,
                with_payload=["sample_id", "filepath", "keywords"],
                with_vectors=False)
            for p in pts:
                path = p.payload.get("filepath", "")
                # Filename only. Folder names are deliberately excluded: they
                # are already their own dropdown, and folding them in here made
                # "文具" admit all 107 images of the 文具 folder wholesale,
                # destroying the ranking inside it instead of sharpening it.
                text = os.path.splitext(os.path.basename(path))[0]
                # Generated keywords join the same pool, so one idf table covers
                # both and an image is searchable by whichever source describes
                # it - which is the point for the 537 whose filename says nothing.
                kws = p.payload.get("keywords") or []
                grams = bigrams(text + " " + " ".join(kws))
                docs[p.payload["sample_id"]] = grams
                for g in grams:
                    df[g] = df.get(g, 0) + 1
            if offset is None:
                break
        # 产品 is in 59% of the filenames, 摄影 51%, 通过 46% - matching those
        # tells you nothing. idf collapses them to ~0 while 圣诞 or 卷笔刀 keep
        # their full weight, which is also what makes an information-free name
        # like "产品摄影-光影-通过_1" stop matching anything at all.
        n = max(len(docs), 1)
        idf = {g: math.log(1.0 + n / (1.0 + c)) for g, c in df.items()}
        _text_cache.update(points=points, docs=docs, idf=idf)
        return docs, idf


SPECIFIC_IDF = 3.0     # gram must be rarer than ~5% of filenames to count
SATURATE_IDF = 5.0     # matching this much idf mass is already a full hit
_vocab_cache = {"grams": None}


def vocab_grams():
    """Bigrams of every controlled-vocabulary term, exempt from the idf gate.

    A curated tag is a deliberate retrieval dimension whatever its frequency, so
    judging it by rarity is wrong: 硬光投影 and 大特写 sit on ~8.7% of the library,
    which puts their idf at 2.5 - under SPECIFIC_IDF - and searching for either
    returned nothing at all despite 280-odd images carrying the tag. Frequency
    filtering exists to suppress *accidental* boilerplate in filenames; these
    words were chosen on purpose.
    """
    if _vocab_cache["grams"] is None:
        grams = set()
        try:
            with io.open(STYLE_VOCAB, encoding="utf-8") as f:
                for terms in json.load(f)["groups"].values():
                    for t in terms:
                        grams |= bigrams(t)
        except Exception:  # noqa: BLE001 - fall back to pure idf gating
            pass
        _vocab_cache["grams"] = grams
    return _vocab_cache["grams"]


def keyword_scores(concept):
    """{sample_id: 0..1} = how much of the concept's *specific* wording it carries.

    Weighting by idf is not enough on its own: coverage is a ratio, so a concept
    made entirely of boilerplate ("产品摄影") still scores 1.0 against the 1600
    files that contain it. Only grams above SPECIFIC_IDF are counted at all, and
    a concept with none of them gets no keyword signal - it is a question for the
    vectors, not for the text.

    The denominator saturates at SATURATE_IDF so that one genuinely rare match is
    a full hit: a file literally named 圣诞 answers "圣诞节主题" completely, even
    though it covers only one of that concept's four grams.
    """
    docs, idf = text_docs()
    default = max(idf.values()) if idf else SATURATE_IDF
    keep = vocab_grams()
    qw = {g: idf.get(g, default) for g in bigrams(concept)}
    qw = {g: max(w, SPECIFIC_IDF) if g in keep else w for g, w in qw.items()}
    qw = {g: w for g, w in qw.items() if w >= SPECIFIC_IDF}
    if not qw:
        return {}
    denom = min(sum(qw.values()), SATURATE_IDF)
    out = {}
    for sid, d in docs.items():
        hit = sum(w for g, w in qw.items() if g in d)
        if hit:
            out[sid] = min(hit / denom, 1.0)
    return out


STYLE_VOCAB = os.path.join(C.STATE_DIR, "style_vocab.json")


_styles_cache = {"points": -1, "groups": None}
_styles_lock = threading.Lock()


@app.route("/api/styles")
def api_styles():
    """The controlled style vocabulary with per-term image counts.

    Same file the labelling prompt reads, so the words offered here are exactly
    the words that can have been written onto an image - a free-text style box
    would let you search for wording no image ever carries. Counts come from the
    payloads so a term nothing was tagged with shows up as 0 rather than looking
    like a filter that simply returns nothing.
    """
    try:
        with io.open(STYLE_VOCAB, encoding="utf-8") as f:
            vocab = json.load(f).get("groups", {})
        cl = C.qdrant_client(timeout=30)
        points = cl.get_collection(C.COLLECTION).points_count or 0
        with _styles_lock:
            if _styles_cache["points"] != points or not _styles_cache["groups"]:
                counts, offset = {}, None
                while True:
                    pts, offset = cl.scroll(
                        C.COLLECTION, limit=1024, offset=offset,
                        with_payload=["keywords"], with_vectors=False)
                    for p in pts:
                        for w in set(p.payload.get("keywords") or []):
                            counts[w] = counts.get(w, 0) + 1
                    if offset is None:
                        break
                _styles_cache.update(points=points, groups=counts)
            counts = _styles_cache["groups"]
        return jsonify(groups={g: [{"name": t, "count": counts.get(t, 0)}
                                   for t in terms]
                               for g, terms in vocab.items()})
    except Exception as e:  # noqa: BLE001
        return jsonify(groups={}, error=repr(e)), 503


@app.route("/api/folders")
def api_folders():
    try:
        return jsonify(categories=folder_tree())
    except Exception as e:  # noqa: BLE001
        return jsonify(categories=[], error=repr(e)), 503


def _concept_percentiles(cl, model, concept, n_points, query_filter=None):
    """MaxSim over the whole collection -> percentiles, absolute scores, payloads.

    Raw MaxSim scores are a *sum* of per-token maxima, so they grow with query
    length and are not comparable between concepts - which is exactly why
    stuffing several requirements into one query ranks "a bit of everything"
    above "all of it". Percentile rank within the library is comparable, so an
    AND across concepts becomes meaningful.

    But a percentile is *purely relative*: "top 3%" returns 3% of the pool no
    matter how badly it matches, so a query for something the library simply
    does not contain still comes back with a full page of confident-looking
    filler. Dividing the raw sum by the query's token count undoes the length
    dependence and leaves a mean per-token cosine that IS comparable across
    queries - measured over this library, concepts that are present peak at
    0.63-0.68 while absent ones top out at 0.46-0.56. That is the number the
    `floor` gate below uses, so "nothing matched" can actually be reported.
    """
    from qdrant_client import models

    with _gpu_lock:
        qvec = C.encode_query_multivector(model, concept)
    hits = cl.query_points(
        collection_name=C.COLLECTION,
        query=qvec.tolist(),
        using=C.VECTOR_NAME,
        limit=max(n_points, 1),
        with_payload=True,
        query_filter=query_filter,
        search_params=models.SearchParams(exact=True),
    ).points
    n = len(hits)
    n_tokens = max(int(qvec.shape[0]), 1)
    pct, norm, meta = {}, {}, {}
    for i, h in enumerate(hits):  # best first
        sid = h.payload["sample_id"]
        pct[sid] = 1.0 - (float(i) / (n - 1)) if n > 1 else 1.0
        norm[sid] = float(h.score) / n_tokens
        meta[sid] = h.payload
    return pct, norm, meta, n_tokens


@app.route("/api/multi", methods=["GET", "POST"])
def api_multi():
    """Multi-concept AND search with a real quality gate.

    Every concept is searched separately; an image must clear `strict` on the
    *weakest* of them to be returned. Unlike top-k there is no padding: if only
    six images qualify, six come back.
    """
    import time

    if request.method == "POST":
        body = request.get_json(force=True) or {}
        q = (body.get("q") or "").strip()
        strict = float(body.get("strict") or 0.92)
        limit = min(int(body.get("limit") or 60), 400)
        tone = (body.get("tone") or "").strip()
        category = (body.get("cat") or "").strip()
        subcategory = (body.get("sub") or "").strip()
        floor = float(body.get("floor") or 0)
        use_kw = str(body.get("kw", "1")) not in ("0", "false", "")
        style = (body.get("style") or "").strip()
    else:
        q = (request.args.get("q") or "").strip()
        strict = float(request.args.get("strict", 0.92))
        limit = min(int(request.args.get("limit", 60)), 400)
        tone = (request.args.get("tone") or "").strip()
        category = (request.args.get("cat") or "").strip()
        subcategory = (request.args.get("sub") or "").strip()
        floor = float(request.args.get("floor") or 0)
        use_kw = request.args.get("kw", "1") not in ("0", "false", "")
        style = (request.args.get("style") or "").strip()

    if not q:
        return jsonify(error="empty query"), 400
    concepts = split_concepts(q)
    if not concepts:
        return jsonify(error="empty query"), 400

    t0 = time.time()
    model = get_model()
    cl = C.qdrant_client()
    try:
        n_points = cl.get_collection(C.COLLECTION).points_count or 0
    except Exception as e:  # noqa: BLE001
        return jsonify(error="qdrant unavailable: %r" % e), 503

    pool_filter = build_tone_filter(tone, category=category,
                                    subcategory=subcategory, style=style)
    pcts, norms, meta, vecs = [], [], {}, []
    for c in concepts:
        p, nm, m, nv = _concept_percentiles(cl, model, c, n_points, pool_filter)
        pcts.append(p)
        norms.append(nm)
        meta.update(m)
        vecs.append(nv)
    # With a tonality preset or a folder the percentiles are ranks *within that
    # pool*, so "top 8%" means top 8% of the images in scope, not of the library.
    pool = len(pcts[0]) if pcts else 0

    floors = [concept_floor(c, floor) for c in concepts]
    kws = [keyword_scores(c) if use_kw else {} for c in concepts]

    rows = []
    cut_by_floor = 0
    kw_admitted = 0
    for sid in pcts[0]:
        per = [p.get(sid, 0.0) for p in pcts]
        per_score = [nm.get(sid, 0.0) for nm in norms]
        per_kw = [k.get(sid, 0.0) for k in kws]

        # A concept is satisfied either by the vectors or by the text a human
        # already wrote into the path. The text is allowed to *admit* an image
        # the vectors ranked below the gate - that is the whole point of using
        # it - but it never rejects one.
        vec_ok = [p >= strict and s >= f
                  for p, s, f in zip(per, per_score, floors)]
        ok = [v or k >= KW_HIT for v, k in zip(vec_ok, per_kw)]
        if not all(ok):
            if all(p >= strict for p in per):
                cut_by_floor += 1
            continue
        by_kw = sum(1 for v, k in zip(vec_ok, per_kw) if not v and k >= KW_HIT)
        if by_kw:
            kw_admitted += 1
        rows.append((mn_hits(per_kw), min(per), sum(per) / len(per), sid, per,
                     min(per_score), per_score, per_kw, by_kw))
    # Text-confirmed images first: a filename that says 圣诞 is harder evidence
    # than a patch that merely looks festive.
    rows.sort(key=lambda r: (-r[0], -r[1], -r[2]))

    total_passed = len(rows)
    rows = rows[:limit]
    # Per-concept library ceiling: when nothing passes, this says *which* term
    # the library cannot satisfy rather than just "0 results".
    best_per_concept = [round(max(nm.values()), 4) if nm else 0.0 for nm in norms]
    best_score = max(best_per_concept) if best_per_concept else 0.0

    return jsonify(
        query=q,
        concepts=concepts,
        query_vectors=vecs,
        strict=strict,
        tone=tone,
        category=category,
        subcategory=subcategory,
        style=style,
        floor=floor,
        floors=[round(f, 4) for f in floors],
        cut_by_floor=cut_by_floor,
        use_kw=use_kw,
        kw_admitted=kw_admitted,
        best_score=round(best_score, 4),
        best_per_concept=best_per_concept,
        pool=pool,
        library_size=n_points,
        total_passed=total_passed,
        truncated=total_passed > len(rows),
        elapsed_ms=int((time.time() - t0) * 1000),
        results=[{
            "rank": i + 1,
            "score": round(mn, 4),
            "min_pct": round(mn, 4),
            "avg_pct": round(avg, 4),
            "per_concept": [round(x, 4) for x in per],
            "min_score": round(mn_score, 4),
            "per_concept_score": [round(x, 4) for x in per_score],
            "per_concept_kw": [round(x, 2) for x in per_kw],
            "kw_hits": kw_hits,
            "by_kw": by_kw,
            "sample_id": sid,
            "filename": meta[sid].get("filename", ""),
            "filepath": meta[sid]["filepath"],
            "saturation": meta[sid].get("saturation"),
            "brightness": meta[sid].get("brightness"),
        } for i, (kw_hits, mn, avg, sid, per, mn_score, per_score, per_kw, by_kw)
            in enumerate(rows)],
    )


@app.route("/thumb/<sample_id>")
def thumb(sample_id):
    from PIL import Image

    cl = C.qdrant_client(timeout=10)
    pts, _ = cl.scroll(
        C.COLLECTION, limit=1, with_payload=True, with_vectors=False,
        scroll_filter={"must": [{"key": "sample_id", "match": {"value": sample_id}}]},
    )
    if not pts:
        abort(404)
    path = pts[0].payload["filepath"]
    cache = os.path.join(THUMB_DIR,
                         hashlib.sha1(path.encode("utf-8")).hexdigest() + ".jpg")
    if not os.path.exists(cache):
        with Image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((520, 520))
            im.save(cache, "JPEG", quality=86)
    return send_file(cache, mimetype="image/jpeg")


@app.route("/api/to-fiftyone", methods=["POST"])
def to_fiftyone():
    data = request.get_json(force=True)
    payload = {
        "dataset": C.FO_DATASET,
        "name": "jina_v4_search",
        "sample_ids": data["sample_ids"],
        "description": "Jina v4 MaxSim: %s" % data.get("query", ""),
    }
    env = C.v2_env()
    try:
        p = subprocess.run([V2_PY, os.path.join(SCRIPTS, "save_fiftyone_view.py")],
                           input=json.dumps(payload), capture_output=True,
                           text=True, encoding="utf-8", timeout=180, env=env,
                           cwd=SCRIPTS)
        if p.returncode != 0:
            return jsonify(ok=False, error=(p.stderr or "")[-600:])
        return jsonify(json.loads(p.stdout.strip().splitlines()[-1]))
    except Exception as e:  # noqa: BLE001
        return jsonify(ok=False, error=repr(e))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=5152)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--preload", action="store_true",
                    help="load the model at startup instead of on first query")
    args = ap.parse_args()
    if args.preload:
        get_model()
    C.log("search UI on http://%s:%d" % (args.host, args.port))
    app.run(host=args.host, port=args.port, threaded=True, debug=False)
