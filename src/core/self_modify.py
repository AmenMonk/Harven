# -*- coding: utf-8 -*-
"""
#1646 哈文改哈文（self_modify）核心模块（2026-12-03 A+A+A 定版）

老谭拍板的三护栏：
  ①范围白名单：data/skills/**、data/chains/** 随便改（低风险高频）；src/** 放行但逐次报备；
    config.yaml / 数据库 / 模型 / 启动脚本 / SPA 等禁区死拒（config.yaml 双副本互踩铁律 #17：改配置必走接口）
  ②安全链路：改前文件级备份（不依赖 git，安装包用户没有 git）→ 应用改动 → py_compile/yaml/json
    编译验证 → 任一失败全量自动回滚 → 汇报 before/after
  ③审批确认制：改动清单先落 pending，用户回「同意」才执行、回「取消」作废——
    引擎 send() 前置拦截，只在确有 pending 时触发（避免正常聊天说「同意」误伤）

存储：data/self_modify/（pending.json + history.jsonl + backups/<plan_id>/）
"""
import json
import os
import re
import shutil
import uuid
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
STORE_DIR = PROJECT_ROOT / 'data' / 'self_modify'
PENDING_FILE = STORE_DIR / 'pending.json'
HISTORY_FILE = STORE_DIR / 'history.jsonl'
BACKUP_DIR = STORE_DIR / 'backups'

# ── 护栏① 白名单 ──
# 直接放行区（相对路径前缀）
ALLOW_PREFIXES = ('data/skills/', 'data/chains/', 'src/')
# 绝对禁区（命中即拒，报备也不行——#17 铁律：config.yaml 改配置必走接口，勿直改磁盘）
FORBIDDEN_NAMES = ('config.yaml', 'config.yml')          # 按文件名拦（任意层级）
FORBIDDEN_PARTS = ('.git', '.venv', 'venv', 'node_modules',
                   '__pycache__', 'data/sqlite', 'data/models', 'data/downloads',
                   'data/media', 'static/spa', 'data/self_modify')   # 按路径段拦
FORBIDDEN_EXTS = ('.bat', '.exe', '.ps1', '.db', '.pyc', '.sqlite', '.gguf')
MAX_FILE_BYTES = 200 * 1024      # 单文件 200KB 上限
MAX_FILES_PER_PLAN = 10          # 单清单最多 10 个文件
VALID_OPS = ('write', 'replace', 'delete')

# ── 护栏③ 审批关键词（仅在确有 pending 时才被引擎查询）──
_APPROVE_RE = re.compile(r'^(同意|同意执行|批准|批准执行|就按这个改|可以改|改吧|执行吧|ok同意)[!！。~ ～\s]*$', re.IGNORECASE)
_CANCEL_RE = re.compile(r'^(取消|先不改|不同意|不改了|放弃|算了)[!！。~ ～\s]*$')


def classify_reply(text):
    """对用户回复分类：approve / cancel / None（引擎仅在 has_pending() 时调用本函数）"""
    t = (text or '').strip()
    if not t or len(t) > 20:
        return None
    if _APPROVE_RE.match(t):
        return 'approve'
    if _CANCEL_RE.match(t):
        return 'cancel'
    return None


def _norm_rel(path_str):
    """归一化为项目内相对路径（正斜杠、去 ./ 前缀）；越界/绝对路径外返回 None"""
    p = (path_str or '').strip().replace('\\', '/')
    if not p:
        return None
    p = re.sub(r'^\./', '', p)
    cand = PROJECT_ROOT / p
    try:
        cand.resolve()
        rel = cand.resolve().relative_to(PROJECT_ROOT.resolve())
    except Exception:
        return None
    return str(rel).replace('\\', '/')


def _check_path(rel):
    """白名单校验。返回 (ok, 理由)"""
    low = rel.lower()
    name = Path(rel).name.lower()
    if name in FORBIDDEN_NAMES:
        return False, '禁区：config 配置文件（改配置必走哈文设置接口，直改磁盘会被双副本互踩）'
    for part in FORBIDDEN_PARTS:
        if f'/{part}/' in f'/{low}/' or low == part or low.startswith(part + '/'):
            return False, f'禁区：{part}（不提供改动通道）'
    if Path(rel).suffix.lower() in FORBIDDEN_EXTS:
        return False, f'禁改文件类型：{Path(rel).suffix}'
    if not any(low.startswith(pre) for pre in ALLOW_PREFIXES):
        return False, ('不在白名单（只放开 data/skills/、data/chains/、src/；'
                       'config/数据库/模型/启动脚本等禁区不可改）')
    return True, ''


