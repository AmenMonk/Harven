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

# ── 2. 模型真实视图：FC 注入清单（get_tool_definitions）──
from src.core.builtin_tools import get_tool_definitions, search_conversation
defs = get_tool_definitions()
by_name = {d['function']['name']: d['function']['description'] for d in defs}
check('search 在 FC 注入清单', 'search' in by_name)
check('search_conversation 是别名（不在注入清单，符合现状）', 'search_conversation' not in by_name)
sd = by_name.get('search', '')
for kw in ['对话历史触发句式', '是哪天的对话', 'type=conversation', '先搜对话记录，搜不到再考虑',
           '禁止跳过对话搜索直接改调']:
    check(f'search 注入描述含「{kw}」', kw in sd)
check('search_images 注入描述含护栏2', '护栏2（#1645）' in by_name.get('search_images', '')
      and '必须先调 search_conversation' in by_name.get('search_images', ''))

# ── 3. 真实库链路仍通（事故句可搜到）──
r = search_conversation('这张图里面有什么')
check(f'事故句经工具入口命中={len(r.get("results", []))}条(期望≥1)', r.get('success') and len(r.get('results', [])) >= 1)
check('返回结构含 title/content 字段', all(('title' in x or 'content' in x) for x in r.get('results', [])))

# ── 4. 统一入口 search(type=conversation) 真实可调 ──
from src.core.builtin_tools import search_tool
r2 = search_tool(type='conversation', query='卤肉')
check(f'search(type=conversation) 命中={len(r2.get("results", []))}条(期望≥1)', r2.get('success') and len(r2.get('results', [])) >= 1)

print(f"\n结果: PASS={PASS} FAIL={FAIL}")
sys.exit(0 if FAIL == 0 else 1)
