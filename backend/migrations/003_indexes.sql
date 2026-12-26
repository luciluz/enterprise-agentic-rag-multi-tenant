-- Índices vectoriales (HNSW), FTS/arrays (GIN) y operativos (B-Tree).

CREATE INDEX chunks_embedding_hnsw ON chunks
  USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);
CREATE INDEX chunks_tsv_gin           ON chunks USING gin (tsv);
CREATE INDEX chunks_allowed_roles_gin ON chunks USING gin (allowed_roles);
CREATE INDEX chunks_codes_gin         ON chunks USING gin (codes);
CREATE INDEX chunks_ws_doc_idx        ON chunks (workspace_id, document_id, chunk_index);
CREATE INDEX documents_ws_idx         ON documents (workspace_id, status);
CREATE INDEX jobs_pending_idx         ON ingestion_jobs (run_after) WHERE status = 'pending';
CREATE INDEX conv_ws_role_idx         ON conversations (workspace_id, role_key, updated_at DESC);
CREATE INDEX messages_conv_idx        ON messages (conversation_id, created_at);
