import { describe, expect, it } from 'vitest';

import { mapFileRows } from './materials';

describe('mapFileRows', () => {
  it('maps_file_rows', () => {
    const rows = mapFileRows([
      {
        file_id: 'f1',
        file_name: '技术白皮书.pdf',
        file_type: 'pdf',
        node_count: 128,
        content_length: 2_400_000,
        create_time: '2026-11-20T14:32:00',
      },
      {
        file_id: 'f2',
        file_name: null,
        file_type: null,
        node_count: 0,
        content_length: 0,
        create_time: null,
      },
    ]);

    expect(rows[0]).toEqual({
      key: 'f1',
      fileId: 'f1',
      fileName: '技术白皮书.pdf',
      kind: 'PDF',
      nodeCount: 128,
      length: '2.3 MB',
      createdAt: '2026-11-20 14:32',
    });
    // 没有文件名时退回 file_id，不能让表格出现空白行
    expect(rows[1].fileName).toBe('f2');
    expect(rows[1].kind).toBe('FILE');
    expect(rows[1].createdAt).toBe('—');
  });
});
