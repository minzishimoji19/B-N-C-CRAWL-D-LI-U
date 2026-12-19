// Pure helpers for resolving CGV movie trailer sources (YouTube or direct video)

const YOUTUBE_ID_RE = /^[a-zA-Z0-9_-]{11}$/;

export function extractYouTubeVideoId(rawUrl) {
  const input = String(rawUrl || '').trim();
  if (!input) return '';
  if (YOUTUBE_ID_RE.test(input)) return input;

  try {
    const url = new URL(input.startsWith('//') ? `https:${input}` : input);
    const host = url.hostname.replace(/^www\./i, '').toLowerCase();

    if (host === 'youtu.be') {
      const seg = url.pathname.split('/').filter(Boolean)[0] || '';
      return YOUTUBE_ID_RE.test(seg) ? seg : '';
    }

    if (
      host === 'youtube.com' ||
      host === 'm.youtube.com' ||
      host === 'youtube-nocookie.com'
    ) {
      const vParam = url.searchParams.get('v');
      if (vParam && YOUTUBE_ID_RE.test(vParam)) return vParam;

      const parts = url.pathname.split('/').filter(Boolean);
      if (parts.length >= 2 && ['embed', 'shorts', 'live', 'v'].includes(parts[0])) {
        const candidate = parts[1];
        if (YOUTUBE_ID_RE.test(candidate)) return candidate;
      }
    }
  } catch {
    const match = input.match(/(?:v=|\/embed\/|\/shorts\/|youtu\.be\/)([a-zA-Z0-9_-]{11})/);
    if (match?.[1]) return match[1];
  }

  return '';
}

export function buildYouTubeEmbedUrl(videoId) {
  if (!videoId) return '';
  const params = new URLSearchParams({
    autoplay: '1',
    mute: '1',
    controls: '0',
    rel: '0',
    modestbranding: '1',
    playsinline: '1',
    loop: '1',
    playlist: videoId,
    enablejsapi: '1',
  });
  if (typeof window !== 'undefined' && window.location?.origin) {
    params.set('origin', window.location.origin);
  }
  return `https://www.youtube.com/embed/${videoId}?${params.toString()}`;
}

export function parseTrailerSource(rawUrl) {
  const input = String(rawUrl || '').trim();
  if (!input) return null;

  const videoId = extractYouTubeVideoId(input);
  if (videoId) {
    return {
      kind: 'youtube',
      videoId,
      embedUrl: buildYouTubeEmbedUrl(videoId),
    };
  }

  if (/\.(mp4|webm|m4v)(\?|#|$)/i.test(input)) {
    return {
      kind: 'video',
      url: input.startsWith('//') ? `https:${input}` : input,
    };
  }

  return null;
}
