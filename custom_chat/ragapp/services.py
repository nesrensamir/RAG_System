import logging
import re
import json
import uuid
from typing import Any, Dict, List

import chromadb
import requests
from django.conf import settings
from pypdf import PdfReader

logger = logging.getLogger(__name__)

CHROMA_CLIENT = chromadb.PersistentClient(path=str(settings.CHROMA_DIR))

ARABIC_DIACRITICS_RE = re.compile(r"[\u0617-\u061A\u064B-\u0652\u0670\u06D6-\u06ED]")
ARABIC_RE = re.compile(r"[\u0600-\u06FF]")
SENTENCE_SPLIT_RE = re.compile(r"(?<=[\.\!\?\n؟؛])\s+")


def get_collection():
    return CHROMA_CLIENT.get_or_create_collection(
        name="pdf_chunks",
        metadata={"hnsw:space": "cosine"},
    )


def normalize_text(text: str) -> str:
    if not text:
        return ""
    text = text.replace("\x00", " ")
    text = text.replace("\ufeff", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def normalize_for_search(text: str) -> str:
    """
    Normalize text for embeddings/search, especially for Arabic + English retrieval.
    Keep original chunk text for display/answer context.
    """
    text = normalize_text(text)
    if not text:
        return ""

    # Arabic normalization
    text = ARABIC_DIACRITICS_RE.sub("", text)
    text = text.replace("ـ", "")
    text = re.sub(r"[أإآٱ]", "ا", text)
    text = text.replace("ى", "ي")
    text = text.replace("ؤ", "و")
    text = text.replace("ئ", "ي")

    # normalize punctuation spacing
    text = re.sub(r"\s*([،؛:,.!?؟])\s*", r" \1 ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def detect_language(text: str) -> str:
    return "arabic" if ARABIC_RE.search(text or "") else "english"


def extract_pdf_pages(pdf_path: str):
    reader = PdfReader(pdf_path)
    pages = []

    for i, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception as exc:
            logger.warning("Failed reading page %s: %s", i, exc)
            text = ""

        text = normalize_text(text)
        if text:
            pages.append((i, text))

    return pages


def chunk_text(text: str, chunk_size: int = None, overlap: int = None) -> List[str]:
    chunk_size = chunk_size or getattr(settings, "RAG_CHUNK_SIZE", 700)
    overlap = overlap or getattr(settings, "RAG_CHUNK_OVERLAP", 120)

    text = normalize_text(text)
    if not text:
        return []

    if len(text) <= chunk_size:
        return [text]

    sentences = [s.strip() for s in SENTENCE_SPLIT_RE.split(text) if s.strip()]
    if not sentences:
        sentences = [text]

    chunks = []
    current = ""

    for sentence in sentences:
        if not current:
            current = sentence
            continue

        candidate = f"{current} {sentence}".strip()
        if len(candidate) <= chunk_size:
            current = candidate
        else:
            chunks.append(current)

            if overlap > 0 and len(current) > overlap:
                current = f"{current[-overlap:]} {sentence}".strip()
            else:
                current = sentence

            if len(current) > chunk_size:
                start = 0
                while start < len(current):
                    part = current[start:start + chunk_size].strip()
                    if part:
                        chunks.append(part)
                    start += max(1, chunk_size - overlap)
                current = ""

    if current:
        chunks.append(current)

    cleaned = []
    seen = set()

    for chunk in chunks:
        chunk = normalize_text(chunk)
        if len(chunk) < 30:
            continue
        if chunk in seen:
            continue
        seen.add(chunk)
        cleaned.append(chunk)

    return cleaned


def ollama_embed(texts):
    if isinstance(texts, str):
        texts = [texts]

    texts = [t for t in texts if normalize_text(t)]
    if not texts:
        return []

    all_embeddings = []
    batch_size = getattr(settings, "OLLAMA_EMBED_BATCH_SIZE", 32)

    for i in range(0, len(texts), batch_size):
        batch = texts[i:i + batch_size]

        response = requests.post(
            f"{settings.OLLAMA_BASE_URL}/api/embed",
            json={
                "model": settings.OLLAMA_EMBED_MODEL,
                "input": batch,
            },
            timeout=180,
        )
        response.raise_for_status()
        data = response.json()

        embeddings = data.get("embeddings", [])
        if len(embeddings) != len(batch):
            raise ValueError("Embedding response size mismatch from Ollama.")

        all_embeddings.extend(embeddings)

    return all_embeddings


def ollama_generate(prompt: str) -> str:
    response = requests.post(
        f"{settings.OLLAMA_BASE_URL}/api/generate",
        json={
            "model": settings.OLLAMA_CHAT_MODEL,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": getattr(settings, "OLLAMA_TEMPERATURE", 0.1),
            },
        },
        timeout=300,
    )
    response.raise_for_status()
    data = response.json()
    return data.get("response", "").strip()


def delete_document_chunks(document_id: int):
    try:
        collection = get_collection()
        collection.delete(where={"document_id": int(document_id)})
    except Exception as exc:
        logger.warning("Could not delete old chunks for document %s: %s", document_id, exc)


def ingest_document(document):
    pages = extract_pdf_pages(document.file.path)
    if not pages:
        raise ValueError("No readable text found inside PDF.")

    delete_document_chunks(document.id)

    all_chunks = []
    embed_texts = []
    metadatas = []
    ids = []

    for page_number, page_text in pages:
        page_chunks = chunk_text(page_text)

        for idx, chunk in enumerate(page_chunks):
            all_chunks.append(chunk)
            embed_texts.append(normalize_for_search(chunk))
            metadatas.append(
                {
                    "client_id": str(document.client_id),
                    "document_id": int(document.id),
                    "title": document.title,
                    "page": int(page_number),
                    "chunk_index": int(idx),
                }
            )
            ids.append(
                f"doc-{document.id}-page-{page_number}-chunk-{idx}-{uuid.uuid4().hex[:8]}"
            )

    if not all_chunks:
        raise ValueError("Could not create chunks from PDF.")

    embeddings = ollama_embed(embed_texts)
    if not embeddings:
        raise ValueError("Failed to create embeddings for document chunks.")

    collection = get_collection()
    collection.add(
        ids=ids,
        documents=all_chunks,
        embeddings=embeddings,
        metadatas=metadatas,
    )

    document.status = "ready"
    document.chunk_count = len(all_chunks)
    document.error_message = ""
    document.save(update_fields=["status", "chunk_count", "error_message"])


def index_document(document):
    document.status = "processing"
    document.error_message = ""
    document.chunk_count = 0
    document.save(update_fields=["status", "error_message", "chunk_count"])

    try:
        ingest_document(document)
    except Exception as exc:
        document.status = "failed"
        document.error_message = str(exc)
        document.save(update_fields=["status", "error_message"])
        raise


def search_relevant_chunks(client_id: str, question: str) -> List[Dict[str, Any]]:
    question = normalize_text(question)
    if not question:
        return []

    collection = get_collection()
    question_embedding = ollama_embed([normalize_for_search(question)])[0]

    top_k = getattr(settings, "TOP_K_RESULTS", 8)
    max_context = getattr(settings, "MAX_CONTEXT_CHUNKS", 4)
    threshold = getattr(settings, "RAG_DISTANCE_THRESHOLD", 0.85)

    results = collection.query(
        query_embeddings=[question_embedding],
        n_results=top_k,
        where={"client_id": str(client_id)},
        include=["documents", "metadatas", "distances"],
    )

    docs = results.get("documents", [[]])[0]
    metas = results.get("metadatas", [[]])[0]
    distances = results.get("distances", [[]])[0]

    matched = []
    seen = set()

    for doc, meta, dist in zip(docs, metas, distances):
        if not doc or not meta:
            continue
        if dist is None or dist > threshold:
            continue

        dedupe_key = (
            meta.get("document_id"),
            meta.get("page"),
            normalize_text(doc)[:200],
        )
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)

        matched.append(
            {
                "text": normalize_text(doc),
                "metadata": meta,
                "distance": float(dist),
            }
        )

    matched.sort(key=lambda x: x["distance"])
    return matched[:max_context]
