from __future__ import annotations
import argparse, hashlib, json
from pathlib import Path
try:
    from .common import DATA, ARTIFACTS, load_json, load_documents, write_json
    from .validate_sources import validate
except ImportError:
    from common import DATA, ARTIFACTS, load_json, load_documents, write_json
    from validate_sources import validate

def build(repo_root: Path):
    rows=validate(repo_root); status_by_id={r[0]:r[1] for r in rows}
    missing=[r for r in rows if r[1]=='MISSING']
    if missing:
        print('Cannot build: required source files are missing.')
        for r in missing: print('MISSING',r[2])
        return 2
    if any(r[1]=='DRIFT' for r in rows): source_status='source_drift'
    elif any(r[1]=='MATCH_PREFIX' for r in rows): source_status='partial_reconciled'
    else: source_status='verified'
    src_by_id={x['source_id']:x for x in load_json(DATA/'source_manifest.json')['sources']}
    output=[]
    for d in load_documents():
        refs=[]
        for ref in d['source_refs']:
            src=src_by_id[ref['source_id']]
            if ref['end_line']>src['line_count']:
                print(f"Invalid reference range: {d['doc_id']} -> {ref['source_id']}")
                return 2
            refs.append({**ref,'path':src['path'],'source_sha256':src['sha256_normalized'],
                         'hash_status':status_by_id.get(ref['source_id'],'UNKNOWN'),
                         'observed_local_sha256_prefix':src.get('observed_local_sha256_prefix')})
        text=' '.join([d['title'],d.get('category',''),d.get('route',''),' '.join(d.get('keywords',[])),
                       ' '.join(d.get('question_variants',[])),d['answer_markdown']])
        output.append({k:d[k] for k in ['doc_id','title','category','roles','provider_access','route','keywords','question_variants','answer_markdown','assistant_exposed'] if k in d} | {
            'search_text':text,'source_refs':refs,'release_status':'app_owner_review_pending'
        })
    canonical=json.dumps(output,sort_keys=True,ensure_ascii=False,separators=(',',':'))
    fingerprint=hashlib.sha256(canonical.encode('utf-8')).hexdigest()
    ARTIFACTS.mkdir(parents=True,exist_ok=True)
    (ARTIFACTS/'app_help_corpus.jsonl').write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in output),encoding='utf-8')
    meta={'schema_version':'2.0','document_count':len(output),'corpus_fingerprint':fingerprint,
          'source_snapshot_date':'2026-12-11','source_status':source_status,
          'source_file_count':len(rows),'source_file_full_match_count':sum(r[1]=='MATCH' for r in rows),
          'source_file_prefix_match_count':sum(r[1]=='MATCH_PREFIX' for r in rows),
          'source_file_drift_count':sum(r[1]=='DRIFT' for r in rows),
          'llm_generation':False,'database_access':False,'private_patient_data':False,
          'role_filter_before_retrieval':True,'app_owner_review':'pending',
          'live_release_status':'blocked_pending_full_snapshot_and_app_owner_review'}
    write_json(ARTIFACTS/'corpus_meta.json',meta)
    write_json(ARTIFACTS/'source_validation.json',{'rows':[{'source_id':r[0],'status':r[1],'path':r[2],'detail':r[3]} for r in rows],
                'counts':{k:sum(r[1]==k for r in rows) for k in ['MATCH','MATCH_PREFIX','DRIFT','MISSING']}})
    print(f"Built {len(output)} app-help documents.")
    print(f"Corpus fingerprint: {fingerprint}")
    print(f"Source status: {source_status}")
    print(f"Full matches: {meta['source_file_full_match_count']} | Prefix matches: {meta['source_file_prefix_match_count']} | Drift: {meta['source_file_drift_count']}")
    print(f"Output: {ARTIFACTS/'app_help_corpus.jsonl'}")
    print('Live release remains blocked until a full current source snapshot and app-owner review are recorded.')
    return 0

def main():
    ap=argparse.ArgumentParser(description='Build the offline Phase 4 role-aware app-help corpus. No DB, network or LLM calls.')
    ap.add_argument('--repo-root',default='.')
    args=ap.parse_args(); return build(Path(args.repo_root).resolve())
if __name__=='__main__': raise SystemExit(main())
