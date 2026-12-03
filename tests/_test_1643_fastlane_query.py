# -*- coding: utf-8 -*-
"""
#1643 纯聊天快车道结构性反转 单测
白名单命中后，句中含检索/查询动词 → 绝不判闲聊（必须走 FC）
"""
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.path.insert(0, r'H:\HarvenAI')

from src.core.engine import ConversationEngine

eng = ConversationEngine.__new__(ConversationEngine)
skip = eng._fc_pure_chat_skip

PASS = 0
FAIL = 0

def check(desc, text, expect, tag=''):
    global PASS, FAIL
    got = skip(text)
    ok = (got == expect)
    PASS += ok
    FAIL += (not ok)
    print(f"{'✅' if ok else '❌'} [{tag}] {desc}: skip={got} (期望{expect})")

# ── 1. 本次事故（19:31 日志实锤）：必须走 FC ──
check('事故原句', '管家最早的对话是什么找出来', False, '事故')
check('变体-最早一条', '最早的一条对话是什么', False, '事故')
check('变体-翻记录', '翻翻我们的对话历史，聊过什么', False, '事故')

# ── 2. 历史前科回归（#1316 咖啡机 / #1497 邮箱）──
check('咖啡机事故', '这个咖啡机是什么牌子 给它加标注', False, '#1316')
check('邮箱事故', '邮箱最新收到的邮件是什么', False, '#1497')

# ── 3. 检索动词矩阵（白名单句 + 动词 → 一律走 FC）──
for verb_case in ['对话记录有多少条', '列出所有成员', '台账里哪些快过期',
                  '统计一下这个月的账单记录', '把明细列一下']:
    check(f'检索动词:{verb_case[:12]}', verb_case, False, '矩阵')

# ── 4. 快车道保真（纯介绍/闲聊仍走快车道，省时能力不丢）──
check('量子力学介绍', '量子力学是什么', True, '保真')
check('介绍你自己', '介绍一下你自己', True, '保真')
check('为什么天是蓝的', '为什么天是蓝的', True, '保真')
check('讲个故事', '给我讲个笑话', True, '保真')
check('问候', '你好', True, '保真')
check('角色扮演', '假设你是一个诗人', True, '保真')

# ── 5. 空值/超长安全 ──
check('空串', '', False, '边界')
check('超长120+', '是什么' * 61, False, '边界')

print(f"\n结果: PASS={PASS} FAIL={FAIL}")
sys.exit(0 if FAIL == 0 else 1)
