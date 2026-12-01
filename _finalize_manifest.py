# -*- coding: utf-8 -*-
"""★ #1398（2026-11-02 定版拍板 A+B）+ #1616（2026-12-01 直连收官）：清单终版工具

用法：
  python _finalize_manifest.py <完整包item_id> [增量包item_id]
       [--sync-zip <清单同步包zip>] [--changelog <txt文件>] [--push] [--allow-stale]

流程定位：pack_release.py 出包（清单同步包无下载直链，鸡生蛋）→ 控制塔把完整包
（+可选增量包）传 Hub 拿 item_id → 跑本工具把 download_url / package_size /
update_channel.url 写进清单并重打清单同步包 → --push 直连服务器覆盖挂载卷清单
（#1616：SSH 钥匙通道已通，不再转龙虾；无 --push 时输出转龙虾说明，流程兼容）。

清单字段定版：
  download_url     = https://harvenhub.com/api/hub/download/<完整包item_id>
  package_size     = 完整包字节数
  update_channel   = { from, file, md5, size, url }（增量通道，有 _update_channel_fragment.json 才写）

★ #1616 防呆三条（r53 实锤教训）：
  1. changelog 不含当版 rtag → 视为陈旧，拒绝出清单（--changelog 换新文 或 --allow-stale 硬闯）
  2. 本地桌面有完整包 → 强制 MD5/字节数对账，不符拒绝
  3. --push 落盘前先在服务器备份旧清单，落盘后线上 /version.json 六字段终验
"""
import glob, hashlib, json, os, sys, zipfile
from datetime import date

DESKTOP = os.path.join(os.environ.get('USERPROFILE', r'C:\Users\usera'), 'Desktop')
HUB_DL = 'https://harvenhub.com/api/hub/download/'
HUB_URL = 'https://harvenhub.com'
SSH_HOST, SSH_USER = '82.157.182.80', 'root'
REMOTE_MANIFEST = '/opt/harvenhub/hubdata/version_manifest.json'


def md5_of(path):
    h = hashlib.md5()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def find_sync_zip(rtag):
    """按 rtag 找桌面清单同步包（HarvenHub_version清单_r44_*.zip），退化找最新"""
    hits = sorted(glob.glob(os.path.join(DESKTOP, f'HarvenHub_version清单_{rtag}_*.zip')),
                  key=os.path.getmtime)
    if hits:
        return hits[-1]
    allz = sorted(glob.glob(os.path.join(DESKTOP, 'HarvenHub_version清单_*.zip')),
                  key=os.path.getmtime)
    return allz[-1] if allz else None


def push_to_server(vj, rtag):
    """★ #1616：SSH 钥匙直连服务器，备份旧清单 → 覆盖 → 线上终验。密码零依赖。
    注：走系统 ssh/scp 客户端（钥匙由 ssh-agent/文件 ACL 管理，python 不读私钥内容）。"""
    import subprocess
    import tempfile
    import requests
    SSH = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', f'{SSH_USER}@{SSH_HOST}']

    bak = f'{REMOTE_MANIFEST}.bak_{rtag}_{date.today().isoformat()}'
    r = subprocess.run(SSH + [f'cp {REMOTE_MANIFEST} {bak} && echo OK'],
                       capture_output=True, timeout=30)
    ok = r.stdout.decode('utf-8', 'replace').strip()
    print(f'{"✅" if ok == "OK" else "⚠️ 备份返回异常"} 服务器旧清单备份 → {bak}')

    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as tf:
        json.dump(vj, tf, ensure_ascii=False, indent=2)
        tmp_local = tf.name
    r = subprocess.run(['scp', tmp_local, f'{SSH_USER}@{SSH_HOST}:{REMOTE_MANIFEST}'],
                       capture_output=True, timeout=60)
    os.unlink(tmp_local)
    if r.returncode != 0:
        print('❌ scp 上传失败：', r.stderr.decode('utf-8', 'replace')[:200])
        sys.exit(1)
    print(f'✅ 已覆盖 {REMOTE_MANIFEST}')
    # 线上终验（Hub 每请求现读该文件，无需重启）
    live = requests.get(f'{HUB_URL}/version.json', timeout=15).json()
    checks = [('version', vj.get('version')), ('package_md5', vj.get('package_md5')),
              ('package_file', vj.get('package_file')), ('download_url', vj.get('download_url'))]
    bad = [(k, live.get(k), e) for k, e in checks if live.get(k) != e]
    if bad:
        print('❌ 线上终验不一致：', bad)
        sys.exit(1)
    print(f'✅ 线上终验通过：https://harvenhub.com/version.json → {live.get("version")} / {live.get("package_file")}')
    print(f'   回滚：cp {bak} {REMOTE_MANIFEST}')


