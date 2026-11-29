#!/usr/bin/env bash
set -euo pipefail
python3 - "$@" <<'PY'
import argparse, os, re, sys, zipfile, tempfile
from pathlib import Path
from datetime import datetime
p=argparse.ArgumentParser(description='Export project source safely for review or AI Studio')
g=p.add_mutually_exclusive_group(); g.add_argument('--zip',action='store_true'); g.add_argument('--txt',action='store_true'); g.add_argument('--both',action='store_true'); g.add_argument('--tree',action='store_true')
p.add_argument('--project',default='.',help='Project directory'); p.add_argument('--output',default=str(Path.home()/'Downloads'),help='Output directory'); a=p.parse_args()
root=Path(a.project).resolve(); out=Path(a.output).expanduser().resolve()
if not root.is_dir(): p.error('Project directory does not exist')
out.mkdir(parents=True,exist_ok=True)
base=f'{root.name}_{datetime.now():%Y%m%d_%H%M%S_%f}'
skip_dirs=set('.git .venv venv env node_modules __pycache__ .dart_tool build dist .gradle .idea .pytest_cache .mypy_cache .ruff_cache .cache .next .turbo Pods DerivedData uploads logs coverage .terraform .vercel .firebase .ssh .aws'.split())
skip_ext=set('.pem .key .p12 .pfx .jks .keystore .mobileprovision .db .sqlite .sqlite3 .log .zip .tar .gz .7z .rar .apk .aab .ipa .pyc .bak .sql .dump .der .crt .cer'.split())
text_ext=set('.py .dart .js .mjs .cjs .ts .tsx .jsx .html .css .scss .json .yaml .yml .toml .ini .cfg .conf .md .txt .sh .bash .xml .svg .gradle .kts .java .kt .swift .m .mm .h .c .cpp .hpp .rs .go .rb .php .lock .properties .plist .entitlements .service .sql .gitignore .dockerignore'.split())
secret_names={'credentials.json','service-account.json','google-services.json','googleservice-info.plist','key.properties','local.properties','.npmrc','.pypirc','.netrc','.git-credentials','id_rsa','id_ed25519','secrets.json','secrets.yaml','secrets.yml','secrets.toml','sync_state.json','firebase-adminsdk.json'}
files=[]; excluded=0
for d,dirs,names in os.walk(root,followlinks=False):
    dp=Path(d); dirs[:]=sorted(x for x in dirs if x not in skip_dirs and not (dp/x).is_symlink() and (dp/x).resolve()!=out and not x.startswith('.env'))
    for n in sorted(names):
        f=dp/n; low=n.lower()
        if f.is_symlink() or not f.is_file() or low in secret_names or (low.startswith('.env') and low not in {'.env.example','.env.sample','.env.template'}) or f.suffix.lower() in skip_ext or re.search(r'(firebase-adminsdk|service[-_]?account|private[-_]?key|credentials|secret)',low) and low not in {'.env.example','.env.sample','.env.template'} or re.search(r'_\d{8}_\d{6}_\d{6}(?:_tree)?\.txt$',n):
            excluded+=1; continue
        files.append(f)
files.sort(key=lambda f:f.relative_to(root).as_posix())
if not files: sys.exit('No exportable files found')
# Refuse obvious embedded private keys or common live token formats; heuristic only.
pattern=re.compile(rb'-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|AKIA[A-Z0-9]{16}|sk_live_[A-Za-z0-9]{16,})')
flagged=[]
for f in files:
    if f.suffix.lower() in text_ext or f.name.startswith('.') or f.name in {'Dockerfile','Makefile','Gemfile','Podfile'}:
        with f.open('rb') as stream:
            tail=b''
            while chunk:=stream.read(1024*1024):
                if pattern.search(tail+chunk): flagged.append(f.relative_to(root).as_posix()); break
                tail=chunk[-512:]
if flagged:
    sys.exit('Export blocked: possible embedded credentials in:\n'+'\n'.join(flagged)+'\nReview and sanitize these files before exporting.')
def atomic(target,writer):
    fd,tmp=tempfile.mkstemp(dir=out,prefix='.export-'); os.close(fd)
    try:
        writer(Path(tmp)); os.replace(tmp,target); print(f'{target} ({target.stat().st_size:,} bytes)')
    finally:
        Path(tmp).unlink(missing_ok=True)
def make_zip(path):
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for f in files: z.write(f,f.relative_to(root).as_posix())
    with zipfile.ZipFile(path) as z:
        if z.testzip() is not None: raise RuntimeError('ZIP integrity check failed')
def make_txt(path):
    count=0
    with path.open('w',encoding='utf-8') as w:
        w.write(f'PROJECT: {root.name}\n\nPROJECT FILES:\n'+'\n'.join(f.relative_to(root).as_posix() for f in files)+'\n')
        for f in files:
            if f.suffix.lower() not in text_ext and f.name not in {'Dockerfile','Makefile','Gemfile','Podfile','.env.example','.env.sample','.env.template','LICENSE','README'}: continue
            try: s=f.read_text(encoding='utf-8')
            except UnicodeError: continue
            if '\x00' in s: continue
            w.write('\n\n'+'='*72+'\nFILE: '+f.relative_to(root).as_posix()+'\n'+'='*72+'\n'+s+'\n'); count+=1
        w.write(f'\nEND OF EXPORT: {count} text files\n')
    print(f'TXT source files: {count}')
if a.tree: atomic(out/(base+'_tree.txt'),lambda path:path.write_text(root.name+'/\n'+'\n'.join(f.relative_to(root).as_posix() for f in files)+'\n',encoding='utf-8'))
else:
    if a.zip or a.both or not a.txt: atomic(out/(base+'.zip'),make_zip)
    if a.txt or a.both: atomic(out/(base+'.txt'),make_txt)
print(f'Included files: {len(files)}; individually excluded files: {excluded} (excluded directories not counted).')
print('Review exports before sharing: filename exclusions and token scanning cannot detect every secret.')
PY
