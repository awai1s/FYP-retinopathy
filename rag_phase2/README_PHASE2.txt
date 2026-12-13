EYECARE AI — RAG PHASE 2
Local semantic and hybrid retrieval, benchmark and evidence inspection
======================================================================

PURPOSE
-------
Phase 2 takes the audited Phase 1 corpus and builds a local retrieval
workbench. It compares:
  1. BM25 lexical retrieval (exact terms and clinical vocabulary)
  2. Dense semantic retrieval with an English embedding model
  3. Dense semantic retrieval with a compact multilingual embedding model
  4. Hybrid retrieval using Reciprocal Rank Fusion (RRF)

It also includes a 25-question English seed evaluation set, reproducible
metrics, per-query rankings and a CSV for manual relevance review.

IMPORTANT — WHAT THIS PHASE DOES NOT DO
--------------------------------------
- It does NOT change the live EyeCare AI application or existing RAG files.
- It does NOT edit backend/rag_service.py, rag_knowledge.py, routers/ai_assistant.py,
  frontend files, .env, MongoDB, GridFS, authentication, or screening/model code.
- It does NOT call an LLM, generate medical advice, or diagnose patients.
- It does NOT index private patient records or send user questions to an API.
- It does NOT yet implement Urdu retrieval, application-help retrieval, or live app integration.

It is an offline retrieval experiment. Only the one-time public model download
uses the network; after the models are cached, embedding and retrieval run
locally. This package reads the Phase 1 JSONL artifacts only.

WHY THIS STACK
--------------
FastEmbed runs embedding models through ONNX Runtime rather than requiring a
large PyTorch installation. This package explicitly uses CPU inference with
two ONNX threads, keeping the experiment independent of your CUDA/GPU setup
and the live backend environment. The package pins FastEmbed to 0.8.0 so that the
model registry and API behavior are reproducible.

Models to compare:
- bge_small_en: BAAI/bge-small-en-v1.5 (English; approximately 67 MB upstream)
- multilingual_minilm: sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2
  (multilingual; approximately 220 MB upstream)

Approximate sizes are upstream model-registry figures, not exact disk usage.
The models are comparison candidates, not a claim that either is best for
EyeCare AI. The evaluation results decide what we test further.

REQUIREMENTS
------------
- Windows 10/11
- Python 3.11 (the package is also compatible with Python >=3.10 supported by
  FastEmbed, but this project workflow uses the existing Python 3.11 runtime)
- Internet access for the first-time package/model download
- Phase 1 must already be ingested and audited with status PASS

INSTALLATION — EXTRACT TO PROJECT ROOT
--------------------------------------
1. Back up F:\Fyp retinopathy.
2. Extract this ZIP directly into:
       F:\Fyp retinopathy\
   The result must be:
       F:\Fyp retinopathy\rag_phase2\
3. This is additive. It creates a new rag_phase2 folder and should not replace
   any existing project file.
4. Keep the Phase 1 folder and its artifacts in place:
       F:\Fyp retinopathy\rag_phase1\artifacts\

ISOLATED ENVIRONMENT (RECOMMENDED)
----------------------------------
Phase 2 uses its OWN virtual environment to avoid changing the dependencies
inside the live backend/.venv. Run these commands from the project root:

    cd "F:\Fyp retinopathy"
    & ".\backend\.venv\Scripts\python.exe" -m venv ".\rag_phase2\.venv"
    & ".\rag_phase2\.venv\Scripts\Activate.ps1"
    python -m pip install -r .\rag_phase2\requirements.txt

The environment is created only once. If it already exists, do not recreate it;
activate it and run the requirements installation command if needed.

RUN ORDER
---------
Run each command from F:\Fyp retinopathy while the rag_phase2 virtual
environment is active.

STEP 1 — Validate Phase 1 inputs (no model download):

    python -m rag_phase2.scripts.validate_phase1

Expected: PHASE 1 INPUT VALIDATION: PASS, showing the actual document and chunk
counts. The scripts do not hard-code the current 3-document / 37-chunk counts.
The validator also checks that the Phase 1 audit hash matches the current chunk
file, and that chunk text hashes and source/document metadata are consistent.

STEP 2 — Build both semantic indexes (downloads model files on first use):

    python -m rag_phase2.scripts.build_index --model all

This creates one index for each configured model. The first run needs an
internet connection. Batch size is deliberately conservative for CPU/RAM.
To build only one model later:

    python -m rag_phase2.scripts.build_index --model bge_small_en
    python -m rag_phase2.scripts.build_index --model multilingual_minilm

STEP 3 — Evaluate available retrieval modes:

    python -m rag_phase2.scripts.evaluate --mode all --top-k 5 --source-k 2

This compares BM25, dense retrieval and hybrid retrieval for each built model.
It creates:
- rag_phase2/artifacts/evaluation_summary.json
- rag_phase2/artifacts/evaluation_results.csv
- rag_phase2/artifacts/retrieval_manual_review.csv

