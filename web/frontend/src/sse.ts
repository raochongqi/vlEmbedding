/**
 * SSE 解析（入库进度）。
 *
 * 入库是分钟级任务，后端用 `text/event-stream` 逐条推 `processing` / `done` / `error`。
 * 浏览器里 axios 拿不到响应体流，所以这一层只处理**文本到事件**的转换，
 * 网络读取留给 `api.ts`；拆开以后它可以脱离浏览器做单元测试。
 */

/** 一个已完成的 SSE 帧。 */
export interface SseFrame {
  event?: string;
  data: string;
}

/** 解析结果：完整帧 + 还没读完的半帧。 */
export interface SseParseResult {
  frames: SseFrame[];
  rest: string;
}

/**
 * 增量解析 SSE 文本。
 *
 * 调用方把每次读到的块拼到上一次的 `rest` 后面再喂进来——一次读取可能停在
 * 事件中间（`\n\n` 还没到），也可能一次读到多条事件。
 *
 * @param buffer 累计文本
 * @returns 已完整的帧，以及需要留到下次的半帧
 *
 * @example
 * parseSseBuffer('data: {"a":1}\n\ndata: {"b"');
 * // => { frames: [{ data: '{"a":1}' }], rest: 'data: {"b"' }
 */
export function parseSseBuffer(buffer: string): SseParseResult {
  const frames: SseFrame[] = [];
  let rest = buffer;

  for (;;) {
    const match = /\r?\n\r?\n/.exec(rest);
    if (match === null) break;
    const raw = rest.slice(0, match.index);
    rest = rest.slice(match.index + match[0].length);
    const frame = parseFrame(raw);
    if (frame !== null) frames.push(frame);
  }

  return { frames, rest };
}

/**
 * 解析单帧（事件块）。
 *
 * @param raw 不含结尾空行的原始块
 * @returns 帧；没有 `data` 行（例如心跳注释）时返回 null
 */
function parseFrame(raw: string): SseFrame | null {
  const dataLines: string[] = [];
  let event: string | undefined;

  for (const line of raw.split(/\r?\n/)) {
    if (line === '' || line.startsWith(':')) continue;
    const separator = line.indexOf(':');
    const field = separator === -1 ? line : line.slice(0, separator);
    let value = separator === -1 ? '' : line.slice(separator + 1);
    if (value.startsWith(' ')) value = value.slice(1);
    if (field === 'data') dataLines.push(value);
    else if (field === 'event') event = value;
  }

  if (dataLines.length === 0) return null;
  return event === undefined ? { data: dataLines.join('\n') } : { event, data: dataLines.join('\n') };
}

/** 入库事件（与 `web/backend/routers/admin.py` 的 `stage` 判别联合对应）。 */
export type UploadEvent =
  | { stage: 'processing'; progress: number; total: number; message: string }
  | {
      stage: 'done';
      progress: number;
      total: number;
      file_id: string;
      file_name: string;
      file_type: string;
      node_count: number;
      message: string;
    }
  | { stage: 'error'; message: string };

/**
 * 解析一条入库事件。
 *
 * 形状不认识时抛错而不是静默忽略：契约漂移应该看得见，
 * 否则页面会停在"进度 0%"上，看起来像卡死。
 *
 * @param data 事件的 `data` 原文
 * @returns 通过校验的事件
 * @throws Error 不是合法 JSON，或 `stage` 不认识
 */
export function parseUploadEvent(data: string): UploadEvent {
  let parsed: unknown;
  try {
    parsed = JSON.parse(data);
  } catch {
    throw new Error(`入库事件不是合法 JSON：${data.slice(0, 120)}`);
  }

  if (typeof parsed !== 'object' || parsed === null || !('stage' in parsed)) {
    throw new Error(`入库事件缺少 stage：${data.slice(0, 120)}`);
  }

  const event = parsed as Record<string, unknown>;
  const stage = event['stage'];

  if (stage === 'processing') {
    return {
      stage,
      progress: Number(event['progress'] ?? 0),
      total: Number(event['total'] ?? 1),
      message: String(event['message'] ?? ''),
    };
  }

  if (stage === 'done') {
    return {
      stage,
      progress: Number(event['progress'] ?? 1),
      total: Number(event['total'] ?? 1),
      file_id: String(event['file_id'] ?? ''),
      file_name: String(event['file_name'] ?? ''),
      file_type: String(event['file_type'] ?? ''),
      node_count: Number(event['node_count'] ?? 0),
      message: String(event['message'] ?? ''),
    };
  }

  if (stage === 'error') {
    return { stage, message: String(event['message'] ?? '入库失败') };
  }

  throw new Error(`未知的入库事件 stage：${String(stage)}`);
}
