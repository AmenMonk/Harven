# -*- coding: utf-8 -*-
"""
#1644 search_history 两级检索增强 单测（真实库只读）
①标题入搜 ②整句无果→2字滑窗分词兜底 ③match_in 标注
"""
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.path.insert(0, r'H:\HarvenAI')

from src.core.memory import search_history

PASS = FAIL = 0
def check(desc, cond):
    global PASS, FAIL
    PASS += bool(cond); FAIL += (not bool(cond))
    print(f"{'✅' if cond else '❌'} {desc}")

# ── 1. 本次事故句：改说法也能命中（旧版空手）──
r = search_history('这张图里面有什么', limit=5)
check(f'事故句「这张图里面有什么」命中={len(r)}条(期望≥1)', len(r) >= 1)
check('命中含标题「这张图里是什么」的旧对话', any('这张图' in (x.get('title') or '') for x in r))
check('match_in 已标注', all(x.get('match_in') for x in r))

# ── 2. 整句精确仍优先 ──
r2 = search_history('这张图里是什么', limit=5)
check(f'原话整句命中={len(r2)}条(期望≥1)', len(r2) >= 1)
check('整句命中标注来源（标题/内容/分词匹配均可）', all(x.get('match_in') in ('标题', '内容', '分词匹配') for x in r2))

# ── 3. 诚实空手（库里没有的不编造；单词撞车误报被阈值拦住）──
r3 = search_history('完全不存在的量子-topic-xyz', limit=5)
check(f'无关键词返回空={len(r3)}(期望0)', len(r3) == 0)

# ── 4. 空值/单字安全 ──
check('空串安全', search_history('') == [])
check('单字安全(滑窗不触发,整句LIKE)', isinstance(search_history('卤', limit=3), list))

# ── 5. 今天真实对话可搜（回归 #1641 场景）──
r5 = search_history('卤肉', limit=3)
check(f'「卤肉」命中={len(r5)}条(期望≥1)', len(r5) >= 1)

print(f"\n结果: PASS={PASS} FAIL={FAIL}")
sys.exit(0 if FAIL == 0 else 1)