def build_prompt(question: str, matched_chunks):
    lang = detect_language(question)

    if matched_chunks:
        context_parts = []
        for item in matched_chunks:
            meta = item["metadata"]
            context_parts.append(item["text"])

        context = "\n\n".join(context_parts)

        if lang == "arabic":
            return f"""
أنت مساعد ذكي ومفيد.

التعليمات:
1) أجب بشكل طبيعي ومباشر.
2) استخدم معلومات المستندات داخليًا إذا كانت مفيدة، لكن لا تذكر للمستخدم كلمات مثل:
   - وفقًا للمستند
   - وفقًا للسياق
   - بناءً على المعلومات المتوفرة
3) لا تخبر المستخدم إن كانت الإجابة جاءت من المستند أو من المعرفة العامة إلا إذا طلب ذلك.
4) إذا كانت الإجابة موجودة في المستند، استخدمها بصياغة طبيعية.
5) إذا لم تكن موجودة في المستند، أجب من المعرفة العامة بشكل طبيعي.
6) إذا لم تكن متأكدًا، قل ذلك باختصار.
7) أجب بنفس لغة سؤال المستخدم.

سؤال المستخدم:
{question}

معلومات داخلية قد تساعدك:
{context}

الإجابة:
""".strip()

        return f"""
You are a helpful AI assistant.

Instructions:
1) Answer naturally and directly.
2) Use document information internally if helpful, but do not mention phrases like:
   - according to the document
   - based on the provided context
   - according to the information above
3) Do not tell the user whether the answer came from documents or general knowledge unless the user asks.
4) If the answer exists in the document information, use it naturally.
5) If it does not exist there, answer from general knowledge naturally.
6) If uncertain, say so briefly.
7) Reply in the same language as the user's question.

User question:
{question}

Internal information that may help:
{context}

Answer:
""".strip()

    if lang == "arabic":
        return f"""
أنت مساعد ذكي ومفيد.

التعليمات:
1) أجب بالعربية بشكل مباشر وطبيعي.
2) لا تذكر شيئًا عن المستندات أو السياق.
3) إذا لم تكن متأكدًا، قل ذلك باختصار.

سؤال المستخدم:
{question}

الإجابة:
""".strip()

    return f"""
You are a helpful AI assistant.

Instructions:
1) Answer in English naturally and directly.
2) Do not mention documents or context.
3) If you are uncertain, say so briefly.

User question:
{question}

Answer:
""".strip()



