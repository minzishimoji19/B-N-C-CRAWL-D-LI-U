(() => {
  const pageText = () => (document.body?.textContent || '').replace(/\s+/g, ' ').trim().toLowerCase();
  const authPage = () => {
    const body = pageText();
    const title = (document.title || '').toLowerCase();
    return title.includes('login') || title.includes('đăng nhập') || body.includes('please log in') || body.includes('đăng nhập tài khoản');
  };
  if (authPage()) chrome.runtime.sendMessage({ type: 'auth-expired' });
  const URL_RE = /\/site\/([^/]+)\/seq\/([^/]+)\/dy\/(\d{8})/i;
  const urlMatch = location.pathname.match(URL_RE);
  if (!urlMatch) return;

  const [, cinemaId, sessionId, compactDate] = urlMatch;
  const showDate = `${compactDate.slice(0, 4)}-${compactDate.slice(4, 6)}-${compactDate.slice(6)}`;
  let timer;

  const text = (node) => (node?.textContent || '').replace(/\s+/g, ' ').trim();
  const numberOrNull = (value) => {
    const n = Number.parseInt(String(value || '').replace(/[^0-9]/g, ''), 10);
    return Number.isFinite(n) ? n : null;
  };
  const classifyType = (node) => {
    const raw = `${node.className} ${node.getAttribute('zone') || ''}`.toLowerCase();
    if (raw.includes('sweet') || raw.includes('seat-sw') || raw.includes('couple')) return 'SWEET_BOX';
    if (raw.includes('vip')) return 'VIP';
    if (raw.includes('standard') || raw.includes('thường')) return 'STANDARD';
    return 'UNKNOWN';
  };
  const classifyStatus = (node) => {
    const raw = String(node.className || '').toLowerCase();
    if (raw.includes('checked')) return 'HOLDING';
    if (raw.includes('disable') || raw.includes('occupied') || raw.includes('sold') || raw.includes('unavailable')) return 'SOLD';
    if (raw.includes('active')) return 'AVAILABLE';
    return 'UNKNOWN';
  };
  const hasSeatmapUnavailableNotice = () => {
    const body = text(document.body).toLowerCase();
    return (
      body.includes('the showtime will start shortly') ||
      body.includes('please book ticket at the site') ||
      body.includes('suất chiếu sẽ bắt đầu') ||
      /there are\s+\d+\s+seat\(s\) available/.test(body)
    );
  };
  const hasRequestRejectedPage = () => {
    const body = text(document.body).toLowerCase();
    const title = text(document.title).toLowerCase();
    return (
      title.includes('request rejected') ||
      body.includes('the requested url was rejected') ||
      body.includes('please consult with your administrator') ||
      body.includes('your support id is')
    );
  };
  const capture = () => {
    if (hasRequestRejectedPage()) {
      chrome.runtime.sendMessage({ type: 'crawl-blocked' });
      return;
    }
    const seats = [...document.querySelectorAll('.seat, .seat-standard, .seat-vip, [loc][price]')].map((node) => {
      const label = text(node);
      if (String(node.className || '').toLowerCase().includes('empty') || label === 'Q88') return null;
      const match = label.match(/^([A-Za-z]+)(\d+)$/);
      if (!match) return null;
      return {
        seat_id: node.getAttribute('loc') || label,
        label,
        row: match[1].toUpperCase(),
        column: Number(match[2]),
        seat_type: classifyType(node),
        status: classifyStatus(node),
        price: numberOrNull(node.getAttribute('price')),
        source_status: node.className || null,
      };
    }).filter(Boolean);
    if (!seats.length) {
      if (hasSeatmapUnavailableNotice()) {
        chrome.runtime.sendMessage({ type: 'seatmap-unavailable' });
      }
      return;
    }
    chrome.storage.local.get({ api: 'http://127.0.0.1:8000/api/v1' }, ({ api }) => {
      chrome.runtime.sendMessage({
        type: 'capture-seat-map',
        api,
        payload: {
          cinema_id: cinemaId,
          session_id: sessionId,
          show_date: showDate,
          room_label: text(document.querySelector('.ticketbox h1, .booking-title, .cinema-title')) || null,
          captured_at: new Date().toISOString(),
          seats,
        },
      });
    });
  };
  const scheduleCapture = () => { clearTimeout(timer); timer = setTimeout(capture, 1200); };
  new MutationObserver(scheduleCapture).observe(document.documentElement, { subtree: true, childList: true, attributes: true, attributeFilter: ['class', 'price'] });
  scheduleCapture();
})();
