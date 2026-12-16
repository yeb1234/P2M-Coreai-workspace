import { describe, expect, it } from 'vitest';
import { linkMentionedVideos, renderAssistantMarkdown } from '../lib/chatVideoLinks';

describe('聊天正文视频链接', () => {
  it('把命中的《视频标题》渲染成可点链接并带上起始秒', () => {
    const html = renderAssistantMarkdown(
      '1. 《27：对你的上级，做到4点职业准则》 2:50-8:03\n2. 《30：加班，对于菜鸟不是坏事》',
      [
        { text: '《27：对你的上级，做到4点职业准则》', video_id: 46366 },
        { text: '《30：加班，对于菜鸟不是坏事》', video_id: 46635 },
      ],
      [
        { video_id: 46366, start_sec: 170 },
        { video_id: 46366, start_sec: 200 },
        { video_id: 46635, start_sec: 196 },
      ],
    );
    expect(html).toContain('data-video-id="46366"');
    expect(html).toContain('data-start-sec="170"');
    expect(html).toContain('data-video-id="46635"');
    expect(html).toContain('data-start-sec="196"');
    expect(html).toContain('class="ai-video-link"');
    expect(html).not.toContain('data-start-sec="200"');
    expect(html).toContain('<li><a href="#video-46366"');
  });

  it('不误伤代码块、行内代码和已有链接里的书名号内容', () => {
    const md = [
      '看《27：对你的上级，做到4点职业准则》',
      '`《27：对你的上级，做到4点职业准则》`',
      '```',
      '《27：对你的上级，做到4点职业准则》',
      '```',
    ].join('\n\n');
    const html = renderAssistantMarkdown(md, [
      { text: '《27：对你的上级，做到4点职业准则》', video_id: 46366 },
    ]);
    const anchors = html.match(/data-video-id="46366"/g) || [];
    expect(anchors).toHaveLength(1);
    expect(html).toContain('<code>《27：对你的上级，做到4点职业准则》</code>');
    expect(html).toMatch(/<pre><code>[\s\S]*《27：对你的上级，做到4点职业准则》[\s\S]*<\/code><\/pre>/);
  });

  it('未命中的标题保持普通文字', () => {
    const html = linkMentionedVideos(
      '<p>推荐《完全不存在的课程》</p>',
      [{ text: '《27：对你的上级，做到4点职业准则》', video_id: 46366 }],
    );
    expect(html).toBe('<p>推荐《完全不存在的课程》</p>');
  });
});