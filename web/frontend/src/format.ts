/**
 * 展示用的格式化：字节数、原文长度、时间、文件类型。
 *
 * 全部是纯函数，脱离浏览器可测。
 */

/**
 * 字节数转人类可读。
 *
 * @param bytes 字节数
 * @returns 例如 `2.4 MB`；小于 1 KB 时是 `512 B`
 */
export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/**
 * 原文长度（字符数）转人类可读。
 *
 * 资料表里的"原文长度"来自后端的 `content_length`，它是解析出来的 Markdown 字符数，
 * **不是**上传文件的字节数——所以这一列不叫"大小"。
 *
 * @param chars 字符数
 * @returns 例如 `18 KB`
 */
export function formatLength(chars: number): string {
  return formatBytes(chars);
}

/**
 * ISO 时间转 `YYYY-MM-DD HH:mm`。
 *
 * @param value 后端返回的时间串（可能为空）
 * @returns 可读时间；无值时为 `—`
 */
export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—';
  const normalized = value.includes('T') ? value : value.replace(' ', 'T');
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return value;
  const pad = (n: number): string => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

/**
 * 从文件名取展示用的类型标签。
 *
 * @param name 文件名
 * @returns 大写扩展名；没有扩展名时是 `FILE`
 */
export function fileKind(name: string | null | undefined): string {
  if (!name) return 'FILE';
  const dot = name.lastIndexOf('.');
  if (dot === -1 || dot === name.length - 1) return 'FILE';
  return name.slice(dot + 1).toUpperCase();
}

/**
 * 把 Markdown 里内嵌的 base64 图片换成一行占位。
 *
 * 原文里的图片是 `data:image/...;base64,...` 内嵌的；直接塞进 DOM 会让一屏变成几 MB 字符串。
 * 需要看图请到检索结果里点缩略图。
 *
 * @param markdown 原文
 * @returns 去掉内嵌图片数据的文本
 */
export function stripEmbeddedImages(markdown: string): string {
  return markdown.replace(/!\[[^\]]*\]\(data:image\/[^)]*\)/g, '（图片已省略，请在检索结果中查看）');
}

/**
 * 侧栏底部要显示的内容。
 *
 * 读不到清单时**不能**退化成「0 份资料」——那会被读成「库是空的」，
 * 而实际情况是「不知道」。这一句是这三个视图里唯一还在骗人的地方，所以单独拎出来测。
 *
 * @param unavailable 资料清单是否读取失败
 * @param fileCount 资料份数
 * @param nodeCount 知识块数
 * @param vectorSize 向量维度
 * @returns 每项一行的统计文案
 */
export function siderStats(
  unavailable: boolean,
  fileCount: number,
  nodeCount: number,
  vectorSize: number,
): string[] {
  return unavailable ? ['读不到资料清单'] : libraryStats(fileCount, nodeCount, vectorSize);
}

/**
 * 检索结果为空时给用户的那句话。
 *
 * 空结果不等于出错：库是空的、或说法与资料对不上，都落在这一句上，
 * 所以它必须同时给出「换个说法」与「先传资料」两个动作。
 *
 * @param total 结果条数
 * @returns 条数为 0 时的说明；有结果时返回空串（调用方据此决定是否显示空态）
 */
export function resultEmptyText(total: number): string {
  return total === 0 ? '没有找到相关内容。换个说法，或者先把资料传进来。' : '';
}

/**
 * 侧栏底部的库统计（每项一行，与设计件一致）。
 *
 * @param fileCount 资料份数
 * @param nodeCount 知识块数
 * @param vectorSize 向量维度（取不到时为 0）
 * @returns 例如 `['5 份资料', '332 个知识块', '512 维']`
 */
export function libraryStats(
  fileCount: number,
  nodeCount: number,
  vectorSize: number,
): string[] {
  const lines = [`${fileCount} 份资料`];
  if (nodeCount > 0) lines.push(`${nodeCount} 个知识块`);
  if (vectorSize > 0) lines.push(`${vectorSize} 维`);
  return lines;
}
