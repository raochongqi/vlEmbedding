/**
 * REST 响应形状（与 `web/backend/schemas` 一一对应）。
 *
 * 这里手写而不是从 OpenAPI 生成：契约只有 8 个端点，生成器带来的构建期依赖
 * 与它的收益在这个体量上不成比例。
 */

/** 块类型过滤值。 */
export type BlockType = 'text' | 'table' | 'image' | 'mixed';

/** `GET /api/admin/files` 的单项。 */
export interface FileInfo {
  file_id: string;
  file_name: string | null;
  file_type: string | null;
  node_count: number;
  content_length: number;
  create_time: string | null;
}

/** `GET /api/admin/files/{file_id}`：在列表字段之外多一段 Markdown 原文。 */
export interface FileDetail extends FileInfo {
  content: string;
}

/** 检索结果的一项。 */
export interface QueryResult {
  score: number;
  content: string;
  node_id: string;
  file_id: string;
  file_name: string;
  node_type: string;
  block_type: string;
  breadcrumb: string;
  block_index: number;
  total_blocks: number;
  importance_score: number;
  image_count: number;
  generate_time: string;
  raw_score?: number | null;
  relevance_reason?: string;
  context_count?: number;
  /** **相对**路径（服务端刻意不替浏览器决定 origin）。 */
  image_uris: string[];
}

/** `POST /api/user/query` 的响应。 */
export interface QueryResponse {
  success: boolean;
  total: number;
  enhanced: boolean;
  results: QueryResult[];
}

/** 集合信息。`document_count` 是全局计数（文档库不按集合分区）。 */
export interface CollectionInfo {
  collection: string;
  node_count: number;
  document_count: number;
  vector_size: number;
  qdrant_url: string;
}

/** 节点详情。 */
export interface NodeDetail {
  node_id: string;
  content: string;
  images: Record<string, unknown>[];
  file_id: string;
  file_name: string;
  node_type: string;
  block_type: string;
  breadcrumb: string;
  block_index: number;
  total_blocks: number;
  importance_score: number;
  generate_time: string;
}

/** `DELETE /api/admin/files/{file_id}` 的响应。 */
export interface DeleteResult {
  success: boolean;
  removed_count: number;
  removed_document: boolean;
  message: string;
}

/** `GET /api/admin/files` 的响应。 */
export interface FileListResponse {
  success: boolean;
  files: FileInfo[];
  total: number;
}

/** 检索请求体（字段名与后端 pydantic 模型一致）。 */
export interface QueryRequestBody {
  text: string;
  collection: string;
  limit?: number;
  file_id?: string;
  block_type?: BlockType;
  enhanced: boolean;
  min_score?: number;
}
