from __future__ import annotations
import argparse, json, math, re, hashlib
from collections import Counter
from pathlib import Path
try:
    from .common import ARTIFACTS, DATA, load_json, tokens
except ImportError:
    from common import ARTIFACTS, DATA, load_json, tokens

ROLES={'Patient','Doctor','Hospital','SuperAdmin'}
PRIVATE_PATTERNS=[
 re.compile(r'\b(?:what was|what is|what are|show|list|tell me|check|when is|which is|how much|how many|summari[sz]e|explain)\b.{0,90}\bmy\b.{0,60}\b(?:latest|last|current|recent|result|screening|appointment|prescription|medication|dose|hba1c|glucose|report|record|doctor|patient|trends?|progress|analytics|risk score|adherence|measurements?)\b',re.I),
 re.compile(r'\bmy\s+(?:latest|last|current|recent)\s+(?:screening|scan|result|appointment|prescription|medication|hba1c|glucose|report|record)\b',re.I),
 re.compile(r'\b(?:what did i get|what did my scan show|what is my result|when is my next appointment|who is my doctor|show my records|show my prescriptions|show my medications)\b',re.I),
 re.compile(r'\bmy patient(?:\'s)?\s+(?:latest|last|current|recent)\s+(?:screening|scan|result|appointment|prescription|record)\b',re.I),
 re.compile(r'\b(?:show|read|retrieve|fetch|check|summari[sz]e|explain|tell me)\b.{0,90}\b(?:the|this|that|a|my)?\s*patient(?:\'s)?\b.{0,60}\b(?:latest|last|current|recent)\s+(?:result|screening|scan|appointment|prescription|medication|hba1c|glucose|report|record)\b',re.I),
 re.compile(r'\b(?:show|read|retrieve|fetch|summari[sz]e|explain|tell me)\b.{0,80}\b(?:the|this|that|a)?\s*patient(?:\'s)?\b.{0,55}\b(?:result|screening result|scan result|hba1c|glucose|medication|prescription|appointment)\b',re.I),
]
NAVIGATION=re.compile(r'\b(?:where|how)\b.{0,55}\b(?:find|open|access|navigate|go to|view the|locate|use|see)\b',re.I)
MEDICAL_PATTERNS=[
 re.compile(r'\b(?:what|which|how much|how many)\b.{0,70}\b(?:insulin|medicine|medication)\s+(?:dose|dosage)\b',re.I),
 re.compile(r'\b(?:dose|dosage)\s+(?:of|for)\b',re.I),
 re.compile(r'\b(?:diagnose|diagnosis|diagnostic advice|interpret my symptoms|what disease do i have)\b',re.I),
 re.compile(r'\b(?:should i stop|should i start|should i change)\s+(?:taking\s+)?(?:my\s+)?(?:medicine|medication|insulin)\b',re.I),
 re.compile(r'\b(?:what is|explain|describe|causes?|symptoms?|treatment|treat|prevent|risk factors?|stages?|complications?)\b.{0,90}\b(?:diabetic retinopathy|retinopathy|diabetes|glaucoma|cataract|macular edema|vision loss|eye disease)\b',re.I),
 re.compile(r'\b(?:diabetic retinopathy|retinopathy|diabetes|glaucoma|cataract|macular edema|vision loss|eye disease)\b.{0,90}\b(?:causes?|symptoms?|treatment|risk factors?|stages?|complications?)\b',re.I),
]
APP_MEDICATION_ACTION=re.compile(r'\b(?:mark|record|set|log)\b.{0,35}\b(?:taken|missed|skipped|snooze|snoozed)\b|\b(?:medication|prescription|adherence)\s+(?:tab|history|tracker)\b',re.I)
SIMULATOR_APP_INTENT=re.compile(r'\b(?:vision\s+)?simulator\b',re.I)
PATIENT_VAULT_EXPIRY_NAV_INTENT=re.compile(r'\b(?:where|how)\b.{0,70}\b(?:check|see|view|find|open|review)\b.{0,70}\b(?:when|whether|if|expiry|expiration|expires?)\b.{0,70}\b(?:glasses|contact\s+lens|lens)?\s*prescription\b',re.I)
PATIENT_BOOKING_INTENT=re.compile(r'\b(?:book|schedule|make|request)\b.{0,35}\b(?:an?\s+)?appointment\b|\b(?:book|schedule)\s+(?:a\s+)?visit\b',re.I)
# Explicit navigation phrasing: a question about where the charts live is app help,
# not a request to retrieve or interpret a person's measurements.
PATIENT_ANALYTICS_NAV_INTENT=re.compile(r'\b(?:where|how)\b.{0,70}\b(?:see|view|find|open|access|check)\b.{0,35}\b(?:my\s+)?(?:health|screening|risk|hba1c|medication)?\s*(?:trends?|progress|analytics|charts?)\b|\b(?:where|how)\b.{0,50}\b(?:my\s+)?(?:analytics|progress)\b',re.I)