STEP 4 — Audit generated indexes (run after at least one dense index builds):

    python -m rag_phase2.scripts.audit_phase2

Expected: status PASS. The audit checks corpus fingerprints, manifest consistency, chunk counts,
vector dimensions, normalized vectors and duplicate chunk IDs. If both model downloads fail
and you use BM25-only evaluation, skip this step for now; there is no dense index to audit.

STEP 5 — Try a retrieval query (example only):

    python -m rag_phase2.scripts.query --mode hybrid --model bge_small_en --top-k 5 --question "Can diabetic retinopathy begin without noticeable symptoms?"

Other options:
- --mode bm25 (does not require a dense index)
- --mode dense
- --mode hybrid
- --model bge_small_en or multilingual_minilm (for dense/hybrid)
- --json (prints structured JSON)

OUTPUT FILES
------------
rag_phase2/artifacts/
- phase1_input_validation.json
- corpus_snapshot.json
- dense_bge_small_en.npz and manifest
- dense_multilingual_minilm.npz and manifest
- index_build_report.json
- evaluation_summary.json
- evaluation_results.csv
- retrieval_manual_review.csv
- phase2_audit_report.json

MODEL CACHE
-----------
FastEmbed downloads model files into its local cache, outside the ZIP. The ZIP
contains scripts and configuration only; it does not bundle model weights.
Do not commit the model cache or the rag_phase2/.venv folder to source control.

HOW TO INTERPRET THE EVALUATION
-------------------------------
The 25 questions are a starter/seed set, not a validated clinical benchmark.
Their labels identify relevant SOURCE DOCUMENTS, not exact gold answer chunks.
The source-ranking metrics deduplicate source documents in the order they first
appear in the ranked chunk list. By default, source Hit@1, Hit@2, MRR@2,
nDCG@2 and source coverage are calculated over the top two unique sources.
The top five chunks are separately saved for manual inspection, with source page-date and review-status fields. These are
preliminary retrieval diagnostics. They do not establish medical answer correctness, clinical safety,
or superiority of one model.

Open retrieval_manual_review.csv in Excel. Inspect question, retrieved chunk,
source, URL, page date, source review status and source_relevant_by_seed_label. Fill the human relevance field
with a score from 0 to 3 (0=irrelevant, 1=weakly related, 2=relevant, 3=directly
answers the question) and add notes. Do not change the seed labels without
recording the reason. The final retriever must be selected only after manual
review and a stronger reviewed test set.

No similarity threshold or automatic abstention threshold is declared in this
phase. Similarity scores from different models are not directly comparable.
We will calibrate any abstention threshold only after evaluation.

SOURCE RECENCY IS NOT THE SAME AS AUTHORITY
-------------------------------------------
All three current sources are institutional Tier-A sources, but their page dates
differ. The source_review_register.json records the dates visible on the official
pages when this package was prepared (10 December 2026): NEI displayed 11 September
2025, CDC displayed 15 May 2024, and NIDDK displayed Last Reviewed May 2017.
Treat the NIDDK screening and pregnancy passages as requiring clinical review
before production answer generation. The registry does not automatically discard
an official source; it makes recency visible so a qualified reviewer can decide
whether a newer source or updated guidance is needed.

ENGLISH / URDU
--------------
The current Phase 1 corpus and all 25 seed questions are English. The
multilingual model is included as an initial candidate, not as proof of Urdu
support. Urdu retrieval needs reviewed Urdu sources, Urdu queries and native
speaker relevance assessment. Do not translate medical material automatically
and treat that translation as an approved source.

SAFETY / PRIVACY
----------------
- The index accepts only Phase 1 authority-A public knowledge chunks.
- No MongoDB patient data or user-specific history is included.
- Search results are evidence snippets with source metadata, not generated
  answers. Later LLM generation must use server-side authorization for private
  user context and must not expose patient data to an external provider by
  default.
- Clinical content remains educational and not a diagnosis or treatment plan.
- Urgent symptom handling and clinician escalation must be preserved in later
  application integration.

TROUBLESHOOTING
---------------
- Phase 1 input validation fails: rerun Phase 1 audit and fix its issues first.
- Model ID not supported: confirm FastEmbed 0.8.x is installed in rag_phase2/.venv.
- Model download fails: check internet/Hugging Face access; BM25 still works
  without a dense index:
      python -m rag_phase2.scripts.evaluate --mode bm25 --top-k 5 --source-k 2
- Index fingerprint mismatch: rerun build_index.py for that model after any
  Phase 1 corpus change.
- Memory pressure: build one model at a time and use --batch-size 8.
- PowerShell activation blocked: in the current PowerShell process only, run
      Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
  then activate the Phase 2 environment again.

NEXT PHASE
----------
Phase 3 will add the grounded answer-generation layer only after retrieval
quality has been reviewed. The next later workstreams are reviewed Urdu corpus
and evaluation, application-help knowledge (screens, roles and workflows),
privacy-aware question routing, answer citation/abstention policies, and then
careful integration into the existing authenticated assistant. No live code is
changed in Phase 2.
