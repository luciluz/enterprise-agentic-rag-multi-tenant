-- Tablas principales del modelo multi-tenant y trigger de sincronización de permisos.

CREATE TABLE workspaces (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  slug                text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9-]{3,48}$'),
  name                text NOT NULL,
  description         text NOT NULL DEFAULT '',
  industry            text NOT NULL DEFAULT 'general',
  accent_color        text NOT NULL DEFAULT '#6366f1',
  suggested_questions jsonb NOT NULL DEFAULT '[]',   -- [{role, text, tag}]
  is_demo             boolean NOT NULL DEFAULT false,
  created_at          timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE workspace_roles (
  workspace_id  uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
  key           text NOT NULL CHECK (key ~ '^[a-z_]{2,32}$'),
  label         text NOT NULL,
  rank          int  NOT NULL,              -- solo para ordenar en la UI, NO para autorizar
  can_manage_kb boolean NOT NULL DEFAULT false,
  color         text NOT NULL DEFAULT '#64748b',
  PRIMARY KEY (workspace_id, key)
);

CREATE TABLE documents (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id     uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
  slug             text NOT NULL,                 -- clave corta visible al LLM
  title            text NOT NULL,
  category         text NOT NULL,
  allowed_roles    text[] NOT NULL CHECK (cardinality(allowed_roles) > 0),
  confidentiality  text NOT NULL DEFAULT 'internal'
                   CHECK (confidentiality IN ('public','internal','confidential')),
  source_filename  text NOT NULL,
  mime_type        text NOT NULL,
  file_sha256      text NOT NULL,
  storage_path     text NOT NULL,
  page_count       int,
  summary          text NOT NULL DEFAULT '',
  outline          jsonb NOT NULL DEFAULT '[]',   -- [{level, title, page}]
  content_md       text,                          -- texto normalizado completo
  status           text NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending','processing','ready','failed')),
  error            text,
  chunk_count      int NOT NULL DEFAULT 0,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, slug),
  UNIQUE (workspace_id, file_sha256),
  UNIQUE (id, workspace_id)                       -- habilita FK compuesta desde chunks
);

-- Función auxiliar IMMUTABLE para construir el tsvector generado de chunks.
-- En PostgreSQL 16, array_to_string(anyarray, text) es STABLE (por tipos dependientes de GUC como timestamptz[]),
-- por lo que envolver text[] y los regconfig calificados por esquema habilita GENERATED ALWAYS AS (...) STORED.
CREATE FUNCTION build_chunk_tsv(p_section_title text, p_content text, p_codes text[])
RETURNS tsvector
LANGUAGE sql
IMMUTABLE PARALLEL SAFE
AS $$
  SELECT
    setweight(to_tsvector('public.es_unaccent'::regconfig, coalesce(p_section_title, '')), 'A') ||
    setweight(to_tsvector('public.es_unaccent'::regconfig, coalesce(p_content, '')), 'B') ||
    setweight(to_tsvector('pg_catalog.simple'::regconfig, coalesce(array_to_string(p_codes, ' '), '')), 'A')
$$;

CREATE TABLE chunks (
  id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  workspace_id     uuid NOT NULL,
  document_id      uuid NOT NULL,
  chunk_index      int  NOT NULL,
  page_start       int,
  page_end         int,
  section_path     text[] NOT NULL DEFAULT '{}',
  section_title    text NOT NULL DEFAULT '',
  block_types      text[] NOT NULL DEFAULT '{}',
  content          text NOT NULL,                 -- Markdown (tablas incluidas)
  char_start       int  NOT NULL,                 -- offsets en documents.content_md
  char_end         int  NOT NULL,
  token_estimate   int  NOT NULL,
  codes            text[] NOT NULL DEFAULT '{}',
  allowed_roles    text[] NOT NULL,               -- denormalizado (lo sincroniza un trigger)
  category         text NOT NULL,                 -- denormalizado (lo sincroniza un trigger)
  embedding        vector(768),
  embedding_model  text,
  tsv tsvector GENERATED ALWAYS AS (
        build_chunk_tsv(section_title, content, codes)
      ) STORED,
  FOREIGN KEY (document_id, workspace_id)
      REFERENCES documents(id, workspace_id) ON DELETE CASCADE,
  UNIQUE (document_id, chunk_index)
);

CREATE TABLE ingestion_jobs (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  workspace_id uuid NOT NULL,
  document_id  uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  status       text NOT NULL DEFAULT 'pending'
               CHECK (status IN ('pending','running','done','failed')),
  attempts     int  NOT NULL DEFAULT 0,
  run_after    timestamptz NOT NULL DEFAULT now(),
  last_error   text,
  locked_at    timestamptz,
  created_at   timestamptz NOT NULL DEFAULT now(),
  finished_at  timestamptz
);

CREATE TABLE embedding_cache (
  content_sha256 text NOT NULL,
  model          text NOT NULL,
  dim            int  NOT NULL,
  task_type      text NOT NULL,
  embedding      vector(768) NOT NULL,
  created_at     timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (content_sha256, model, dim, task_type)
);

CREATE TABLE conversations (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL,
  role_key     text NOT NULL,                     -- ADR-13
  title        text NOT NULL DEFAULT 'Nueva conversación',
  created_at   timestamptz NOT NULL DEFAULT now(),
  updated_at   timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (workspace_id, role_key)
      REFERENCES workspace_roles(workspace_id, key) ON DELETE CASCADE,
  UNIQUE (id, workspace_id)
);

CREATE TABLE messages (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  conversation_id uuid NOT NULL,
  workspace_id    uuid NOT NULL,
  author          text NOT NULL CHECK (author IN ('user','assistant')),
  content         text NOT NULL,
  citations       jsonb NOT NULL DEFAULT '[]',
  abstained       boolean,
  status          text NOT NULL DEFAULT 'ok'
                  CHECK (status IN ('ok','abstained','budget_exhausted','error')),
  trace           jsonb,
  usage           jsonb,
  latency_ms      int,
  created_at      timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (conversation_id, workspace_id)
      REFERENCES conversations(id, workspace_id) ON DELETE CASCADE
);

-- Sincronización de permisos y categoría de documentos hacia sus chunks.
-- Se declara SECURITY DEFINER (owner app_owner) con search_path fijo para que
-- cuando app_api actualice un documento autorizado por RLS, la propagación a chunks
-- funcione sin otorgar permisos directos de UPDATE sobre chunks a app_api.
CREATE FUNCTION sync_chunk_permissions()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
  UPDATE chunks
  SET allowed_roles = NEW.allowed_roles,
      category = NEW.category
  WHERE document_id = NEW.id;
  RETURN NEW;
END $$;

CREATE TRIGGER documents_sync_chunks
  AFTER UPDATE OF allowed_roles, category ON documents
  FOR EACH ROW EXECUTE FUNCTION sync_chunk_permissions();
