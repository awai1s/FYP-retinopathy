
EYECARE AI — RAG PHASE 1
Trusted-source registry, document ingestion, cleaning, chunking and corpus audit
===============================================================================

PURPOSE
-------
This is an additive Phase 1 package for the existing EyeCare AI project.
It prepares a versioned, traceable medical knowledge corpus for the later
retrieval and LLM phases.

IMPORTANT: Phase 1 does NOT replace the current assistant at runtime.
It does not edit rag_service.py, rag_knowledge.py, ai_assistant.py, frontend
files, MongoDB collections, model files, or backend/.env. The current app
continues to work exactly as before. Phase 2 will connect a selected corpus
to semantic/hybrid retrieval after we evaluate it.

INSTALL
-------
1. Back up: F:\Fyp retinopathy
2. Extract this ZIP directly into:
       F:\Fyp retinopathy\
   You should get:
       F:\Fyp retinopathy\rag_phase1\
3. No existing project file is intentionally replaced.
4. Open PowerShell from the project root:

       cd "F:\Fyp retinopathy"
       & ".\backend\.venv\Scripts\Activate.ps1"
       python -m pip install -r .\rag_phase1\requirements.txt

5. Run the source ingestion pipeline:

       python .\rag_phase1\scripts\ingest_sources.py

6. Run the corpus audit:

       python .\rag_phase1\scripts\audit_corpus.py

OUTPUTS
-------
Created under rag_phase1/artifacts/:
- source_manifest.jsonl       one record per successfully ingested source
- documents.jsonl             cleaned document records with provenance
- chunks.jsonl                paragraph-aware retrieval chunks with metadata
- ingestion_report.json       run summary, warnings, hashes and counts
- audit_report.json           quality-control findings

Raw downloaded source snapshots are stored under:
- rag_phase1/raw/

Do not manually edit generated artifacts. Update the source registry and rerun.

SOURCE POLICY
-------------
- Only HTTPS URLs on explicitly allowlisted official domains are accepted.
- The registry is the source of truth; arbitrary URLs are not fetched.
- The initial registry uses public health information from the National Eye
  Institute (NEI), CDC and NIDDK.
- The pipeline stores source title, publisher, URL, authority, topics, language,
  retrieval date, content hash and extraction metadata.
- It does not invent publication dates or clinical summaries.
- HTML boilerplate is removed; headings and paragraph structure are retained.
- Documents are chunked by paragraph boundaries with limited overlap.
- Duplicate content is detected by SHA-256.
- Failed sources are reported; the pipeline does not silently skip them.
- This is a corpus preparation tool, not a clinical guideline engine.

MEDICAL CONTENT SAFETY
----------------------
The resulting corpus is for educational information and assistant grounding.
It is not a substitute for professional diagnosis or treatment. The later
assistant must preserve urgent-care escalation and must not prescribe
medication or dosage. Do not treat model screening output as a definitive
ophthalmologist diagnosis.

URDU
----
The initial verified registry is English. The schema supports Urdu sources,
but no Urdu source is silently fabricated or machine-translated in Phase 1.
We will add reviewed Urdu sources and evaluate bilingual embeddings in a
later step. The current app's Urdu interface remains unchanged.

ADDING A SOURCE
---------------
Edit config/source_registry.json. Each source needs:
- id: unique stable identifier
- title: human-readable title
- publisher: publisher/organization
- url: HTTPS source URL
- allowed_domain: exact registered host
- authority: source tier label
- topics: controlled topic labels
- language: en or ur
- source_type: html, pdf, txt, or md (auto is allowed)

The host must also appear in config/allowed_domains.json.
Only add sources after checking that they are authoritative, relevant, current,
and suitable for the application's scope.

LOCAL DOCUMENTS
---------------
Put reviewed, legally usable local documents in:
    rag_phase1/source_files/
Add matching entries to source_registry.json using source_type "local".
For local sources, use a relative_path under source_files and include title,
publisher, authority, topics and language. Never put patient records,
identifiable clinical data, credentials or private hospital documents here.

TROUBLESHOOTING
---------------
- Network timeout / 403: check internet access and the publisher's current URL.
  The pipeline reports the failed source and continues with other sources.
- PDF extraction warning: confirm the PDF is text-based, not a scanned image.
  OCR is deliberately not silently applied in Phase 1.
- Empty chunks: inspect the extracted document and update the source or parser.
- Audit warnings: review before using the corpus in retrieval.
- Do not solve source failures by adding broad, untrusted domains.

NEXT PHASE
----------
Phase 2 will benchmark bilingual embedding models and implement hybrid
retrieval (lexical + dense) with relevance thresholds. Phase 1 artifacts are
the reproducible input to that evaluation. Phase 3 will connect grounded
LLM generation to the existing authenticated assistant API.
