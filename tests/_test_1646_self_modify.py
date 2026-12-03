# -*- coding: utf-8 -*-
"""
#1646 哈文改哈文 self_modify 单测（真实项目环境，测试产物自建自清）
①白名单/禁区矩阵 ②classify_reply 关键词 ③plan→approve 全流程（写/替换/删）
④坏语法自动回滚 ⑤防绕过（未同意不可执行）
"""
import sys, io, json, shutil
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.path.insert(0, r'H:\HarvenAI')

from src.core import self_modify as sm

PASS = FAIL = 0
def check(desc, cond):
    global PASS, FAIL
    PASS += bool(cond); FAIL += (not bool(cond))
    print(f"{'✅' if cond else '❌'} {desc}")

TEST_SKILL_DIR = sm.PROJECT_ROOT / 'data' / 'skills' / '_selfmod_test'

# ── 0. 清场 ──
if sm.PENDING_FILE.exists():
    sm.PENDING_FILE.unlink()
if TEST_SKILL_DIR.exists():
    shutil.rmtree(TEST_SKILL_DIR, ignore_errors=True)

# ── 1. 白名单/禁区矩阵 ──
ok, _ = sm._check_path('data/skills/写字练习/SKILL.md');   check('白名单 data/skills 放行', ok)
ok, _ = sm._check_path('data/chains/冰箱.yaml');           check('白名单 data/chains 放行', ok)
ok, _ = sm._check_path('src/core/engine.py');              check('src 放行（报备制）', ok)
ok, why = sm._check_path('config.yaml');                   check('config.yaml 死拒', not ok and 'config' in why)
ok, _ = sm._check_path('data/skills/子目录/config.yaml');  check('任意层级 config.yaml 死拒', not ok)
ok, _ = sm._check_path('data/sqlite/lingzhi.db');          check('数据库死拒', not ok)
ok, _ = sm._check_path('../outside/evil.py');              check('../ 越界拒绝', not sm._norm_rel('../outside/evil.py'))
ok, _ = sm._check_path('C:/Windows/system32/evil.py');     check('绝对路径外部拒绝', not sm._norm_rel('C:/Windows/system32/evil.py'))
ok, _ = sm._check_path('启动或重启哈文.bat');              check('bat 死拒', not ok)
ok, _ = sm._check_path('static/spa/index.html');           check('SPA 禁区死拒（需 vite build 走正规流程）', not ok)
ok, _ = sm._check_path('web_app.py');                      check('根目录散件不在白名单', not ok)

# ── 2. 关键词分类 ──
check('「同意」→ approve', sm.classify_reply('同意') == 'approve')
check('「就按这个改！」→ approve', sm.classify_reply('就按这个改！') == 'approve')
check('「取消」→ cancel', sm.classify_reply('取消') == 'cancel')
check('「先不改」→ cancel', sm.classify_reply('先不改') == 'cancel')
check('「我同意你的观点，但是…」不误触发（超长不匹配）', sm.classify_reply('我同意你的观点，但是还有一个问题想聊聊') is None)
check('空/None 安全', sm.classify_reply('') is None and sm.classify_reply(None) is None)

# ── 3. plan→approve 全流程 ──
# 3a write 新建技能文件
r = sm.make_plan(changes=[
    {'path': 'data/skills/_selfmod_test/SKILL.md', 'op': 'write',
     'content': '# 测试技能\n这是 self_modify 测试产物', 'reason': '单测'},
    {'path': 'data/skills/_selfmod_test/scripts/main.py', 'op': 'write',
     'content': 'def main():\n    return "ok"\n', 'reason': '单测'},
], note='全流程测试')
check('plan 生成成功', r.get('success'))
check('清单含 2 个文件', '2 个文件' in r.get('summary', ''))
check('has_pending=True', sm.has_pending())
# 3b 防绕过：pending 存在时再 plan 被拒
r2 = sm.make_plan(changes=[{'path': 'data/skills/_selfmod_test/SKILL.md', 'op': 'write', 'content': 'x'}])
check('pending 未处理时不收新清单', not r2.get('success'))
# 3c 同意执行
r3 = sm.approve()
check('approve 成功', r3.get('success'))
check('文件真落盘', (TEST_SKILL_DIR / 'SKILL.md').exists() and (TEST_SKILL_DIR / 'scripts' / 'main.py').exists())
check('pending 清空', not sm.has_pending())

# ── 4. replace 流程 ──
r4 = sm.make_plan(changes=[{'path': 'data/skills/_selfmod_test/SKILL.md', 'op': 'replace',
                            'find': '这是 self_modify 测试产物', 'content': '这是替换后的内容'}])
check('replace plan 生成', r4.get('success'))
r5 = sm.approve()
check('replace 执行成功', r5.get('success'))
check('替换真生效', '替换后的内容' in (TEST_SKILL_DIR / 'SKILL.md').read_text(encoding='utf-8'))
check('改前备份已生成（replace 有原文件才备份）', (sm.BACKUP_DIR / r4.get('plan_id', '_')).exists())

# ── 5. 坏语法自动回滚 ──
GOOD = (TEST_SKILL_DIR / 'scripts' / 'main.py').read_text(encoding='utf-8')
r6 = sm.make_plan(changes=[{'path': 'data/skills/_selfmod_test/scripts/main.py', 'op': 'write',
                            'content': 'def broken(:\n    syntax error here', 'reason': '故意写坏'}])
r7 = sm.approve()
check('坏语法执行失败', not r7.get('success'))
check('自动回滚声明', '回滚' in (r7.get('report') or ''))
check('文件恢复原样', (TEST_SKILL_DIR / 'scripts' / 'main.py').read_text(encoding='utf-8') == GOOD)
check('回滚后 pending 清空', not sm.has_pending())

# ── 6. delete 流程 + 取消 ──
r8 = sm.make_plan(changes=[{'path': 'data/skills/_selfmod_test/SKILL.md', 'op': 'delete'}])
check('delete plan 生成', r8.get('success'))
check('「取消」清 pending 不删文件', sm.cancel().get('success') and (TEST_SKILL_DIR / 'SKILL.md').exists() and not sm.has_pending())
r9 = sm.make_plan(changes=[{'path': 'data/skills/_selfmod_test/SKILL.md', 'op': 'delete'}])
sm.approve()
check('delete 执行真删', not (TEST_SKILL_DIR / 'SKILL.md').exists())

# ── 7. 历史留痕 ──
hist = sm.HISTORY_FILE.read_text(encoding='utf-8').strip().splitlines()
check(f'历史留痕≥4条（实际{len(hist)}）', len(hist) >= 4)
check('历史含 rolled_back 状态', any('rolled_back' in h for h in hist))

# ── 8. 清场 ──
shutil.rmtree(TEST_SKILL_DIR, ignore_errors=True)
shutil.rmtree(sm.BACKUP_DIR, ignore_errors=True)
sm.HISTORY_FILE.unlink(missing_ok=True)
if sm.PENDING_FILE.exists():
    sm.PENDING_FILE.unlink()

print(f"\n结果: PASS={PASS} FAIL={FAIL}")
sys.exit(0 if FAIL == 0 else 1)