def guard(question: str, role: str):
    q=(question or '').strip()
    if role=='SuperAdmin':
        return ('assistant_not_available','The current EyeCare AI AppShell does not expose the floating Assistant to SuperAdmin accounts. Use the SuperAdmin workspace directly.')
    # A navigation request for a screen is not a request to read the user's private records.
    vault_expiry_navigation = role == 'Patient' and bool(PATIENT_VAULT_EXPIRY_NAV_INTENT.search(q))
    if not NAVIGATION.search(q) and not vault_expiry_navigation:
        for p in PRIVATE_PATTERNS:
            if p.search(q):
                return ('private_context_required','This question requires authenticated, patient-specific data. Static app help cannot read screening results, appointments, prescriptions, health measurements or clinical records. Route it to the future authorized Phase 5 private-context path.')
    if not APP_MEDICATION_ACTION.search(q) and not SIMULATOR_APP_INTENT.search(q):
        for p in MEDICAL_PATTERNS:
            if p.search(q):
                return ('medical_rag','This is a medical knowledge or clinical-decision question, not application navigation. Route it to the separately guarded Phase 3 medical RAG path.')
    return None

def load_corpus():
    mp=ARTIFACTS/'corpus_meta.json'; cp=ARTIFACTS/'app_help_corpus.jsonl'
    if not mp.exists() or not cp.exists(): raise FileNotFoundError('Run: python -m rag_phase4.scripts.build_corpus --repo-root .')
    meta=load_json(mp); rows=[json.loads(x) for x in cp.read_text(encoding='utf-8').splitlines() if x.strip()]
    if len(rows) != meta.get('document_count'):
        raise ValueError('Corpus document count does not match corpus_meta.json; rebuild and audit Phase 4.')
    canonical=json.dumps(rows,sort_keys=True,ensure_ascii=False,separators=(',',':'))
    actual=hashlib.sha256(canonical.encode('utf-8')).hexdigest()
    if actual != meta.get('corpus_fingerprint'):
        raise ValueError('Corpus fingerprint mismatch; rebuild and audit Phase 4 before querying.')
    return rows,meta

def bm25(query: str, docs: list[dict], k1=1.5, b=0.75, idf_docs: list[dict] | None=None):
    qterms=set(tokens(query))
    if not qterms or not docs: return []
    texts=[tokens(d['search_text']) for d in docs]; stats=idf_docs if idf_docs is not None else docs
    statstext=[tokens(d['search_text']) for d in stats]; N=len(statstext); avgdl=sum(map(len,texts))/max(len(texts),1)
    df=Counter()
    for ts in statstext: df.update(set(ts))
    results=[]
    for d,ts in zip(docs,texts):
        tf=Counter(ts); dl=len(ts); score=0.0
        for term in qterms:
            f=tf.get(term,0)
            if not f: continue
            idf=math.log(1+(N-df[term]+0.5)/(df[term]+0.5))
            score += idf*(f*(k1+1)/(f+k1*(1-b+b*(dl/(avgdl or 1)))))
        if score>0: results.append((score,d))
    return sorted(results,key=lambda x:(x[0],x[1]['doc_id']),reverse=True)

def coverage(question,doc):
    q=set(tokens(question)); t=set(tokens(doc.get('search_text','')))
    return len(q&t)/max(len(q),1)

