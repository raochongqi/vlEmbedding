/**
 * REST 客户端：页面与后端之间**唯一**的通道。
 *
 * 所有调用都用同源相对路径（`/api/...`）：页面由 `web/backend` 托管在同一个 origin 上，
 * 所以既不需要 CORS，也不需要一份"后端地址"配置。反向代理改了前缀时，只改这里的 `API_PREFIX`。
 */

import { parseSseBuffer, parseUploadEvent, type UploadEvent } from './sse';
import type {
  BlockType,
  CollectionInfo,
  DeleteResult,
  FileDetail,
  FileListResponse,
  FileInfo,
  NodeDetail,
  QueryRequestBody,
  QueryResponse,
} from './types';

/** 接口前缀（与后端 `EMBEDDING_API_PREFIX` 的默认值一致）。 */
const API_PREFIX = '/api';

/** 页面操作的唯一集合：界面里没有"集合"这个概念（CLI 与 MCP 仍可指定别的）。 */
export const DEFAULT_COLLECTION = 'default';

/** 带 HTTP 状态码的接口错误。 */
export class ApiError extends Error {
  readonly status: number;

  /**
   * @param status HTTP 状态码
   * @param message 服务端 `detail` 原文，取不到时是状态码文案
   */
  constructor(status: number, message: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

/**
 * 把任意异常转成一句能给用户看的话。
 *
 * @param error 捕获到的异常
 * @returns 服务端原话（有的话），否则是异常消息
 */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error && error.message) return error.message;
  return '未知错误';
}

/**
 * 取服务端错误文案：FastAPI 用 `{"detail": "..."}` 表达 4xx/5xx。
 *
 * @param response 非 2xx 响应
 * @returns 可展示的文案
 */
async function readErrorDetail(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown; message?: unknown };
    const detail = body.detail ?? body.message;
    if (typeof detail === 'string' && detail.trim() !== '') return detail;
  } catch {
    // 非 JSON（例如反代返回的 HTML 错误页）：退回状态码文案
  }
  return `服务返回 ${response.status}`;
}

/**
 * 发一个 JSON 请求并解析响应。
 *
 * @param path 相对路径（含前缀）
 * @param init fetch 参数
 * @returns 解析后的响应体
 * @throws ApiError 非 2xx
 */
async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) throw new ApiError(response.status, await readErrorDetail(response));
  return (await response.json()) as T;
}

/**
 * 资料清单。
 *
 * @param collection 集合名
 * @param signal 取消信号
 * @returns 资料数组
 */
export async function listFiles(
  collection: string = DEFAULT_COLLECTION,
  signal?: AbortSignal,
): Promise<FileInfo[]> {
  const body = await requestJson<FileListResponse>(
    `${API_PREFIX}/admin/files?collection=${encodeURIComponent(collection)}`,
    { signal },
  );
  return body.files;
}

/**
 * 资料详情（含 Markdown 原文）。
 *
 * @param fileId 资料 ID
 * @param collection 集合名
 * @param signal 取消信号
 * @returns 详情
 */
export async function getFile(
  fileId: string,
  collection: string = DEFAULT_COLLECTION,
  signal?: AbortSignal,
): Promise<FileDetail> {
  return requestJson<FileDetail>(
    `${API_PREFIX}/admin/files/${encodeURIComponent(fileId)}?collection=${encodeURIComponent(collection)}`,
    { signal },
  );
}

/**
 * 删一份资料（向量与原文一起删，二者在服务端是完整绑定的）。
 *
 * @param fileId 资料 ID
 * @param collection 集合名
 * @returns 删除结果
 */
export async function deleteFile(
  fileId: string,
  collection: string = DEFAULT_COLLECTION,
): Promise<DeleteResult> {
  return requestJson<DeleteResult>(
    `${API_PREFIX}/admin/files/${encodeURIComponent(fileId)}?collection=${encodeURIComponent(collection)}`,
    { method: 'DELETE' },
  );
}

/**
 * 集合信息；集合不存在（空库）时返回 null。
 *
 * 后端刻意用 404 表达"这个集合不存在"（免得"集合名拼错"长得像"库里没有相关内容"），
 * 页面把 404 收敛成"空库"，不当错误处理。
 *
 * @param collection 集合名
 * @param signal 取消信号
 * @returns 集合信息或 null
 */