def answer_question(client_id: str, question: str):
    question = normalize_text(question)
    if not question:
        raise ValueError("Question cannot be empty.")

    matched_chunks = search_relevant_chunks(client_id, question)
    prompt = build_prompt(question, matched_chunks)
    answer = ollama_generate(prompt)

    return {
    #    "question": question,
    #    "used_context": len(matched_chunks) > 0,
    #    "matches": matched_chunks,
        "answer": answer,
    }


def ollama_generate_stream(prompt: str):
    response = requests.post(
        f"{settings.OLLAMA_BASE_URL}/api/generate",
        json={
            "model": settings.OLLAMA_CHAT_MODEL,
            "prompt": prompt,
            "stream": True,
            "options": {
                "temperature": getattr(settings, "OLLAMA_TEMPERATURE", 0.1),
            },
        },
        stream=True,
        timeout=300,
    )
    response.raise_for_status()

    for line in response.iter_lines():
        if not line:
            continue

        data = json.loads(line.decode("utf-8"))

        chunk = data.get("response", "")
        done = data.get("done", False)

        if chunk:
            yield chunk

        if done:
            break
        

def answer_question_stream(client_id: str, question: str):
    question = normalize_text(question)
    if not question:
        raise ValueError("Question cannot be empty.")

    matched_chunks = search_relevant_chunks(client_id, question)
    prompt = build_prompt(question, matched_chunks)

    for chunk in ollama_generate_stream(prompt):
        yield chunk