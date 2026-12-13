from __future__ import annotations
import argparse, re
from pathlib import Path
try:
    from .common import write_json
except ImportError:
    from common import write_json

METHODS={'get','post','put','patch','delete'}


def route_for_file(file:Path,app_root:Path):
    rel=file.relative_to(app_root); parts=list(rel.parts); parts[-1]=file.stem
    if parts[-1]=='index': parts=parts[:-1]
    parts=[re.sub(r'^\[(.+)\]$',r':\1',x) for x in parts]
    return '/'+ '/'.join(parts) if parts else '/'


def _router_assignments(text: str) -> dict[str, str]:
    """Return APIRouter variable -> literal prefix, handling multiline constructors."""
    result={}
    start_re=re.compile(r'(?m)^\s*([A-Za-z_]\w*)\s*=\s*APIRouter\s*\(')
    for match in start_re.finditer(text):
        name=match.group(1); pos=match.end(); depth=1; i=pos
        quote=None; triple=False; escaped=False; comment=False
        while i<len(text) and depth>0:
            ch=text[i]
            if comment:
                if ch=='\n': comment=False
                i+=1; continue
            if quote:
                if escaped: escaped=False
                elif ch=='\\': escaped=True
                elif triple and text.startswith(quote*3,i): quote=None; triple=False; i+=3; continue
                elif not triple and ch==quote: quote=None
                i+=1; continue
            if ch=='#': comment=True; i+=1; continue
            if ch in ('"', "'"):
                if text.startswith(ch*3,i): quote=ch; triple=True; i+=3; continue
                quote=ch; triple=False; i+=1; continue
            if ch=='(': depth+=1
            elif ch==')': depth-=1
            i+=1
        body=text[pos:i-1] if depth==0 else text[pos:]
        pm=re.search(r'\bprefix\s*=\s*(["\'])(.*?)\1',body,re.S)
        result[name]=pm.group(2) if pm else ''
    return result


def _join_prefix(prefix: str, path: str) -> str:
    if not prefix: return path or '/'
    if not path: return prefix or '/'
    return prefix.rstrip('/') + '/' + path.lstrip('/')


def discover(root: Path) -> dict:
    app=root/'frontend'/'app'
    if not app.is_dir(): raise SystemExit(f'Could not find {app}')
    routes=[]
    for p in sorted(app.rglob('*.tsx')):
        if p.name=='_layout.tsx': continue
        routes.append({'route':route_for_file(p,app),'file':p.relative_to(root).as_posix()})
    backend=root/'backend'/'routers'; api=[]; unmapped=[]
    decorator_re=re.compile(r'@\s*([A-Za-z_]\w*)\.(get|post|put|patch|delete)\(\s*(["\'])(.*?)\3',re.S)
    if backend.is_dir():
        for p in sorted(backend.glob('*.py')):
            text=p.read_text(encoding='utf-8',errors='replace')
            prefixes=_router_assignments(text)
            for match in decorator_re.finditer(text):
                variable,method,path=match.group(1),match.group(2).upper(),match.group(4)
                if variable not in prefixes:
                    unmapped.append({'router_variable':variable,'method':method,'path':path,'router_file':p.relative_to(root).as_posix()})
                    continue
                full_path=_join_prefix(prefixes[variable],path)
                api.append({'method':method,'path':full_path,'router_variable':variable,'router_file':p.relative_to(root).as_posix()})
    # Deterministic duplicate removal; a decorator is identified by router file + variable + method + path.
    seen=set(); unique=[]
    for item in api:
        key=(item['router_file'],item['router_variable'],item['method'],item['path'])
        if key not in seen: seen.add(key); unique.append(item)
    return {'repo_root_name':root.name,'expo_route_count':len(routes),'expo_routes':routes,
       'fastapi_route_count':len(unique),'fastapi_routes':unique,
       'unmapped_router_decorators':unmapped,
       'excluded':['.env files','MongoDB documents','GridFS objects','uploads','tokens','credentials','runtime logs']}

def main():
    ap=argparse.ArgumentParser(description='Inventory Expo Router screens and FastAPI route declarations; never reads .env, DB or user data.')
    ap.add_argument('--repo-root',default='.'); ap.add_argument('--out',default='rag_phase4/artifacts/local_repo_inventory.json')
    args=ap.parse_args(); root=Path(args.repo_root).resolve(); inventory=discover(root)
    out=root/args.out; write_json(out,inventory)
    print(f"Expo routes discovered: {inventory['expo_route_count']}")
    print(f"FastAPI route decorators discovered: {inventory['fastapi_route_count']}")
    print(f"Unmapped router decorators (no local APIRouter prefix variable): {len(inventory['unmapped_router_decorators'])}")
    print(f'Inventory: {out}')
    print('Static route declarations only; this script does not call the API or access database data.')
    return 0
if __name__=='__main__': raise SystemExit(main())
