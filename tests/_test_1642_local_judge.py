# -*- coding: utf-8 -*-
"""#1642 is_local_model 前缀收敛 + set_current_model 守卫单测（隔离真实配置）"""
import sys, io, types
sys.path.insert(0, r'H:\HarvenAI')
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

from src.core.multi_model_manager import is_local_model, MultiModelManager

# ── 1. is_local_model 判定矩阵 ──
cases = [
    (None, True), ('', True), ('ollama', True), ('harveneye', True),
    ('ollama:qwen2.5:7b', True),      # ★ 本次事故模型：带前缀必须判本地
    ('ollama:qwen3-vl:4b-instruct', True),
    ('local:qwen2.5:14b', True), ('chain:深度思考组合', True),
    ('zhipu', False), ('deepseek', False), ('ollama_fake', False),  # 前缀必须精确
]
for pid, want in cases:
    got = is_local_model(pid)
    assert got == want, f'is_local_model({pid!r}) = {got}, 期望 {want}'
print(f'1. is_local_model {len(cases)} 判定: PASS')

# ── 2. set_current_model 带前缀ID走本地分支（隔离真实配置与显存换班）──
import src.utils.config as cfg_mod
_saved_cfg = {}
class _FakeCfg(dict):
    def save(self): _saved_cfg.update(self)
cfg_mod.get_config = lambda: _FakeCfg({'current_model_by_mode': {}})

import src.core.local_model_swap as swap_mod
swap_calls = []
swap_mod.swap_in_async = lambda name, reason='': swap_calls.append((name, reason))

mmm = object.__new__(MultiModelManager)   # 绕过 __init__，不读真实 json
mmm.config = {'models': {}}
mmm.current_model = ''
mmm._save_config = lambda: None
mmm._get_all_providers = lambda: {'zhipu': {'name': '智谱', 'needs_key': True}}

r = mmm.set_current_model('ollama:qwen2.5:7b')
assert r.get('success') is True, f'带前缀切换应成功: {r}'
assert mmm.current_model == 'ollama:qwen2.5:7b'
assert _saved_cfg.get('last_query_mode') == 'local', '应记 local 模式'
assert _saved_cfg.get('current_model_by_mode', {}).get('local') == 'ollama:qwen2.5:7b', '应入 local 槽'
assert 'cloud' not in _saved_cfg.get('current_model_by_mode', {}), '本地模型严禁入外脑槽'
assert swap_calls and swap_calls[0][0] == 'qwen2.5:7b', f'预载应剥前缀取裸名: {swap_calls}'
print('2. set_current_model 带前缀→本地槽+预载裸名: PASS')

# ── 3. 未知 provider 返回失败（不再静默）──
r3 = mmm.set_current_model('unknown_xxx')
assert r3.get('success') is False, f'未知provider应失败: {r3}'
print('3. 未知 provider 返回 success:False: PASS')

# ── 4. 裸 'ollama' 仍走原路径（回归）──
_saved_cfg.clear(); swap_calls.clear()
cfg_mod.get_config = lambda: _FakeCfg({'default_model': 'qwen3:8b', 'current_model_by_mode': {}})
r4 = mmm.set_current_model('ollama')
assert r4.get('success') is True
assert swap_calls and swap_calls[0][0] == 'qwen3:8b', f"裸ollama预载应取default_model: {swap_calls}"
print('4. 裸 ollama 回归（default_model 预载）: PASS')

print('\n=== #1642 全部 PASS ===')
