import { describe, expect, it } from 'vitest';

import { ApiError, buildQueryBody, effectiveEnhanced, errorMessage, imageUrl } from './api';

describe('buildQueryBody', () => {
  it('builds_query_body', () => {
    expect(buildQueryBody({ text: '容量水位', enhanced: true })).toEqual({
      text: '容量水位',
      collection: 'default',
      enhanced: true,
      min_score: 0,
    });
  });

  it('omits_empty_filters', () => {
    // 空过滤条件必须"不发"，而不是发 null：发 null 会被后端当成一次过滤
    const body = buildQueryBody({
      text: '',
      enhanced: false,
      fileId: null,
      blockType: null,
      limit: 5,
      minScore: 0.5,
    });
    expect(body).toEqual({
      text: '',
      collection: 'default',
      enhanced: false,
      limit: 5,
      min_score: 0.5,
    });
    expect('file_id' in body).toBe(false);
    expect('block_type' in body).toBe(false);
  });

  it('filters_only_uses_single_stage', () => {
    // 只选过滤条件时（没有词）增强必须降级：两阶段检索没有查询向量，后端会 400
    const body = buildQueryBody({ text: '   ', enhanced: true, blockType: 'image' });
    expect(body.enhanced).toBe(false);
    expect(body.block_type).toBe('image');
    expect(effectiveEnhanced('容量水位', true)).toBe(true);
    expect(effectiveEnhanced('', true)).toBe(false);
    expect(effectiveEnhanced('容量水位', false)).toBe(false);
  });

  it('keeps_real_filters', () => {
    const body = buildQueryBody({
      text: '',
      enhanced: false,
      fileId: 'f1',
      blockType: 'image',
    });
    expect(body.file_id).toBe('f1');
    expect(body.block_type).toBe('image');
  });
});

describe('imageUrl', () => {
  it('image_url_uses_origin', () => {
    expect(imageUrl('/api/user/nodes/n1/images/0?collection=default', 'http://10.0.0.5:8001')).toBe(
      'http://10.0.0.5:8001/api/user/nodes/n1/images/0?collection=default',
    );
  });

  it('keeps_absolute_url', () => {
    const absolute = 'https://example.com/x.png';
    expect(imageUrl(absolute, 'http://10.0.0.5:8001')).toBe(absolute);
  });
});

describe('errorMessage', () => {
  it('maps_error_message', () => {
    expect(errorMessage(new ApiError(404, '未找到集合: default'))).toBe('未找到集合: default');
    expect(errorMessage(new Error('网络断了'))).toBe('网络断了');
    expect(errorMessage('随便什么')).toBe('未知错误');
  });
});
