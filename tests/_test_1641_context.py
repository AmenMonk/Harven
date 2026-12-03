# -*- coding: utf-8 -*-
"""#1641 _build_context 两层结构最小单测（不启模型，绑假 self）"""
import sys, io, types
sys.path.insert(0, r'H:\HarvenAI')
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
from src.core.engine import ConversationEngine as Engine

fake = types.SimpleNamespace(history=[])
fn = Engine._build_context.__get__(fake)

def _mk(n, size=100):
    out = []
    for i in range(n):
        role = 'user' if i % 2 == 0 else 'assistant'
        out.append({'role': role, 'content': f'消息{i}：' + '内容' * size})
    return out

# 场景1：短会话（≤8条）原样返回
fake.history = _mk(6)
r1 = fn()
assert r1 == fake.history, '场景1失败'
print('场景1 短会话原样返回: PASS')

# 场景2：长会话（30条）→ 目录块1条 + 近窗8条，目录含用户/哈文标签
fake.history = _mk(30)
r2 = fn()
assert len(r2) == 9, f'场景2条数错: {len(r2)}'
blk = r2[0]['content']
assert blk.startswith('【更早对话目录】'), '目录块头缺失'
assert '用户:' in blk and '哈文:' in blk, '角色标签缺失'
assert 'type=conversation' in blk, '检索指引缺失'  # ★ #1645: 指引用真名 search(type=conversation)
assert r2[-1]['content'].startswith('消息29'), '近窗应保留最新'
assert any('消息0' in x['content'] for x in r2), '最旧目录应含消息0'
print('场景2 长会话两层结构: PASS  目录行数=', blk.count('\n'))

# 场景3：超长目录截断（200条 × 每40字 → 总长>6000 应截断）
fake.history = _mk(200, size=10)
r3 = fn()
blk3 = r3[0]['content']
lines = blk3.split('\n')
assert len(r3) == 9
total_chars = sum(len(l) for l in lines[2:])
assert total_chars <= 6600, f'目录区超上限: {total_chars}'
print(f'场景3 目录区截断: PASS  目录行数={len(lines)-2} 总字数={total_chars}')

# 场景4：thinking 消息不入目录（构造使其落在远窗）
fake.history = _mk(10) + [{'role': 'thinking', 'content': '思考过程' * 50}] + _mk(12)
r4 = fn()
blk4 = r4[0]['content']
assert '思考过程' not in blk4, 'thinking 混入目录'
print('场景4 thinking 排除: PASS')

# 场景5：空内容/极短消息安全（目录全空→不注入空目录块，近窗照常）
fake.history = [{'role': 'user', 'content': ''}, {'role': 'assistant', 'content': ' '}] * 6
r5 = fn()
assert len(r5) == 8, f'空目录时应只返回近窗: {len(r5)}'
assert not any('更早对话目录' in x.get('content', '') for x in r5), '空目录块被注入'
print('场景5 空消息安全: PASS')

# search_history 截断验证
from src.core.memory import search_history
r = search_history('冰箱', limit=2)
for it in r:
    assert len(it.get('content', '')) <= 520, 'search_history 未截断'
print(f'search_history 截断: PASS（命中{len(r)}条）')
print('\n=== 全部 6 场景 PASS ===')
