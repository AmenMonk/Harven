# -*- coding: utf-8 -*-
"""
#1645 对话检索触发句式指引 单测（真实库只读 + 模型真实视图断言）
①system prompt 含触发句式指引（用真名 search/type=conversation）
②FC 注入清单里 search 工具描述含触发句式+优先级（模型真实能看到）
③search_images 对向护栏 ④真实库检索链路仍通（事故句可搜到）
"""
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.path.insert(0, r'H:\HarvenAI')

PASS = FAIL = 0
def check(desc, cond):
    global PASS, FAIL
    PASS += bool(cond); FAIL += (not bool(cond))
    print(f"{'✅' if cond else '❌'} {desc}")

# ── 1. engine.py system prompt：触发句式指引存在（真名 search/type=conversation）──
with open(r'H:\HarvenAI\src\core\engine.py', 'r', encoding='utf-8') as f:
    eng_src = f.read()
for kw in ['对话检索触发句式', '是哪天的对话', '之前说的', '记录里有没有', '找之前的聊天',
           '必须先调用 search 工具且 type=conversation', '禁止把历史短语当成当前消息解读',
           '这张图里面有什么 是哪天的对话']:
    check(f'system prompt 含「{kw}」', kw in eng_src)
check('远窗目录消息含触发句式指引（真名）', '也必须先调 search（type=conversation）查历史' in eng_src)

# ── 2. 模型真实视图：常驻 FC 清单（get_fc_bundle，引擎实际注入的就是它）──
from src.core.builtin_tools import get_fc_bundle, get_tool_definitions, search_conversation
defs, catalog = get_fc_bundle()
by_name = {d['function']['name']: d['function']['description'] for d in defs}
check(f'search 已升常驻（常驻工具数={len(by_name)}）', 'search' in by_name)
sd = by_name.get('search', '')
for kw in ['对话历史触发句式', '是哪天的对话', 'type=conversation', '先搜对话记录，搜不到再考虑',
           '禁止跳过对话搜索直接改调']:
    check(f'search 常驻描述含「{kw}」', kw in sd)
check('search_images 常驻描述含护栏2', '护栏2（#1645）' in by_name.get('search_images', '')
      and '必须先调 search_conversation' in by_name.get('search_images', ''))

# ── 3. 真实库链路仍通（事故句可搜到）──
r = search_conversation('这张图里面有什么')
check(f'事故句经工具入口命中={len(r.get("results", []))}条(期望≥1)', r.get('success') and len(r.get('results', [])) >= 1)
check('返回结构含 title/content 字段', all(('title' in x or 'content' in x) for x in r.get('results', [])))

# ── 4. 统一入口 search(type=conversation) 真实可调 ──
from src.core.builtin_tools import search_tool
r2 = search_tool(type='conversation', query='卤肉')
check(f'search(type=conversation) 命中={len(r2.get("results", []))}条(期望≥1)', r2.get('success') and len(r2.get('results', [])) >= 1)

# ── 5. #1645c 会话去重 + 自引用污染屏蔽（真实库）──
# ★ 注意用 limit=10（与 search 工具真实行为一致）：连测多轮时测试会话占坑多，
#   limit=5 会把真目标挤出台面（2026-12-03 21:18 实锤），limit=10 才是工具实态
import datetime as _dtm
from src.core.memory import search_history
r3 = search_history('这张图里面有什么', limit=10)
cids = [x.get('conversation_id') for x in r3]
check(f'事故句命中={len(r3)}条', len(r3) >= 1)
check('会话去重（结果无重复会话）', len(cids) == len(set(cids)))
cutoff = (_dtm.datetime.now() - _dtm.timedelta(seconds=90)).strftime('%Y-%m-%d %H:%M:%S')
check('无≤90秒自引用消息（刚问的不算历史）', all((x.get('created_at') or '') < cutoff for x in r3))
check('真目标浮出（含「这张图里是什么」旧会话）', any('这张图里是什么' in (x.get('title') or '') for x in r3))

# ── 6. #1645e GLM 填参失误抢救（21:15 实锤：type 漏传、path='conversation'）──
r4 = search_tool(pattern='这张图里面有什么', path='conversation')
c4 = set(x.get('conversation_id') for x in r4.get('results', []))
check(f'path 误填抢救命中={len(r4.get("results", []))}条(期望≥5)', len(r4.get('results', [])) >= 5)
check('path 误填抢救结果是多会话', len(c4) >= 3)
r5 = search_tool(pattern='这张图', path='对话')
check('中文别名「对话」可识别', len(r5.get('results', [])) >= 1)
# 参数文档进真实 schema
sd2 = by_name  # 常驻清单
# 需要重新拿 defs 看 properties
from src.core.builtin_tools import get_fc_bundle as _gfb
_d2, _c2 = _gfb()
sd_full = next(d for d in _d2 if d['function']['name'] == 'search')
_p = sd_full['function']['parameters']['properties']
check('type 参数文档已进 schema（必填枚举说明）', '必填搜索域枚举' in _p['type']['description'])
check('type 已标必填', 'type' in sd_full['function']['parameters'].get('required', []))

print(f"\n结果: PASS={PASS} FAIL={FAIL}")
sys.exit(0 if FAIL == 0 else 1)
