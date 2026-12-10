/** Connections, schema browsing and the schema diagram: /api/connections (types mirror backend/app/schemas). */

import { json, request, seg, inProject, withProject } from "./http.ts";


export type DbType = "postgresql" | "mysql";

export const DEFAULT_PORTS: Record<DbType, number> = { postgresql: 5432, mysql: 3306 };

export type ExtraOptions = Record<string, unknown>;

/** A saved connection as returned by the API. Never contains the password. */
export type Connection = {
  id: number;
  /** The project it belongs to (null: the built-in Uploads connection). */
  project_id?: number | null;
  name: string;
  db_type: DbType;
  host: string;
  port: number;
  database: string;
  username: string;
  /** Whether a password is saved. The password itself is never returned. */
  has_password: boolean;
  extra: ExtraOptions | null;
  /** "uploads": the built-in Uploads connection (managed by Vita: no edit / delete). */
  builtin?: string | null;
  created_at: string;
  updated_at: string;
};

/**
 * Password rules (same for save and test):
 * - clear_password: true -> no password
 * - non-empty password   -> use this password
 * - empty password       -> keep the saved one (on create: no password)
 */
export type ConnectionFields = {
  db_type: DbType;
  host: string;
  port: number;
  database: string;
  username: string;
  password: string;
  clear_password: boolean;
  extra: ExtraOptions | null;
};

/** Example "extra options" per database type; both are real driver arguments. */
export const EXTRA_OPTIONS_EXAMPLES: Record<DbType, string> = {
  postgresql: '{"sslmode": "require"}',
  mysql: '{"ssl_ca": "/path/to/ca.pem"}',
};

export type ConnectionInput = ConnectionFields & { name: string };

export type TestResult = { ok: boolean; error: string | null };

export type TableInfo = { name: string; type: "table" | "view" };

export type ColumnInfo = {
  name: string;
  type: string;
  nullable: boolean;
  primary_key: boolean;
};

// ---------- connections ----------

export const listConnections = () => request<Connection[]>(withProject("/api/connections"));

export const getConnection = (id: number) => request<Connection>(`/api/connections/${id}`);

export const createConnection = (input: ConnectionInput) =>
  request<Connection>("/api/connections", { method: "POST", body: json(inProject(input)) });

/** An empty password keeps the saved one. */
export const updateConnection = (id: number, input: ConnectionInput) =>
  request<Connection>(`/api/connections/${id}`, { method: "PUT", body: json(input) });

export const deleteConnection = (id: number) =>
  request<void>(`/api/connections/${id}`, { method: "DELETE" });

/** Test details without saving. With `connectionId` and an empty password, the saved password is used. */
export const testConnectionDetails = (fields: ConnectionFields, connectionId?: number) =>
  request<TestResult>("/api/connections/test", {
    method: "POST",
    body: json({ ...fields, connection_id: connectionId ?? null }),
  });

export const testSavedConnection = (id: number) =>
  request<TestResult>(`/api/connections/${id}/test`, { method: "POST" });

export const listSchemas = (id: number) => request<string[]>(withProject(`/api/connections/${id}/schemas`));

export const listTables = (id: number, schema: string) =>
  request<TableInfo[]>(withProject(`/api/connections/${id}/schemas/${seg(schema)}/tables`));

export const listColumns = (id: number, schema: string, table: string) =>
  request<ColumnInfo[]>(
    withProject(`/api/connections/${id}/schemas/${seg(schema)}/tables/${seg(table)}/columns`),
  );

export type DiagramColumn = { name: string; type: string; nullable: boolean; primary_key: boolean; foreign_key: boolean };
export type DiagramTable = { name: string; type: "table" | "view"; columns: DiagramColumn[] };
export type DiagramForeignKey = {
  name: string | null;
  table: string;
  columns: string[];
  referred_schema: string;
  referred_table: string;
  referred_columns: string[];
  /** Not declared in the database: guessed from column names (Part 17, frontend only). */
  suggested?: boolean;
};
export type SchemaDiagram = { schema_name: string; tables: DiagramTable[]; foreign_keys: DiagramForeignKey[]; truncated: boolean };

/** Tables, columns and foreign keys of one schema (the Browse page's diagram). */
export const getSchemaDiagram = (id: number, schema: string, signal?: AbortSignal) =>
  request<SchemaDiagram>(withProject(`/api/connections/${id}/schemas/${seg(schema)}/diagram`), { signal });
