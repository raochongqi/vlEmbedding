/**
 * 页面用到的常量。
 *
 * 文件类型与大小上限与后端 `web/backend/config.py` 的 `supported_file_types` /
 * `max_upload_size` 一致：这里做预检只是为了**早一点**说清楚，
 * 真正的判据仍在服务端（它拒绝时把原话显示在队列里）。
 */

/** 允许上传的扩展名（小写，不带点）。 */
export const ACCEPTED_EXTENSIONS = [
  'pdf',
  'md',
  'xlsx',
  'xls',
  'docx',
  'jpg',
  'jpeg',
  'png',
  'webp',
  'bmp',
] as const;

/** 单个文件大小上限（100 MB，与后端默认值一致）。 */
export const MAX_UPLOAD_BYTES = 100 * 1024 * 1024;

/** `<input type="file" accept>` 用的串。 */
export const ACCEPT_ATTRIBUTE = ACCEPTED_EXTENSIONS.map((ext) => `.${ext}`).join(',');
