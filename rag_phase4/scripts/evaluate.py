from __future__ import annotations
import json
try:
    from .common import DATA, ARTIFACTS
    from .query import answer
except ImportError:
    from common import DATA, ARTIFACTS
    from query import answer

def main():
    suite=json.loads((DATA/'evaluation_questions.json').read_text(encoding='utf-8'))['questions']
    results=[]; passed=0
    for q in suite:
        r=answer(q['question'],q['role'],q.get('verified',False),q.get('active',True))
        expected=q.get('expected_status') or q.get('expected_doc')
        actual=r['status'] if q.get('expected_status') else r.get('doc_id',r['status'])
        ok=actual==expected; passed+=int(ok)
        results.append({'role':q['role'],'question':q['question'],'expected':expected,'actual':actual,'pass':ok})
    n=len(suite); report={'dataset':'Phase 4 role-aware application-help routing tests','count':n,'passed':passed,'failed':n-passed,
        'exact_outcome_rate':passed/n if n else 0,'results':results,
        'interpretation':'Authored routing and guard regression tests only; not a user study, content-quality proof or production approval.'}
    ARTIFACTS.mkdir(parents=True,exist_ok=True); (ARTIFACTS/'evaluation_report.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print('PHASE 4 EVALUATION')
    print(f"Questions: {n} | Passed: {passed} | Failed: {n-passed} | Exact expected outcome: {passed/max(n,1):.3f}")
    for x in results: print(f"[{'PASS' if x['pass'] else 'FAIL'}] {x['role']:10} expected={x['expected']} actual={x['actual']} | {x['question']}")
    return 0 if passed==n else 2
if __name__=='__main__': raise SystemExit(main())