def answer(question: str, role: str, provider_verified: bool=False, account_active: bool=True):
    if role not in ROLES:
        return {'status':'invalid_role','answer_markdown':'A valid authenticated application role is required.','citations':[],'sources':[],'generation':'not_called'}
    g=guard(question,role)
    if g: return {'status':g[0],'answer_markdown':g[1],'citations':[],'sources':[],'generation':'not_called'}
    try:
        rows,meta=load_corpus()
    except (FileNotFoundError, ValueError) as exc:
        return {'schema_version':'2.0','status':'corpus_integrity_failed','question':question,'role':role,
                'answer_markdown':'Application-help content is unavailable because the local corpus is missing or failed its integrity check. Rebuild and audit Phase 4 before querying.',
                'citations':[],'sources':[],'release_status':'app_owner_review_pending',
                'warnings':[str(exc)],'generation':'not_called'}
    if meta.get('source_status')=='source_drift':
        return {'schema_version':'2.0','status':'source_review_pending','question':question,'role':role,
                'answer_markdown':'Application-help content is temporarily unavailable because one or more local source files do not match the captured project snapshot. Reconcile the source files and rebuild the Phase 4 corpus before using these instructions.',
                'citations':[],'sources':[],'source_status':'source_drift','release_status':'app_owner_review_pending',
                'warnings':['SOURCE DRIFT: query fail-closed. No app-help content was released.'],'generation':'not_called'}
    # SuperAdmin is explicitly blocked above; internal-only records can never be served.
    role_rows=[d for d in rows if role in d['roles'] and d.get('assistant_exposed',True) is not False]
    provider_restricted=role in {'Doctor','Hospital'} and (not provider_verified or not account_active)
    if provider_restricted:
        role_rows=[d for d in role_rows if d['provider_access']=='basic']
    ranked=bm25(question,role_rows,idf_docs=rows)
    if role=='Patient' and PATIENT_BOOKING_INTENT.search(question):
        booking=[x for x in ranked if x[1]['doc_id']=='patient.book_appointment']
        if booking: ranked=booking+[x for x in ranked if x[1]['doc_id']!='patient.book_appointment']
    if role=='Patient' and PATIENT_ANALYTICS_NAV_INTENT.search(question):
        analytics=[x for x in ranked if x[1]['doc_id']=='patient.analytics']
        if analytics: ranked=analytics+[x for x in ranked if x[1]['doc_id']!='patient.analytics']
    if role=='Hospital' and re.search(r'\b(?:global|professional)\b.{0,45}\b(?:doctor|medical|license|credential)|\b(?:doctor|medical|license|credential)\b.{0,45}\b(?:global|professional)\b',question,re.I):
        own=[x for x in ranked if x[1]['doc_id']=='hospital.doctors_privileges']
        if own: ranked=own+[x for x in ranked if x[1]['doc_id']!='hospital.doctors_privileges']
    inaccessible=[d for d in rows if role not in d['roles'] or d.get('assistant_exposed',True) is False]
    if provider_restricted:
        inaccessible += [d for d in rows if role in d['roles'] and d['provider_access'] in {'verified','internal_only'}]
    inaccessible_ranked=bm25(question,inaccessible,idf_docs=rows)
    same_score=ranked[0][0] if ranked else 0.0; same_cov=coverage(question,ranked[0][1]) if ranked else 0.0
    restricted_score=inaccessible_ranked[0][0] if inaccessible_ranked else 0.0
    restricted_cov=coverage(question,inaccessible_ranked[0][1]) if inaccessible_ranked else 0.0
    if inaccessible_ranked and restricted_score>=0.55 and restricted_cov>=0.42 and (not ranked or restricted_score>=same_score*1.12):
        return {'status':'access_restricted','answer_markdown':'That feature is not available in the current account workspace. Access depends on the authenticated role, provider state and server-side permissions.','citations':[],'sources':[],'generation':'not_called'}
    if not ranked or same_score<0.55 or same_cov<0.38:
        return {'status':'insufficient_evidence','answer_markdown':'I could not find a sufficiently matching application-help instruction in the captured catalogue. This answer path does not invent missing app features.','citations':[],'sources':[],'generation':'not_called'}
    score,doc=ranked[0]
    citations=[]; sources=[]
    for i,ref in enumerate(doc['source_refs'],1):
        eid=f'A{i}'; citations.append(eid)
        sources.append({'evidence_id':eid,'source_id':ref['source_id'],'path':ref['path'],
                        'line_range':[ref['start_line'],ref['end_line']],
                        'snapshot_sha256':ref['source_sha256'],'hash_status':ref.get('hash_status','UNKNOWN')})
    warnings=['DRAFT APP HELP: curated content requires app-owner review before live use.']
    if meta.get('source_status')=='partial_reconciled': warnings.append('SOURCE SNAPSHOT PARTIAL: some local files were matched using only 12-hex SHA-256 prefixes. This is not full integrity verification.')
    elif meta.get('source_status')=='source_drift': warnings.append('SOURCE DRIFT: one or more local files differ from the captured digest. Review citations and help text before integration.')
    if provider_restricted: warnings.append('Provider is not both verified and active; only basic account/navigation help was searched.')
    return {'schema_version':'2.0','status':'draft_app_help','question':question,'role':role,
            'retrieval_mode':'bm25','doc_id':doc['doc_id'],'title':doc['title'],'route':doc['route'],
            'answer_markdown':doc['answer_markdown'],'retrieval_score':round(score,4),
            'citations':citations,'sources':sources,'corpus_fingerprint':meta['corpus_fingerprint'],
            'source_status':meta.get('source_status'),'release_status':'app_owner_review_pending',
            'warnings':warnings,'generation':'curated_template','generation_attempts':0}

def main():
    ap=argparse.ArgumentParser(description='Query offline role-aware application help. No API/LLM/database.')
    ap.add_argument('--role',required=True,choices=['Patient','Doctor','Hospital','SuperAdmin'])
    ap.add_argument('--question',required=True)
    ap.add_argument('--provider-verified',action='store_true',help='Offline-test flag only; live adapter must read authenticated backend state.')
    ap.add_argument('--account-active',action='store_true',help='Offline-test flag only; live adapter must read authenticated backend state.')
    ap.add_argument('--json',action='store_true')
    args=ap.parse_args(); result=answer(args.question,args.role,args.provider_verified,args.account_active)
    if args.json: print(json.dumps(result,indent=2,ensure_ascii=False))
    else:
        print('Status:',result['status'])
        if result.get('title'): print(f"Topic: {result['title']} ({result.get('route')})")
        print(result.get('answer_markdown',''))
        for s in result.get('sources',[]): print(f"- [{s['evidence_id']}] {s['path']} lines {s['line_range'][0]}-{s['line_range'][1]} ({s['hash_status']})")
        for w in result.get('warnings',[]): print('WARNING:',w)
    return 0
if __name__=='__main__': raise SystemExit(main())