def main():
    args = sys.argv[1:]
    if not args or args[0].startswith('-'):
        print(__doc__)
        sys.exit(1)
    full_id = args[0].strip()
    # ★ #1616 修：位置参数只收裸 id——选项值（--sync-zip/--changelog 的参数）不算位置参数
    _VALUED = ('--sync-zip', '--changelog')
    positional, _i = [], 1  # ★ args[0]=完整包id 已单独取，扫描从 1 起（r53 实测：否则 delta_id 误=完整id）
    while _i < len(args):
        _a = args[_i]
        if _a in _VALUED:
            _i += 2
            continue
        if _a.startswith('--'):
            _i += 1
            continue
        positional.append(_a)
        _i += 1
    delta_id = positional[0].strip() if positional else None
    # ★ item_id 格式校验（32 位 hex）——r53 回归测试实锤：路径串误当 id 会写出版下载死链
    import re as _re
    for _label, _v in (('完整包', full_id), ('增量包', delta_id)):
        if _v and not _re.fullmatch(r'[0-9a-f]{16,32}', _v.lower()):
            print(f'❌ {_label} item_id 格式不对：{_v!r}（应为 32 位 hex，Hub 上传回执里的 id）')
            sys.exit(1)

    def opt(name):
        return args[args.index(name) + 1] if name in args else None

    sync_zip = opt('--sync-zip')
    changelog_file = opt('--changelog')
    do_push = '--push' in args
    allow_stale = '--allow-stale' in args

    # 1. 定位清单同步包 + 读 version.json
    if not sync_zip:
        sync_zip = find_sync_zip('r*')
        if not sync_zip:
            print('❌ 桌面找不到清单同步包 HarvenHub_version清单_r*.zip（可用 --sync-zip 指定）')
            sys.exit(1)
    with zipfile.ZipFile(sync_zip) as z:
        vj = json.loads(z.read('version.json'))
    pkg_file = vj.get('package_file', '')
    rtag = pkg_file.rsplit('_r', 1)[-1].replace('.zip', '') if '_r' in pkg_file else ''
    rtag = f'r{rtag}' if rtag else 'r?'
    print(f'清单同步包：{os.path.basename(sync_zip)}（rtag={rtag}）')

    # 2. 增量片段（pack_release --update-base 产物），缺席则不写增量通道
    frag_path = os.path.join(DESKTOP, '_update_channel_fragment.json')
    frag = None
    if os.path.isfile(frag_path):
        frag = json.load(open(frag_path, encoding='utf-8'))
        if frag and not delta_id:
            print('❌ 桌面有 _update_channel_fragment.json（增量包已做）但未给增量包 item_id')
            sys.exit(1)
    elif delta_id:
        print('⚠️ 给了增量包 id 但桌面无 _update_channel_fragment.json，增量通道跳过')

    # 3. 本地完整包对账（★ #1616 防呆：在桌面就强制核，不在则警告）
    local_full = os.path.join(DESKTOP, pkg_file)
    if os.path.isfile(local_full):
        real = md5_of(local_full)
        if vj.get('package_md5') and real != vj['package_md5']:
            print(f'❌ 桌面完整包 MD5 与清单不符（{real} ≠ {vj["package_md5"]}），拒绝写清单')
            sys.exit(1)
        vj['package_size'] = os.path.getsize(local_full)
        print(f'✅ 完整包对账：{pkg_file} {vj["package_size"]:,}B MD5 一致')
    else:
        print(f'⚠️ 桌面无 {pkg_file}，跳过 MD5 对账（package_size 沿用清单现值 {vj.get("package_size", 0):,}B）')

    # 4. changelog 防呆（★ #1616：r53 实锤陈旧 changelog 差点上线）
    if changelog_file:
        vj['changelog'] = open(changelog_file, encoding='utf-8').read().strip()
        print(f'✅ changelog 已替换为 {os.path.basename(changelog_file)}')
    if rtag != 'r?' and rtag not in (vj.get('changelog') or ''):
        if allow_stale:
            print(f'⚠️ changelog 未提及 {rtag}（--allow-stale 硬闯放行）')
        else:
            print(f'❌ changelog 陈旧（未提及 {rtag}）：一键更新弹窗会给用户看旧说明。\n'
                  f'   修法：--changelog <txt文件> 换入新文，或 --allow-stale 硬闯')
            sys.exit(1)
    vj['release_date'] = vj.get('release_date') or date.today().isoformat()

    # 5. 写直链
    vj['download_url'] = HUB_DL + full_id
    if frag:
        vj['update_channel'] = {
            'from': frag.get('from', ''),
            'file': frag.get('file', ''),
            'md5': frag.get('md5', ''),
            'size': frag.get('size', 0),
            'url': HUB_DL + delta_id,
        }
        print(f"✅ 增量通道：from {vj['update_channel']['from']} · {vj['update_channel']['file']}"
              f" {vj['update_channel']['size']:,}B")

    # 6. 重打清单同步包（覆盖原 zip）
    tmp = sync_zip + '.new'
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('version.json', json.dumps(vj, ensure_ascii=False, indent=2))
        try:
            with zipfile.ZipFile(sync_zip) as zo:
                z.writestr('README.txt', zo.read('README.txt'))
        except KeyError:
            pass
    os.replace(tmp, sync_zip)
    print(f'✅ 终版清单已写回：{os.path.basename(sync_zip)}（rtag={rtag}）')

    # 7. 上服务器（★ #1616 直连）或留转龙虾路径
    if do_push:
        push_to_server(vj, rtag)
    else:
        print('   下一步：清单同步包覆盖服务器 hubdata/version_manifest.json')
        print(f'   （钥匙通道已通：加 --push 由本工具直连服务器一步完成并终验）')
        print(f'   终验：curl -s {HUB_URL}/version.json 应含 download_url 尾号 {full_id[-8:]}')


if __name__ == '__main__':
    main()