export async function getCollectionInfo(
  collection: string = DEFAULT_COLLECTION,
  signal?: AbortSignal,
): Promise<CollectionInfo | null> {
  try {
    return await requestJson<CollectionInfo>(
      `${API_PREFIX}/user/collections/${encodeURIComponent(collection)}`,
      { signal },
    );
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

/**
 * 节点详情。
 *
 * @param nodeId 节点 ID
 * @param collection 集合名
 * @param signal 取消信号
 * @returns 节点
 */
export async function getNode(
  nodeId: string,
  collection: string = DEFAULT_COLLECTION,
  signal?: AbortSignal,
): Promise<NodeDetail> {
  return requestJson<NodeDetail>(
    `${API_PREFIX}/user/nodes/${encodeURIComponent(nodeId)}?collection=${encodeURIComponent(collection)}`,
    { signal },
  );
}

/**
 * 增强开关的**实际生效值**。
 *
 * 只选过滤条件（没有词、没有图）时必须走单阶段：两阶段检索要求一个查询向量，
 * 后端在没有文本时会以 400 拒绝。界面上「增强」默认开着，所以这里替用户降级，
 * 而不是把一个必然失败的请求发出去。
 *
 * @param text 查询文本
 * @param enhanced 界面开关的位置
 * @returns 实际是否走两阶段检索
 */
export function effectiveEnhanced(text: string, enhanced: boolean): boolean {
  return enhanced && text.trim() !== '';
}

/** 检索表单（界面上的输入）。 */
export interface QueryForm {
  text: string;
  fileId?: string | null;
  blockType?: BlockType | null;
  enhanced: boolean;
  limit?: number;
  minScore?: number;
}

/**
 * 由表单拼出请求体。
 *
 * 空过滤条件**不发送**（发 `null` 会被后端当成"要按 null 过滤"），
 * 这是"只按条件浏览"这条路径的前提。
 *
 * @param form 表单值
 * @param collection 集合名
 * @returns 请求体
 */
export function buildQueryBody(
  form: QueryForm,
  collection: string = DEFAULT_COLLECTION,
): QueryRequestBody {
  const body: QueryRequestBody = {
    text: form.text,
    collection,
    enhanced: effectiveEnhanced(form.text, form.enhanced),
  };
  if (form.limit !== undefined) body.limit = form.limit;
  if (form.fileId) body.file_id = form.fileId;
  if (form.blockType) body.block_type = form.blockType;
  // 增强模式默认 0（不丢结果）；"只看高相关"才由用户抬到 0.5
  body.min_score = form.minScore ?? 0;
  return body;
}

/**
 * 检索。
 *
 * @param form 表单值
 * @param collection 集合名
 * @param signal 取消信号
 * @returns 检索响应
 */
export async function queryKnowledge(
  form: QueryForm,
  collection: string = DEFAULT_COLLECTION,
  signal?: AbortSignal,
): Promise<QueryResponse> {
  return requestJson<QueryResponse>(`${API_PREFIX}/user/query`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(buildQueryBody(form, collection)),
    signal,
  });
}

/**
 * 把服务端返回的相对图片路径补成绝对 URL。
 *
 * 服务端只给相对路径（前端可能挂在任意 origin 或反向代理后面），补全这一步必须由浏览器做；
 * 硬编码端口会在换端口或反向代理后 404。
 *
 * @param path 服务端给的 `image_uris` 之一（相对路径，也可能已经是绝对 URL）
 * @param origin 页面 origin，例如 `window.location.origin`
 * @returns 可直接放进 `<img src>` 的地址
 */
export function imageUrl(path: string, origin: string): string {
  if (/^https?:\/\//i.test(path)) return path;
  return new URL(path, origin).toString();
}

/** 上传回调。 */
export interface UploadHandlers {
  /** 每条事件回调一次 */
  onEvent: (event: UploadEvent) => void;
  /** 取消信号 */
  signal?: AbortSignal;
}

/**
 * 入库一份文件，逐条回调进度事件。
 *
 * 失败分两种：非 2xx（此时没有事件流，抛 ApiError）与事件流里的 `error`
 * （由 `onEvent` 收到，函数正常返回）——**不能把后者当成成功**。
 *
 * @param file 待入库文件
 * @param collection 集合名
 * @param handlers 事件回调与取消信号
 * @throws ApiError 服务端直接以非 2xx 答复
 */
export async function uploadFile(
  file: File,
  collection: string = DEFAULT_COLLECTION,
  handlers: UploadHandlers,
): Promise<void> {
  const form = new FormData();
  form.append('file', file);
  form.append('collection', collection);

  const response = await fetch(`${API_PREFIX}/admin/files`, {
    method: 'POST',
    body: form,
    signal: handlers.signal,
  });

  if (!response.ok) throw new ApiError(response.status, await readErrorDetail(response));
  if (response.body === null) throw new Error('服务端没有返回事件流');

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parsed = parseSseBuffer(buffer);
    buffer = parsed.rest;
    for (const frame of parsed.frames) handlers.onEvent(parseUploadEvent(frame.data));
  }

  // 最后一条事件可能没有尾随空行
  const tail = parseSseBuffer(`${buffer}\n\n`);
  for (const frame of tail.frames) handlers.onEvent(parseUploadEvent(frame.data));
}
