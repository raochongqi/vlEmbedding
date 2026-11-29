import { describe, expect, it } from 'vitest';

import {
  fileKind,
  formatBytes,
  formatDateTime,
  libraryStats,
  resultEmptyText,
  siderStats,
  stripEmbeddedImages,
} from './format';

describe('format', () => {
  it('formats_bytes', () => {
    expect(formatBytes(0)).toBe('0 B');
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(18 * 1024)).toBe('18.0 KB');
    expect(formatBytes(2.4 * 1024 * 1024)).toBe('2.4 MB');
  });

  it('formats_datetime', () => {
    expect(formatDateTime('2026-11-20 14:32:05')).toBe('2026-11-20 14:32');
    expect(formatDateTime(null)).toBe('—');
    expect(formatDateTime('不是时间')).toBe('不是时间');
  });

  it('derives_kind', () => {
    expect(fileKind('a.b.docx')).toBe('DOCX');
    expect(fileKind('noext')).toBe('FILE');
    expect(fileKind('trailing.')).toBe('FILE');
  });

  it('strips_embedded_image_data', () => {
    const markdown = '文字 ![](data:image/png;base64,AAAABBBB) 结尾';
    const stripped = stripEmbeddedImages(markdown);
    expect(stripped).not.toContain('base64');
    expect(stripped).toContain('图片已省略');
    expect(stripped).toContain('文字');
  });

  it('sider_marks_unavailable', () => {
    // 读不到清单时不能显示「0 份资料」——那会被读成「库是空的」
    expect(siderStats(true, 0, 0, 0)).toEqual(['读不到资料清单']);
    expect(siderStats(false, 2, 16, 512)).toEqual(['2 份资料', '16 个知识块', '512 维']);
  });

  it('empty_result_copy', () => {
    // 空结果不等于出错：这一句是用户唯一能看到的解释，必须同时给出两个动作
    const text = resultEmptyText(0);
    expect(text).toContain('没有找到相关内容');
    expect(text).toContain('换个说法');
    expect(text).toContain('先把资料传进来');
    expect(resultEmptyText(3)).toBe('');
  });

  it('builds_stats_lines', () => {
    expect(libraryStats(5, 332, 512)).toEqual(['5 份资料', '332 个知识块', '512 维']);
    expect(libraryStats(0, 0, 0)).toEqual(['0 份资料']);
  });
});
