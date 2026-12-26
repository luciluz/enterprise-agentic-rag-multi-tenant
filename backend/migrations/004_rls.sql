-- Permisos por rol de base de datos (least privilege) y políticas Row Level Security (RLS).

CREATE FUNCTION app_ws() RETURNS uuid LANGUAGE sql STABLE AS
  $$ SELECT NULLIF(current_setting('app.workspace_id', true), '')::uuid $$;

CREATE FUNCTION app_role() RETURNS text LANGUAGE sql STABLE AS
  $$ SELECT NULLIF(current_setting('app.role', true), '') $$;
-- Sin setting devuelven NULL; NULL nunca matchea => deny-by-default.

-- Grants explícitos según el modelo de privilegios mínimos (§2.3)
GRANT SELECT, INSERT ON workspaces, workspace_roles TO app_api;
GRANT SELECT ON workspaces, workspace_roles TO app_worker;

GRANT SELECT, INSERT, UPDATE, DELETE ON documents TO app_api;
GRANT SELECT, UPDATE ON documents TO app_worker;

GRANT SELECT ON chunks TO app_api;
GRANT SELECT, INSERT, UPDATE, DELETE ON chunks TO app_worker;

GRANT INSERT, SELECT ON ingestion_jobs TO app_api;
GRANT SELECT, UPDATE ON ingestion_jobs TO app_worker;

GRANT SELECT, INSERT ON embedding_cache TO app_worker, app_api;

GRANT SELECT, INSERT, UPDATE, DELETE ON conversations, messages TO app_api;

GRANT USAGE, SELECT ON SEQUENCE chunks_id_seq TO app_worker;
GRANT USAGE, SELECT ON SEQUENCE ingestion_jobs_id_seq TO app_api, app_worker;
GRANT EXECUTE ON FUNCTION app_ws(), app_role() TO app_api, app_worker;

-- Activación de RLS en todas las tablas con datos por tenant / rol
ALTER TABLE documents     ENABLE ROW LEVEL SECURITY;
ALTER TABLE chunks        ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversations ENABLE ROW LEVEL SECURITY;
ALTER TABLE messages      ENABLE ROW LEVEL SECURITY;

-- documents / app_api (políticas separadas por comando para no relajar SELECT)
CREATE POLICY doc_api_select ON documents FOR SELECT TO app_api
  USING (workspace_id = app_ws() AND allowed_roles && ARRAY[app_role()]);
CREATE POLICY doc_api_insert ON documents FOR INSERT TO app_api
  WITH CHECK (workspace_id = app_ws());
CREATE POLICY doc_api_update ON documents FOR UPDATE TO app_api
  USING (workspace_id = app_ws() AND allowed_roles && ARRAY[app_role()])
  WITH CHECK (workspace_id = app_ws());
CREATE POLICY doc_api_delete ON documents FOR DELETE TO app_api
  USING (workspace_id = app_ws() AND allowed_roles && ARRAY[app_role()]);

-- documents / app_worker (aislamiento por tenant; procesa todos los roles del workspace)
CREATE POLICY doc_worker_select ON documents FOR SELECT TO app_worker
  USING (workspace_id = app_ws());
CREATE POLICY doc_worker_update ON documents FOR UPDATE TO app_worker
  USING (workspace_id = app_ws())
  WITH CHECK (workspace_id = app_ws());

-- chunks
CREATE POLICY chunk_api_select ON chunks FOR SELECT TO app_api
  USING (workspace_id = app_ws() AND allowed_roles && ARRAY[app_role()]);
CREATE POLICY chunk_worker_all ON chunks FOR ALL TO app_worker
  USING (workspace_id = app_ws())
  WITH CHECK (workspace_id = app_ws());

-- conversations y messages (atadas al rol: ADR-13)
CREATE POLICY conv_api_all ON conversations FOR ALL TO app_api
  USING (workspace_id = app_ws() AND role_key = app_role())
  WITH CHECK (workspace_id = app_ws() AND role_key = app_role());

CREATE POLICY msg_api_all ON messages FOR ALL TO app_api
  USING (workspace_id = app_ws()
         AND EXISTS (SELECT 1 FROM conversations c WHERE c.id = conversation_id))
  WITH CHECK (workspace_id = app_ws()
         AND EXISTS (SELECT 1 FROM conversations c WHERE c.id = conversation_id));
-- El EXISTS sobre conversations queda sujeto a su propia política RLS (tenant + rol).
