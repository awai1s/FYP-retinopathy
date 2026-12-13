from __future__ import annotations
import re, json, hashlib
from pathlib import Path
try:
    from .common import DATA, ARTIFACTS, load_json, load_documents
except ImportError:
    from common import DATA, ARTIFACTS, load_json, load_documents
ROLES={'Patient','Doctor','Hospital','SuperAdmin'}
SECRET_PATTERNS=[re.compile(r'(?i)mongodb\+srv://'),re.compile(r'(?i)groq_[a-z0-9]{12,}'),re.compile(r'(?i)sk-[a-z0-9]{16,}'),re.compile(r'(?i)bearer\s+[a-z0-9._-]{20,}'),re.compile(r'(?i)password\s*[:=]\s*\S+')]
HEX64=re.compile(r'^[0-9a-f]{64}$')

def audit():
    errors=[]; warnings=[]; docs=load_documents(); manifest=load_json(DATA/'source_manifest.json')
    src_rows=manifest['sources']; src={s['source_id']:s for s in src_rows}; ids=set()
    if len(src_rows)!=74: errors.append(f'expected 74 source manifest rows, found {len(src_rows)}')
    if len(src)!=len(src_rows): errors.append('duplicate source_id in source manifest')
    if len({s['path'] for s in src_rows})!=len(src_rows): errors.append('duplicate source path in source manifest')
    for s in src_rows:
        if not HEX64.fullmatch(s.get('sha256_normalized','')): errors.append(f"source hash is not a full SHA-256: {s.get('source_id')}")
        if not isinstance(s.get('line_count'),int) or s['line_count']<1: errors.append(f"invalid source line count: {s.get('source_id')}")
        if s.get('observed_local_sha256_prefix') is not None: errors.append(f"prefix-only source entry remains: {s.get('source_id')}")
    for d in docs:
        if d['doc_id'] in ids: errors.append(f"duplicate doc_id: {d['doc_id']}")
        ids.add(d['doc_id'])
        if not d.get('roles') or not set(d['roles']).issubset(ROLES): errors.append(f"invalid role scope: {d['doc_id']}")
        if d.get('provider_access') not in {'any','basic','verified','internal_only'}: errors.append(f"invalid provider_access: {d['doc_id']}")
        if not d.get('source_refs'): errors.append(f"missing source references: {d['doc_id']}")
        seen_refs=set()
        for ref in d.get('source_refs',[]):
            if ref['source_id'] not in src: errors.append(f"unknown source id in {d['doc_id']}: {ref['source_id']}"); continue
            s=src[ref['source_id']]
            key=(ref['source_id'],ref['start_line'],ref['end_line'])
            if key in seen_refs: errors.append(f"duplicate source reference in {d['doc_id']}: {ref['source_id']}")
            seen_refs.add(key)
            if ref['start_line']<1 or ref['end_line']<ref['start_line'] or ref['end_line']>s['line_count']:
                errors.append(f"invalid line range in {d['doc_id']} -> {ref['source_id']}")
        text=' '.join([d.get('title',''),d.get('answer_markdown',''),' '.join(d.get('keywords',[]))])
        for pattern in SECRET_PATTERNS:
            if pattern.search(text): errors.append(f"possible secret in app-help document {d['doc_id']}")
        if d['roles']==['SuperAdmin'] and d.get('assistant_exposed') is not False:
            errors.append(f"SuperAdmin content must not be query-exposed: {d['doc_id']}")
    meta_path=ARTIFACTS/'corpus_meta.json'; corpus_path=ARTIFACTS/'app_help_corpus.jsonl'
    if not meta_path.exists() or not corpus_path.exists(): errors.append('corpus not built; run build_corpus first')
    else:
        meta=load_json(meta_path)
        try:
            corpus_rows=[json.loads(x) for x in corpus_path.read_text(encoding='utf-8').splitlines() if x.strip()]
        except Exception as exc:
            corpus_rows=[]; errors.append(f'corpus JSONL cannot be parsed: {exc}')
        if len(corpus_rows)!=meta.get('document_count'): errors.append('corpus document_count does not match JSONL rows')
        canonical=json.dumps(corpus_rows,sort_keys=True,ensure_ascii=False,separators=(',',':'))
        fingerprint=hashlib.sha256(canonical.encode('utf-8')).hexdigest()
        if fingerprint!=meta.get('corpus_fingerprint'): errors.append('corpus fingerprint does not match canonical JSONL rows')
        if len(corpus_rows)!=len(docs): errors.append('built corpus row count does not match source app-help document count')
        by_doc={d['doc_id']:d for d in corpus_rows}
        for d in corpus_rows:
            if d.get('release_status')!='app_owner_review_pending': errors.append(f"unexpected document release status: {d.get('doc_id')}")
            for ref in d.get('source_refs',[]):
                expected=src.get(ref.get('source_id'))
                if not expected: errors.append(f"built corpus unknown source reference: {d.get('doc_id')}"); continue
                if ref.get('source_sha256')!=expected.get('sha256_normalized'): errors.append(f"built source hash mismatch: {d.get('doc_id')} -> {ref.get('source_id')}")
                if not HEX64.fullmatch(ref.get('source_sha256','')): errors.append(f"built source reference is not full SHA-256: {d.get('doc_id')} -> {ref.get('source_id')}")
                if ref.get('hash_status') not in {'MATCH','MATCH_PREFIX'}: errors.append(f"built source hash status is not verified: {d.get('doc_id')} -> {ref.get('source_id')}")
                if ref.get('end_line',0)>expected.get('line_count',0): errors.append(f"built source line range overflow: {d.get('doc_id')} -> {ref.get('source_id')}")
        if meta.get('private_patient_data') is not False: errors.append('private_patient_data must be false')
        if meta.get('llm_generation') is not False: errors.append('Phase 4 audit must remain LLM-free')
        if meta.get('database_access') is not False: errors.append('Phase 4 must not access the database')
        if meta.get('app_owner_review')!='pending': errors.append('app_owner_review must remain pending in this workbench')
        if meta.get('source_status')=='partial_reconciled': warnings.append('Some file checks use 12-hex prefixes only; this is not full SHA-256 verification.')
        if meta.get('source_status')=='source_drift': warnings.append('Some local source files differ from the captured digest. Draft queries remain blocked; re-capture/review before release.')
        if meta.get('source_status')!='verified': warnings.append(f"Source status is {meta.get('source_status')}; patient-facing release remains blocked.")
        if meta.get('source_file_count')!=len(src_rows): errors.append('corpus source_file_count does not match manifest')
        if meta.get('source_file_full_match_count')+meta.get('source_file_prefix_match_count')+meta.get('source_file_drift_count')!=len(src_rows): errors.append('source validation counts do not sum to manifest size')
        if meta.get('live_release_status')!='blocked_pending_full_snapshot_and_app_owner_review': errors.append('live release must remain blocked')
    print('PHASE 4 CORPUS AUDIT:', 'FAIL' if errors else ('PASS WITH WARNINGS' if warnings else 'PASS'))
    print(f'Documents: {len(docs)} | Sources: {len(src_rows)}')
    for w in warnings: print('WARNING:',w)
    for e in errors: print('ERROR:',e)
    if not errors: print('PASS: canonical fingerprint, source hashes, line bounds, role scopes, privacy and release-block checks passed.')
    return 0 if not errors else 2

def main(): return audit()
if __name__=='__main__': raise SystemExit(main())
