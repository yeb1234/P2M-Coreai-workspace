import { renderMarkdown } from './markdown';

export interface MentionedVideoLink {
  text: string;
  video_id: number;
}

export interface ReferenceStartHint {
  video_id: number;
  start_sec: number;
}

/**
 * 把回答正文里的《视频标题》替换成可点视频链接。
 *
 * 只处理正文文本节点：代码块、行内代码和已有链接里的《...》保持原样。
 * 旧实现直接对渲染后的 HTML 做整串 replace，既会误伤代码示例，也会因
 * 标签替换导致 DOM 被反复破坏。
 */
export function linkMentionedVideos(
  html: string,
  links: MentionedVideoLink[],
  references: ReferenceStartHint[] = [],
): string {
  if (!links.length) return html;

  const map = new Map(links.map((item) => [item.text, item.video_id]));
  const startSecByVideo = new Map<number, number>();
  for (const item of references) {
    if (item.start_sec > 0 && !startSecByVideo.has(item.video_id)) {
      startSecByVideo.set(item.video_id, item.start_sec);
    }
  }

  if (typeof DOMParser === 'undefined') {
    return html.replace(/《[^》]{2,120}》/g, (raw) => {
      const videoId = map.get(raw);
      if (!videoId) return raw;
      const startSec = startSecByVideo.get(videoId);
      const startAttr = startSec ? ` data-start-sec="${startSec}"` : '';
      return `<a href="#video-${videoId}" data-video-id="${videoId}"${startAttr} class="ai-video-link">${raw}</a>`;
    });
  }

  const doc = new DOMParser().parseFromString(
    `<div id="chat-video-link-root">${html}</div>`,
    'text/html',
  );
  const root = doc.getElementById('chat-video-link-root');
  if (!root) return html;

  const walker = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const textNodes: Text[] = [];
  let current = walker.nextNode();
  while (current) {
    textNodes.push(current as Text);
    current = walker.nextNode();
  }

  for (const node of textNodes) {
    const value = node.nodeValue || '';
    if (!value.includes('《')) continue;
    if (node.parentElement?.closest('code, pre, a')) continue;

    const regex = /《[^》]{2,120}》/g;
    let match = regex.exec(value);
    if (!match) continue;

    const fragment = doc.createDocumentFragment();
    let cursor = 0;
    while (match) {
      const raw = match[0];
      const videoId = map.get(raw);
      if (videoId) {
        if (match.index > cursor) {
          fragment.appendChild(doc.createTextNode(value.slice(cursor, match.index)));
        }
        const anchor = doc.createElement('a');
        anchor.setAttribute('href', `#video-${videoId}`);
        anchor.setAttribute('data-video-id', String(videoId));
        const startSec = startSecByVideo.get(videoId);
        if (startSec) anchor.setAttribute('data-start-sec', String(startSec));
        anchor.className = 'ai-video-link';
        anchor.textContent = raw;
        fragment.appendChild(anchor);
        cursor = match.index + raw.length;
      }
      match = regex.exec(value);
    }
    if (cursor === 0) continue;
    if (cursor < value.length) {
      fragment.appendChild(doc.createTextNode(value.slice(cursor)));
    }
    node.parentNode?.replaceChild(fragment, node);
  }

  return root.innerHTML;
}

export function renderAssistantMarkdown(
  text: string,
  links: MentionedVideoLink[],
  references: ReferenceStartHint[] = [],
): string {
  return linkMentionedVideos(renderMarkdown(text), links, references);
}