def has_pending():
    try:
        return PENDING_FILE.exists() and bool(json.loads(PENDING_FILE.read_text(encoding='utf-8')))
    except Exception:
        return False


def get_pending():
    try:
        return json.loads(PENDING_FILE.read_text(encoding='utf-8'))
    except Exception:
        return None


def _write_pending(plan):
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    PENDING_FILE.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding='utf-8')


def _append_history(entry):
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    with open(HISTORY_FILE, 'a', encoding='utf-8') as f:
        f.write(json.dumps(entry, ensure_ascii=False) + '\n')


def make_plan(changes=None, note=''):
    """护栏③第一步：生成改动清单（pending），等用户同意。返回给模型转述的摘要 dict。"""
    try:
        if has_pending():
            old = get_pending()
            return {'success': False,
                    'error': f'已有一份待确认的改动清单（{old.get("created_at", "")}），'
                             f'请先回复「同意」或「取消」处理它，再提交新的'}
        if not isinstance(changes, list) or not changes:
            return {'success': False, 'error': 'changes 必须是非空数组'}
        if len(changes) > MAX_FILES_PER_PLAN:
            return {'success': False, 'error': f'单清单最多 {MAX_FILES_PER_PLAN} 个文件'}
        checked = []
        for ch in changes:
            if not isinstance(ch, dict):
                return {'success': False, 'error': 'changes 元素必须是对象'}
            op = (ch.get('op') or '').strip()
            if op not in VALID_OPS:
                return {'success': False, 'error': f'op 只支持 {"、".join(VALID_OPS)}，收到：{op}'}
            rel = _norm_rel(ch.get('path') or '')
            if not rel:
                return {'success': False, 'error': f'路径无效或越出项目根：{ch.get("path")}'}
            ok, why = _check_path(rel)
            if not ok:
                return {'success': False, 'error': f'{rel}：{why}'}
            content = ch.get('content') or ''
            if op in ('write', 'replace') and len(content.encode('utf-8')) > MAX_FILE_BYTES:
                return {'success': False, 'error': f'{rel}：内容超 {MAX_FILE_BYTES // 1024}KB 上限'}
            if op == 'replace':
                find = ch.get('find') or ''
                if not find:
                    return {'success': False, 'error': f'{rel}：replace 操作必须给 find 原文'}
                if find not in content and not (PROJECT_ROOT / rel).exists():
                    return {'success': False, 'error': f'{rel}：replace 但文件不存在且 content 里也没有 find 原文'}
            checked.append({'path': rel, 'op': op, 'content': content,
                            'find': ch.get('find') or '', 'reason': (ch.get('reason') or '')[:200]})
        plan = {
            'plan_id': uuid.uuid4().hex[:8],
            'created_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'note': (note or '')[:300],
            'src_changes': any(c['path'].startswith('src/') for c in checked),
            'changes': checked,
            'status': 'pending',
        }
        _write_pending(plan)
        lines = [f"· [{c['op']}] {c['path']}" + (f"（{c['reason']}）" if c['reason'] else '')
                 for c in checked]
        return {
            'success': True,
            'plan_id': plan['plan_id'],
            'src_changes': plan['src_changes'],
            'summary': f'改动清单 #{plan["plan_id"]}（{len(checked)} 个文件）：\n' + '\n'.join(lines),
            'next': '已生成待确认清单。请把清单转述给用户，等用户回复「同意」执行、「取消」作废；'
                    '用户同意前不许自行执行或声称已改好。',
        }
    except Exception as e:
        return {'success': False, 'error': f'生成清单失败: {e}'}


