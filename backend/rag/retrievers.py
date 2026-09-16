from typing import List, Dict
from langchain_core.documents import Document
from rank_bm25 import BM25Okapi
import chromadb
import re
from chromadb.utils import embedding_functions
from sentence_transformers import CrossEncoder
import json
import os
import uuid

# A simplified wrapper for demonstration. 
# Production code would persist the DB and embed with a specific huggingface/google model.
class RRRetriever:
    def __init__(self):
        # Initialize fast embeddings to prevent Uvicorn from hanging on startup
        self.embedding_fn = embedding_functions.SentenceTransformerEmbeddingFunction(model_name="BAAI/bge-small-en-v1.5")
        
        db_path = os.path.join(os.path.dirname(__file__), "..", "..", "chroma_db")
        
        # Use a PersistentClient to avoid data loss across server restarts
        self.chroma_client = chromadb.PersistentClient(path=db_path)
        self.collection = self.chroma_client.get_or_create_collection(
            name="requirements_docs",
            embedding_function=self.embedding_fn
        )
        
        # Initialize fast Cross-Encoder (TinyBERT is only 17MB, prevents startup freeze)
        self.reranker = CrossEncoder("cross-encoder/ms-marco-TinyBERT-L-2-v2")
        
        self.parent_store_path = os.path.join(os.path.dirname(__file__), "..", "..", "parent_docs.json")
        self.parent_documents: Dict[str, Document] = {}
        if os.path.exists(self.parent_store_path):
            with open(self.parent_store_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                for pid, doc_dict in data.items():
                    self.parent_documents[pid] = Document(page_content=doc_dict["page_content"], metadata=doc_dict["metadata"])
        
        self.documents: List[Document] = []
        self.bm25_indices: Dict[str, BM25Okapi] = {}
        
        # Reconstruct self.documents from persistent Chroma on startup
        chroma_data = self.collection.get()
        if chroma_data and chroma_data['ids']:
            combined = zip(chroma_data['ids'], chroma_data['documents'], chroma_data['metadatas'])
            # No sorting needed since we map by chunk_id instead of array index
            for doc_id, text, meta in combined:
                self.documents.append(Document(page_content=text, metadata=meta))
                
            # Rebuild BM25 specifically for the affected domains
            domains_affected = set(d.metadata.get("technical_domain", "general") for d in self.documents)
            for domain in domains_affected:
                domain_docs = [d for d in self.documents if d.metadata.get("technical_domain", "general") == domain]
                if domain_docs:
                    tokenized_corpus = [re.findall(r'\b[\w.-]+\b', doc.page_content.lower()) for doc in domain_docs]
                    self.bm25_indices[domain] = BM25Okapi(tokenized_corpus)

    def add_documents(self, docs: List[Document]):
        new_parents = False
        filterable_docs = []
        for d in docs:
            if d.metadata.get("type") == "parent_chunk":
                self.parent_documents[d.metadata["chunk_id"]] = d
                new_parents = True
            else:
                filterable_docs.append(d)
                
        if new_parents:
            with open(self.parent_store_path, 'w', encoding='utf-8') as f:
                serializable = {pid: {"page_content": p.page_content, "metadata": p.metadata} for pid, p in self.parent_documents.items()}
                json.dump(serializable, f)
                
        docs = filterable_docs
        
        # Track start index for global ID mapping
        self.documents.extend(docs)
        
        # Ensure all docs have a stable chunk_id before inserting to Chroma
        for d in docs:
            if "chunk_id" not in d.metadata:
                d.metadata["chunk_id"] = f"unknown_{uuid.uuid4()}"
                
        # Add to Chroma (Dense)
        docs_text = [d.page_content for d in docs]
        ids = [d.metadata["chunk_id"] for d in docs]
        metadatas = [d.metadata for d in docs]
        
        self.collection.add(
            documents=docs_text,
            metadatas=metadatas,
            ids=ids
        )
        
        # Identify which domains these new documents belong to
        domains_affected = set(d.metadata.get("technical_domain", "general") for d in docs)
        
        # Rebuild BM25 specifically for the affected domains
        for domain in domains_affected:
            domain_docs = [d for d in self.documents if d.metadata.get("technical_domain", "general") == domain]
            if domain_docs:
                tokenized_corpus = [re.findall(r'\b[\w.-]+\b', doc.page_content.lower()) for doc in domain_docs]
                self.bm25_indices[domain] = BM25Okapi(tokenized_corpus)

    @staticmethod
    def _clean_search_query(query: str) -> str:
        """Strips agent workflow action prompts and meta-instructions from user query to produce a clean search topic."""
        action_phrases = [
            r"\belicit\s+and\s+extract\s+all\s+formal\s+requirements\s+from\s+(the\s+)?",
            r"\belicit\s+and\s+extract\s+(all\s+)?(formal\s+)?requirements\s+(from\s+)?",
            r"\bextract\s+all\s+formal\s+requirements\s+from\s+(the\s+)?",
            r"\bgenerate\s+(the\s+)?requirements?\s+specifications?\b",
            r"\bgenerate\s+specifications?\b",
            r"\bgenerate\s+test\s+cases\b",
            r"\bextract\s+(all\s+)?(formal\s+)?requirements\s+from\s+",
            r"\belicit\s+(all\s+)?requirements\s+from\s+",
            r"\banalyze\s+(the\s+)?(extracted\s+)?requirements?\b",
            r"\bperform\s+analysis\b",
            r"\bassess\s+(the\s+)?impact\b",
        ]
        cleaned = query
        for pat in action_phrases:
            cleaned = re.sub(pat, "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"[,;]+", " ", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" ")
        return cleaned if len(cleaned) >= 3 else query

    def retrieve(self, query: str, technical_domain: str = "general", top_k: int = 5, k_rrf: int = 60) -> List[Document]:
        """
        Reciprocal Rank Fusion (RRF) Retriever explicitly scoped to a Technical Domain.
        """
        # Filter documents for this specific domain
        domain_docs = [d for d in self.documents if d.metadata.get("technical_domain", "general") == technical_domain]
        if not domain_docs:
            return []

        search_query = self._clean_search_query(query)

        # 1. Sparse Search (Domain-Specific BM25)
        tokenized_query = re.findall(r'\b[\w.-]+\b', search_query.lower())
        bm25 = self.bm25_indices.get(technical_domain)
        if not bm25:
            return []
            
        bm25_scores = bm25.get_scores(tokenized_query)
        
        # Create mapping of domain_doc index -> bm25 rank (1-indexed)
        bm25_ranked_indices = sorted(range(len(bm25_scores)), key=lambda i: bm25_scores[i], reverse=True)[:50]
        bm25_rank_map = {idx: rank + 1 for rank, idx in enumerate(bm25_ranked_indices)}

        # 2. Dense Search (Chroma Metadata Filtering)
        chroma_results = self.collection.query(
            query_texts=[search_query],
            n_results=min(50, len(domain_docs)), # Fetch only top 50 to prevent latency explosion
            where={"technical_domain": technical_domain}
        )
        
        chroma_ids = chroma_results['ids'][0] if chroma_results['ids'] else []
        
        # Map Chroma's global chunk_ids back to the local domain_docs array index
        dense_rank_map = {}
        chunk_id_to_domain_idx = {d.metadata.get("chunk_id"): i for i, d in enumerate(domain_docs)}
        
        for rank, doc_id in enumerate(chroma_ids):
            domain_idx = chunk_id_to_domain_idx.get(doc_id)
            if domain_idx is not None:
                dense_rank_map[domain_idx] = rank + 1

        # 3. RRF Merge on Candidate Union
        rrf_scores = {}
        candidate_indices = set(bm25_rank_map.keys()).union(set(dense_rank_map.keys()))
        
        # Check for target use case / domain focus keywords in query
        query_lower = query.lower()
        focus_terms = [t for t in ["kuka", "pal", "use case 1", "use case 2", "use case 3", "component analysis", "sequence analysis", "runtime monitoring"] if t in query_lower]
        
        # We penalize documents that didn't appear in the top 50 of a retriever with a rank of 1000
        DEFAULT_RANK = 1000 
        
        for idx in candidate_indices:
            bm25_rank = bm25_rank_map.get(idx, DEFAULT_RANK)
            dense_rank = dense_rank_map.get(idx, DEFAULT_RANK)
            
            # Base RRF Score
            rrf_score = (1.0 / (k_rrf + bm25_rank)) + (1.0 / (k_rrf + dense_rank))
            
            # Apply Metadata & Domain Relevance Weighting Boosts
            doc = domain_docs[idx]
            text_lower = doc.page_content.lower()
            weight = 1.0
            
            if focus_terms:
                matches = sum(1 for term in focus_terms if term in text_lower)
                if matches > 0:
                    weight *= (1.0 + 0.6 * matches)
                # De-prioritize generic tool architecture when querying specific use cases
                if "6.9.6 component requirements" in text_lower or "6.9.3 components inputs/outputs" in text_lower:
                    weight *= 0.3
            else:
                if doc.metadata.get("section_type", "").lower() == "requirements":
                    weight *= 1.2  # 20% boost for general requirements queries
            
            if doc.metadata.get("status", "").lower() == "verified":
                weight *= 1.1
                
            if doc.metadata.get("is_latest_version") is True:
                weight *= 1.1
                
            rrf_scores[idx] = rrf_score * weight

        # 4. Top-N Selection for Reranking (Get candidates)
        top_n = max(top_k * 4, 20)
        top_indices = sorted(rrf_scores, key=rrf_scores.get, reverse=True)[:top_n]
        candidate_docs = [domain_docs[i] for i in top_indices]
        
        if not candidate_docs:
            return []

        # 5. Cross-Encoder Reranking
        pairs = [[search_query, doc.page_content] for doc in candidate_docs]
        rerank_scores = self.reranker.predict(pairs)
        
        # Adjust rerank score with focus terms to ensure narrative use case descriptions rank above generic boilerplate
        adjusted_results = []
        for score, doc in zip(rerank_scores, candidate_docs):
            text_lower = doc.page_content.lower()
            adj_score = float(score)
            if focus_terms:
                matches = sum(1 for term in focus_terms if term in text_lower)
                if matches > 0:
                    adj_score += (0.5 * matches)
                if "6.9.6 component requirements" in text_lower or "6.9.3 components inputs/outputs" in text_lower:
                    adj_score -= 3.0
            adjusted_results.append((adj_score, doc))
            
        # Sort candidates by adjusted reranker score
        reranked_results = sorted(adjusted_results, key=lambda x: x[0], reverse=True)
        
        # 6. Parent Swap, Multi-Page Expansion, and Deduplication
        final_results = []
        seen_parents = set()
        parent_metadata_map = {}
        MAX_PARENTS = max(top_k + 2, 6)
        
        for score, child_doc in reranked_results:
            parent_id = child_doc.metadata.get("parent_id")
            child_info = {
                "child_id": child_doc.metadata.get("chunk_id", "unknown"),
                "excerpt": child_doc.page_content,
                "rerank_score": float(score)
            }
            
            if not parent_id or parent_id not in self.parent_documents:
                # Table chunk or missing parent, include directly
                if len(final_results) < top_k:
                    final_results.append(child_doc)
                continue
                
            if parent_id not in seen_parents:
                if len(seen_parents) >= MAX_PARENTS:
                    continue
                seen_parents.add(parent_id)
                parent_doc = self.parent_documents[parent_id]
                cloned_parent = Document(
                    page_content=parent_doc.page_content,
                    metadata=parent_doc.metadata.copy()
                )
                final_results.append(cloned_parent)
                parent_metadata_map[parent_id] = []
                
                # Context Continuity: If this parent is part of a numbered multi-page section,
                # also include the adjacent continuation parents if available
                try:
                    p_prefix, p_num = parent_id.rsplit("_", 1)
                    num_val = int(p_num)
                    for offset in [1, 2, 3]:
                        next_p_id = f"{p_prefix}_{num_val + offset}"
                        if next_p_id in self.parent_documents and next_p_id not in seen_parents and len(seen_parents) < MAX_PARENTS:
                            seen_parents.add(next_p_id)
                            next_p_doc = self.parent_documents[next_p_id]
                            final_results.append(Document(
                                page_content=next_p_doc.page_content,
                                metadata=next_p_doc.metadata.copy()
                            ))
                            parent_metadata_map[next_p_id] = []
                except Exception:
                    pass
                
            if parent_id not in parent_metadata_map:
                parent_metadata_map[parent_id] = []
            parent_metadata_map[parent_id].append(child_info)
            
        # Inject the aggregated trigger excerpts back into the cloned parent metadata
        for res in final_results:
            p_id = res.metadata.get("chunk_id")
            if p_id in parent_metadata_map:
                res.metadata["trigger_excerpts"] = parent_metadata_map[p_id]
                
        return final_results

# Global Singleton instance
rrf_retriever = RRRetriever()
