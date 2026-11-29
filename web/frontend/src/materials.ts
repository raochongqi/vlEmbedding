/**
 * 资料表格的行模型与删除确认文案。
 *
 * 从组件里抽出来是为了可以单独测：这两处都是"悄悄算错也不报错"的地方。
 */

import { fileKind, formatDateTime, formatLength } from './format';
import type { FileInfo } from './types';

/** 资料表的一行。 */
export interface MaterialRow {
  /** 表格 key（= file_id） */
  key: string;
  fileId: string;
  fileName: string;
  kind: string;
  nodeCount: number;
  length: string;
  createdAt: string;
}

/**
 * 把接口返回的资料映射成表格行。
 *
 * @param files `GET /api/admin/files` 的 `files`
 * @returns 表格行；顺序与接口一致
 */
export function mapFileRows(files: readonly FileInfo[]): MaterialRow[] {
  return files.map((file) => ({
    key: file.file_id,
    fileId: file.file_id,
    fileName: file.file_name ?? file.file_id,
    kind: fileKind(file.file_name),
    nodeCount: file.node_count,
    length: formatLength(file.content_length),
    createdAt: formatDateTime(file.create_time),
  }));
}

/**
 * 删除确认框的正文。
 *
 * 写清"会消失多少知识块"与"原件不在本系统"：这是不可恢复的操作，
 * 确认文案是它唯一的护栏。
 *
 * @param count 选中的资料份数
 * @param blocks 这些资料合计的知识块数
 * @returns 确认框正文
 */
export function deleteConfirmText(count: number, blocks: number): string {
  return (
    `确定删除这 ${count} 份资料？它们在 AI 眼里的 ${blocks} 个知识块会一起消失，检索立刻查不到。` +
    '原件不在本系统，删除后需要重新上传。'
  );
}
