import { describe, expect, it } from 'vitest';

import { parseSseBuffer, parseUploadEvent } from './sse';

describe('parseSseBuffer', () => {
  it('parses_split_events', () => {
    // 一次读取可能停在事件中间：两个块拼起来才是完整事件
    const first = 'data: {"stage":"processing","progress":0';
    const second = ',"total":1,"message":"正在处理"}\n\ndata: {"stage":"do';

    const partial = parseSseBuffer(first);
    expect(partial.frames).toEqual([]);
    expect(partial.rest).toBe(first);

    const middle = parseSseBuffer(partial.rest + second);
    expect(middle.frames).toHaveLength(1);
    expect(JSON.parse(middle.frames[0].data)).toEqual({
      stage: 'processing',
      progress: 0,
      total: 1,
      message: '正在处理',
    });

    const tail = parseSseBuffer(middle.rest + 'ne","node_count":3}\n\n');
    expect(tail.frames).toHaveLength(1);
    expect(JSON.parse(tail.frames[0].data)).toEqual({ stage: 'done', node_count: 3 });
    expect(tail.rest).toBe('');
  });

  it('ignores_heartbeat_comments', () => {
    const { frames } = parseSseBuffer(': ping\n\ndata: {"stage":"error","message":"坏了"}\n\n');
    expect(frames).toHaveLength(1);
  });

  it('joins_multi_line_data', () => {
    const { frames } = parseSseBuffer('data: {"a":1,\ndata: "b":2}\n\n');
    expect(frames[0].data).toBe('{"a":1,\n"b":2}');
  });
});

describe('parseUploadEvent', () => {
  it('rejects_unknown_stage', () => {
    expect(() => parseUploadEvent('{"stage":"weird"}')).toThrow(/未知的入库事件 stage/);
  });

  it('rejects_non_json', () => {
    expect(() => parseUploadEvent('not json')).toThrow(/不是合法 JSON/);
  });

  it('reads_done_event_fields', () => {
    const event = parseUploadEvent(
      '{"stage":"done","file_id":"f1","file_name":"a.md","file_type":"md","node_count":12}',
    );
    expect(event).toMatchObject({ stage: 'done', file_id: 'f1', node_count: 12 });
  });
});