def cancel():
    """用户取消 → 清掉 pending，留痕历史"""
    plan = get_pending()
    if not plan:
        return {'success': False, 'report': '当前没有待确认的改动清单。'}
    plan['status'] = 'cancelled'
    plan['closed_at'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    _append_history({k: plan.get(k) for k in ('plan_id', 'created_at', 'closed_at', 'status', 'note', 'src_changes')})
    try:
        PENDING_FILE.unlink()
    except FileNotFoundError:
        pass
    return {'success': True, 'report':
            f'🚫 改动清单 #{plan["plan_id"]} 已取消作废，未动任何文件。'}


def _validate_file(rel):
    """护栏② 编译/格式验证。返回 (ok, 错误信息)"""
    p = PROJECT_ROOT / rel
    # ★ #1646（单测实锤）：delete 后文件不存在 = 合法终态，直接通过
    #   （此前 stat 抛 FileNotFoundError 被当成验证失败 → 触发回滚把删掉的文件又恢复回来）
    if not p.exists():
        return True, ''
    suffix = p.suffix.lower()
    try:
        if suffix == '.py':
            import py_compile
            py_compile.compile(str(p), doraise=True)
        elif suffix in ('.yaml', '.yml'):
            import yaml
            yaml.safe_load(p.read_text(encoding='utf-8'))
        elif suffix == '.json':
            json.loads(p.read_text(encoding='utf-8'))
        elif suffix in ('.md', '.txt', ''):
            if p.stat().st_size == 0:
                return False, '文件为空'
        return True, ''
    except Exception as e:
        return False, f'{type(e).__name__}: {e}'


def _backup_file(rel, plan_id):
    """改前备份（文件级，不依赖 git）。返回备份路径或 None（原文件本就不存在）"""
    src = PROJECT_ROOT / rel
    if not src.exists():
        return None
    bdir = BACKUP_DIR / plan_id
    bdir.mkdir(parents=True, exist_ok=True)
    dst = bdir / rel.replace('/', '__')
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return dst


def _rollback(applied, plan_id):
    """全量回滚：applied = [(rel, 原内容 or None)]，None 表示原文件不存在应删除"""
    restored = []
    for rel, old in applied:
        p = PROJECT_ROOT / rel
        try:
            if old is None:
                if p.exists():
                    p.unlink()
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(old, encoding='utf-8')
            restored.append(rel)
        except Exception:
            restored.append(f'{rel}（回滚失败，手工备份在 {BACKUP_DIR / plan_id}）')
    return restored


def approve():
    """护栏③第二步：用户同意 → 备份→应用→验证→失败自动回滚→汇报"""
    plan = get_pending()
    if not plan:
        return {'success': False, 'report': '当前没有待确认的改动清单。'}
    plan_id = plan['plan_id']
    applied = []       # [(rel, 原内容 or None)] 用于回滚
    results = []
    try:
        for ch in plan['changes']:
            rel, op = ch['path'], ch['op']
            p = PROJECT_ROOT / rel
            before_size = p.stat().st_size if p.exists() else 0
            old = p.read_text(encoding='utf-8') if p.exists() else None
            _backup_file(rel, plan_id)
            if op == 'write':
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(ch['content'], encoding='utf-8')
            elif op == 'replace':
                if old is None:
                    raise FileNotFoundError(f'{rel} 不存在，无法 replace')
                if ch['find'] not in old:
                    raise ValueError(f'{rel} 里找不到 find 原文（可能已被改过）')
                p.write_text(old.replace(ch['find'], ch['content']), encoding='utf-8')
            elif op == 'delete':
                if p.exists():
                    p.unlink()
            applied.append((rel, old))
            ok, verr = _validate_file(rel)
            after_size = p.stat().st_size if p.exists() else 0
            results.append({'path': rel, 'op': op, 'ok': ok, 'verify': verr or '通过',
                            'before': before_size, 'after': after_size})
            if not ok:
                raise RuntimeError(f'{rel} 验证失败：{verr}')
        # 全部通过
        plan['status'] = 'done'
        plan['closed_at'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        plan['results'] = results
        _append_history({k: plan.get(k) for k in
                         ('plan_id', 'created_at', 'closed_at', 'status', 'note', 'src_changes', 'results')})
        try:
            PENDING_FILE.unlink()
        except FileNotFoundError:
            pass
        lines = [f"✅ [{r['op']}] {r['path']}（{r['before']}→{r['after']} 字节，验证{r['verify']}）"
                 for r in results]
        report = (f"🔧 哈文改哈文完成（清单 #{plan_id}）：\n" + '\n'.join(lines) +
                  "\n💡 涉及 src/ 或配置的改动需重启哈文才生效；备份留在 data/self_modify/backups/ 可随时回退。")
        return {'success': True, 'report': report, 'results': results}
    except Exception as e:
        restored = _rollback(applied, plan_id)
        plan['status'] = 'rolled_back'
        plan['closed_at'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        plan['error'] = str(e)[:300]
        _append_history({k: plan.get(k) for k in
                         ('plan_id', 'created_at', 'closed_at', 'status', 'note', 'src_changes', 'error')})
        try:
            PENDING_FILE.unlink()
        except FileNotFoundError:
            pass
        return {'success': False, 'rolled_back': restored,
                'report': (f"⚠️ 改动执行到「{getattr(e, 'args', [''])[0] if e.args else e}」时失败，"
                           f"已自动回滚 {len(restored)} 个文件，一切恢复原样：\n" +
                           '\n'.join(f'↩️ {r}' for r in restored) +
                           f'\n完整备份在 data/self_modify/backups/{plan_id}/')}
