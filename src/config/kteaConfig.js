/**
 * Cấu hình trung tâm KTEA — Dễ dàng cập nhật link liên hệ, giá tham khảo và combo tại một nơi.
 */
export const KTEA_SERVICES_URL = 'https://kteaservices.carrd.co';

export const KTEA_CONFIG = {
  brandName: 'CGV Cinema 3D',
  brandTagline: 'KTEA • Tiết kiệm đến >20%',

  // Thay bằng link Zalo OA hoặc số Zalo thật của bạn (ví dụ: https://zalo.me/0912345678)
  zaloUrl: 'https://zalo.me/0000000000',
  hotline: '0900 000 000',
  facebookUrl: 'https://facebook.com/kteaservices',
  telegramUrl: 'https://t.me/kteaservices',
  carrdUrl: KTEA_SERVICES_URL,
  servicesUrl: KTEA_SERVICES_URL,
  supportHours: '08:00 – 23:30 hàng ngày (kể cả Lễ/Tết)',

  ticketPriceReference: [
    {
      label: 'Vé 2D Thường',
      range: '49K – 119K',
      note: 'Tùy cụm rạp & khung giờ chiếu',
    },
    {
      label: 'Vé 2D VIP',
      range: '59K – 129K',
      note: 'Tùy cụm rạp & khung giờ chiếu',
    },
  ],

  combos: [
    {
      id: 'my-combo',
      name: 'MY COMBO (1B1N)',
      description: '1 Bắp lớn + 1 Nước lớn',
      price: 89000,
    },
    {
      id: 'pre-my-combo',
      name: 'PRE MY COMBO (1B1N1S)',
      description: '1 Bắp lớn + 1 Nước lớn + 1 Snack',
      price: 109000,
    },
    {
      id: 'cgv-combo',
      name: 'CGV COMBO (1B2N)',
      description: '1 Bắp lớn + 2 Nước lớn',
      price: 119000,
    },
    {
      id: 'pre-cgv-combo',
      name: 'PRE CGV COMBO (1B2N1S)',
      description: '1 Bắp lớn + 2 Nước lớn + 1 Snack',
      price: 129000,
    },
  ],

  otherServices: [
    {
      title: 'Đặt vé xem phim',
      description: 'Vé CGV 2D toàn quốc giá ưu đãi KTEA',
      url: 'https://kteaservices.carrd.co',
    },
    {
      title: 'Vay vốn, Mở thẻ & Bảo hiểm',
      description: 'Tư vấn hồ sơ tài chính nhanh gọn',
      url: 'https://kteaservices.carrd.co',
    },
    {
      title: 'Rút thẻ tín dụng & Ví trả sau',
      description: 'Hỗ trợ đáo hạn, phí minh bạch',
      url: 'https://kteaservices.carrd.co',
    },
    {
      title: 'Kèm Piano Hà Nội',
      description: 'Lớp học Piano 1-1 cơ bản đến nâng cao',
      url: 'https://kteaservices.carrd.co',
    },
  ],
};
