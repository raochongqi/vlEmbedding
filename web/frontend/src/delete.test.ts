import { describe, expect, it } from 'vitest';

import { deleteConfirmText } from './materials';

describe('deleteConfirmText', () => {
  it('confirm_text_counts_blocks', () => {
    const text = deleteConfirmText(2, 172);
    expect(text).toContain('这 2 份资料');
    expect(text).toContain('172 个知识块');
    expect(text).toContain('原件不在本系统');
  });
});
