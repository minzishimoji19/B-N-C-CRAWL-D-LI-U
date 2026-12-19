// ============================================================================
// FILE DỮ LIỆU TRUNG TÂM — CHỈNH SỬA NHANH DÀNH CHO NGƯỜI MỚI
// ----------------------------------------------------------------------------
// Bạn có thể tự thay đổi:
//   1. Số điện thoại & link Zalo chốt đơn (ZALO_CONFIG)
//   2. Bật/tắt file model 3D tải từ Sketchfab (MODEL_3D_CONFIG)
//   3. Bảng giá gốc & giá ưu đãi voucher (PRICING_CONFIG)
//   4. Danh sách cụm rạp CGV Hà Nội (CINEMAS)
//   5. Danh sách phim đang chiếu (MOVIES)
//   6. Khung giờ chiếu mẫu (SHOWTIME_SLOTS)
// mà KHÔNG làm hỏng giao diện hay tính năng 3D của trang web.
// ============================================================================

// 1. CẤU HÌNH ZALO CHỐT ĐƠN (THAY SỐ ĐIỆN THOẠI THẬT CỦA BẠN TẠI ĐÂY)
export const ZALO_CONFIG = {
  // Thay 'SO_DIEN_THOAI_ZALO' bằng số điện thoại Zalo thật (ví dụ: '0912345678')
  phoneNumber: 'SO_DIEN_THOAI_ZALO',
  // Link bấm thẳng vào chat Zalo
  zaloUrl: 'https://zalo.me/SO_DIEN_THOAI_ZALO',
  // Tên thương hiệu hiển thị trên trang
  brandName: 'CGV Cinema 3D',
  // Khung giờ hỗ trợ phản hồi khách hàng
  supportHours: '08:00 - 23:30 hằng ngày',
  // Ghi chú hiển thị ở bước xác nhận
  voucherNote: 'Ưu đãi đối tác CGV • Giữ chỗ đúng khu vực mong muốn',
};

// 2. CẤU HÌNH MODEL 3D TÙY CHỈNH (NÂNG CẤP TỪ SKETCHFAB SAU NÀY)
export const MODEL_3D_CONFIG = {
  // Đổi thành true sau khi bạn đã chép file cinema-hall.glb vào thư mục public/models/
  useCustomHallModel: false,
  customHallModelPath: '/models/cinema-hall.glb',

  // Đổi thành true sau khi bạn đã chép file cinema-seat.glb vào thư mục public/models/
  useCustomSeatModel: false,
  customSeatModelPath: '/models/cinema-seat.glb',

  // Chỉnh tỷ lệ & vị trí nếu model tải về quá lớn hoặc bị lệch tâm
  hallScale: 1,
  hallPosition: [0, 0, 0],
  seatScale: 1,
};

// 3. BẢNG GIÁ GỐC THAM KHẢO VS. GIÁ ƯU ĐÃI VOUCHER (ĐƠN VỊ: VNĐ / 1 VÉ)
export const PRICING_CONFIG = {
  '2D': {
    standard: { label: 'Ghế Thường', original: 105000, discount: 69000 },
    vip: { label: 'Ghế VIP Trung Tâm', original: 115000, discount: 75000 },
    sweetbox: { label: 'Ghế Đôi Sweetbox', original: 135000, discount: 89000 },
  },
  Starium: {
    standard: { label: 'Ghế Thường', original: 125000, discount: 85000 },
    vip: { label: 'Ghế VIP Trung Tâm', original: 135000, discount: 92000 },
    sweetbox: { label: 'Ghế Đôi Sweetbox', original: 155000, discount: 105000 },
  },
  IMAX: {
    standard: { label: 'Ghế Thường', original: 165000, discount: 115000 },
    vip: { label: 'Ghế VIP Trung Tâm', original: 180000, discount: 125000 },
    sweetbox: { label: 'Ghế Đôi Sweetbox', original: 200000, discount: 139000 },
  },
};

// 4. DANH SÁCH CỤM RẠP CGV PHỔ BIẾN TẠI HÀ NỘI
export const CINEMAS = [
  {
    id: 'cgv-ba-trieu',
    name: 'CGV Vincom Center Bà Triệu',
    district: 'Hai Bà Trưng',
    address: 'Tầng 6, Vincom Center, 191 Bà Triệu, Hai Bà Trưng, Hà Nội',
    formats: ['2D', 'IMAX'],
    highlight: 'Có phòng chiếu IMAX Laser sắc nét',
    hot: true,
  },
  {
    id: 'cgv-metropolis',
    name: 'CGV Vincom Metropolis Liễu Giai',
    district: 'Ba Đình',
    address: 'Tầng 3, TTTM Vincom Metropolis, 29 Liễu Giai, Ba Đình, Hà Nội',
    formats: ['2D', 'IMAX'],
    highlight: 'Phòng chiếu IMAX hiện đại, ghế da êm ái',
    hot: true,
  },
  {
    id: 'cgv-royal-city',
    name: 'CGV Vincom Mega Mall Royal City',
    district: 'Thanh Xuân',
    address: 'Tầng B2, R4 Royal City, 72A Nguyễn Trãi, Thanh Xuân, Hà Nội',
    formats: ['2D', 'Starium'],
    highlight: 'Màn hình cong Starium siêu rộng',
    hot: true,
  },
  {
    id: 'cgv-aeon-long-bien',
    name: 'CGV Aeon Mall Long Biên',
    district: 'Long Biên',
    address: 'Tầng 4, Aeon Mall Long Biên, 27 Cổ Linh, Long Biên, Hà Nội',
    formats: ['2D', 'Starium'],
    highlight: 'Không gian rộng rãi, gửi xe thuận tiện',
    hot: false,
  },
  {
    id: 'cgv-indochina',
    name: 'CGV Indochina Plaza Hà Nội',
    district: 'Cầu Giấy',
    address: 'Tầng 4, Indochina Plaza, 241 Xuân Thủy, Cầu Giấy, Hà Nội',
    formats: ['2D'],
    highlight: 'Ngay khu vực Cầu Giấy, tiện đi lại',
    hot: false,
  },
  {
    id: 'cgv-tran-duy-hung',
    name: 'CGV Vincom Trần Duy Hưng',
    district: 'Cầu Giấy',
    address: 'Tầng 5, Vincom Center, 119 Trần Duy Hưng, Cầu Giấy, Hà Nội',
    formats: ['2D'],
    highlight: 'Rạp mới sạch đẹp, nhiều suất tối',
    hot: false,
  },
];

// 5. DANH SÁCH PHIM ĐANG CHIẾU MẪU (CÓ THỂ THAY POSTER BẰNG LINK ẢNH THẬT)
export const MOVIES = [
  {
    id: 'mat-ma-hoang-hon',
    title: 'Mật Mã Hoàng Hôn',
    genre: 'Hành động • Giật gân',
    duration: '128 phút',
    ageRating: 'T16',
    rating: '9.1',
    poster: '/posters/movie-1.svg',
    formats: ['2D', 'IMAX'],
    badge: 'Bán chạy #1',
    description: 'Cuộc truy đuổi nghẹt thở xuyên qua ba thành phố lớn để giải mã bí mật bị chôn vùi.',
  },
  {
    id: 'chan-troi-vo-cuc',
    title: 'Chân Trời Vô Cực',
    genre: 'Viễn tưởng • Phiêu lưu',
    duration: '142 phút',
    ageRating: 'T13',
    rating: '9.3',
    poster: '/posters/movie-2.svg',
    formats: ['2D', 'IMAX', 'Starium'],
    badge: 'Chuẩn IMAX',
    description: 'Hành trình vượt hố đen vũ trụ với kỹ xảo hình ảnh và âm thanh vòm choáng ngợp.',
  },
  {
    id: 'hen-em-o-san-ga',
    title: 'Hẹn Em Ở Sân Ga',
    genre: 'Tình cảm • Hài hước',
    duration: '112 phút',
    ageRating: 'T13',
    rating: '8.9',
    poster: '/posters/movie-3.svg',
    formats: ['2D', 'Starium'],
    badge: 'Hot Sweetbox',
    description: 'Câu chuyện tình yêu ngọt ngào xen lẫn tiếng cười duyên dáng dành cho các cặp đôi.',
  },
  {
    id: 'ngoi-nha-trong-suong',
    title: 'Ngôi Nhà Trong Sương',
    genre: 'Kinh dị • Tâm lý',
    duration: '106 phút',
    ageRating: 'T18',
    rating: '8.6',
    poster: '/posters/movie-4.svg',
    formats: ['2D'],
    badge: 'Kinh dị hot',
    description: 'Bí ẩn rùng rợn đằng sau căn biệt thự cổ bị bỏ hoang trên đỉnh đồi mù sương.',
  },
  {
    id: 'vuong-quoc-meo-beo',
    title: 'Vương Quốc Mèo Béo',
    genre: 'Hoạt hình • Gia đình',
    duration: '98 phút',
    ageRating: 'P',
    rating: '9.0',
    poster: '/posters/movie-5.svg',
    formats: ['2D'],
    badge: 'Cả nhà cùng xem',
    description: 'Cuộc phiêu lưu vui nhộn đầy màu sắc, phù hợp cho cả trẻ em và gia đình cuối tuần.',
  },
  {
    id: 'toc-do-bong-dem',
    title: 'Tốc Độ Bóng Đêm',
    genre: 'Hành động • Đua xe',
    duration: '121 phút',
    ageRating: 'T16',
    rating: '8.8',
    poster: '/posters/movie-6.svg',
    formats: ['2D', 'Starium'],
    badge: 'Âm thanh cực cháy',
    description: 'Những màn rượt đuổi tốc độ cao mãn nhãn nhất màn ảnh rộng cuối tuần này.',
  },
];

// 6. DANH SÁCH KHUNG GIỜ CHIẾU MẪU THEO ĐỊNH DẠNG
export const SHOWTIME_SLOTS = {
  '2D': [
    { time: '09:45', session: 'Sáng' },
    { time: '11:30', session: 'Sáng' },
    { time: '14:15', session: 'Chiều' },
    { time: '16:40', session: 'Chiều' },
    { time: '19:10', session: 'Tối' },
    { time: '20:30', session: 'Tối' },
    { time: '21:50', session: 'Tối' },
    { time: '22:45', session: 'Khuya' },
  ],
  Starium: [
    { time: '10:30', session: 'Sáng' },
    { time: '13:45', session: 'Chiều' },
    { time: '17:00', session: 'Chiều' },
    { time: '19:45', session: 'Tối' },
    { time: '22:15', session: 'Tối' },
  ],
  IMAX: [
    { time: '10:15', session: 'Sáng' },
    { time: '13:30', session: 'Chiều' },
    { time: '16:30', session: 'Chiều' },
    { time: '19:30', session: 'Tối' },
    { time: '22:10', session: 'Tối' },
  ],
};

// 7. CẤU TRÚC PHÒNG CHIẾU 3D (8 HÀNG GHẾ A -> H TỪ GẦN MÀN HÌNH ĐẾN CUỐI RẠP)
// Lưu ý: Đây là mô hình tham chiếu góc nhìn POV, không phải sơ đồ ghế trống/đã bán realtime.
export const AUDITORIUM_ROWS = (() => {
  const rows = [];
  const rowLabels = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H'];
  const startZ = -4.0; // Hàng A cách màn hình (z = -9.5) khoảng 5.5m trong không gian 3D
  const rowSpacingZ = 1.28; // Khoảng cách giữa các hàng
  const rowStepY = 0.36; // Độ dốc bậc thang mỗi hàng
  const seatSpacingX = 0.69; // Khoảng cách ngang khít tay vịn giữa các ghế đơn (seat.glb rộng ~0.682m)

  rowLabels.forEach((rowLabel, rowIndex) => {
    const z = Number((startZ + rowIndex * rowSpacingZ).toFixed(2));
    const y = Number((0.18 + rowIndex * rowStepY).toFixed(2));

    if (rowLabel === 'H') {
      // Hàng cuối: 5 khoang sofa đôi Sweetbox nối liền nhau (mỗi khoang rộng 1.405m, bước 1.42m)
      const sweetboxSeats = [
        { pair: 'H1-H2', offset: -2.84 },
        { pair: 'H3-H4', offset: -1.42 },
        { pair: 'H5-H6', offset: 0 },
        { pair: 'H7-H8', offset: 1.42 },
        { pair: 'H9-H10', offset: 2.84 },
      ].map((item) => ({
        id: item.pair,
        row: rowLabel,
        label: item.pair,
        type: 'sweetbox',
        zoneId: 'sweetbox',
        zoneName: 'Hàng cuối • Ghế đôi Sweetbox',
        x: item.offset,
        y,
        z,
      }));

      rows.push({
        row: rowLabel,
        y,
        z,
        zoneId: 'sweetbox',
        zoneLabel: 'Ghế đôi Sweetbox',
        seats: sweetboxSeats,
      });
    } else {
      // Các hàng A -> G: 10 ghế mỗi hàng (ghế 1..10), có lối đi nhẹ ở giữa hoặc hai bên
      const seats = [];
      for (let num = 1; num <= 10; num++) {
        // Bố trí cân đối quanh trục x = 0
        const x = Number(((num - 5.5) * seatSpacingX).toFixed(2));
        const isCenterCols = num >= 3 && num <= 8;
        let type = 'standard';
        let zoneId = 'front';
        let zoneName = 'Hàng gần màn hình';

        if (rowIndex >= 2 && rowIndex <= 5) {
          type = isCenterCols ? 'vip' : 'standard';
          zoneId = isCenterCols ? 'vip' : 'standard';
          zoneName = isCenterCols ? 'Hàng giữa VIP (Tầm nhìn vàng)' : 'Hàng giữa • Cánh rạp';
        } else if (rowIndex === 6) {
          type = isCenterCols ? 'vip' : 'standard';
          zoneId = 'high';
          zoneName = 'Hàng cao bao quát toàn màn hình';
        } else {
          type = 'standard';
          zoneId = 'front';
          zoneName = 'Hàng gần (Màn hình choán tầm mắt)';
        }

        seats.push({
          id: `${rowLabel}${num}`,
          row: rowLabel,
          label: `${rowLabel}${num}`,
          type,
          zoneId,
          zoneName,
          x,
          y,
          z,
        });
      }

      rows.push({
        row: rowLabel,
        y,
        z,
        zoneId: rowIndex <= 1 ? 'front' : rowIndex === 6 ? 'high' : 'vip',
        zoneLabel:
          rowIndex <= 1
            ? 'Hàng gần'
            : rowIndex === 6
              ? 'Hàng cao toàn cảnh'
              : 'Khu trung tâm VIP',
        seats,
      });
    }
  });

  return rows;
})();

// Tạo mảng phẳng tất cả ghế để tra cứu nhanh
export const ALL_SEATS = AUDITORIUM_ROWS.flatMap((r) => r.seats);

// 4 nút chọn nhanh khu vực xem góc nhìn 3D (POV)
export const QUICK_ZONES = [
  {
    id: 'front',
    title: 'Hàng gần (A – B)',
    subtitle: 'Trải nghiệm màn hình lớn sát mắt',
    seatType: 'standard',
    sampleSeatId: 'A5',
    badge: 'Giá tiết kiệm',
    tip: 'Màn hình phủ kín tầm nhìn, phù hợp nếu bạn thích cảm giác đắm chìm sát màn chiếu.',
  },
  {
    id: 'vip',
    title: 'Hàng giữa VIP (C – F)',
    subtitle: 'Tầm nhìn chuẩn rạp • Âm thanh cân bằng',
    seatType: 'vip',
    sampleSeatId: 'E5',
    badge: 'Khuyên chọn',
    tip: 'Vị trí "điểm ngọt" của rạp: nhìn thẳng tâm màn hình không cần ngước cổ, âm thanh vòm chuẩn nhất.',
  },
  {
    id: 'high',
    title: 'Hàng cao (G)',
    subtitle: 'Bao quát toàn bộ khung hình',
    seatType: 'vip',
    sampleSeatId: 'G5',
    badge: 'Thoáng mắt',
    tip: 'Góc nhìn hơi chếch nhẹ từ trên xuống, rất thoải mái khi xem phim phụ đề dài hoặc định dạng IMAX.',
  },
  {
    id: 'sweetbox',
    title: 'Ghế đôi Sweetbox (H)',
    subtitle: 'Riêng tư cho 2 người • Có vách ngăn',
    seatType: 'sweetbox',
    sampleSeatId: 'H5-H6',
    badge: 'Cặp đôi',
    tip: 'Hàng ghế cuối riêng tư có vách ngăn 2 bên, tầm nhìn bao trọn toàn bộ phòng chiếu.',
  },
];

// 8. CÁC HÀM TIỆN ÍCH (HELPER FUNCTIONS)

// Tạo danh sách 5 ngày chiếu tới tính từ hôm nay
export function getUpcomingDates(count = 5) {
  const dayNames = ['Chủ Nhật', 'Thứ 2', 'Thứ 3', 'Thứ 4', 'Thứ 5', 'Thứ 6', 'Thứ 7'];
  const result = [];
  const today = new Date();

  for (let i = 0; i < count; i++) {
    const d = new Date(today);
    d.setDate(today.getDate() + i);
    const dd = String(d.getDate()).padStart(2, '0');
    const mm = String(d.getMonth() + 1).padStart(2, '0');
    const yyyy = d.getFullYear();

    let label = dayNames[d.getDay()];
    if (i === 0) label = 'Hôm nay';
    if (i === 1) label = 'Ngày mai';

    result.push({
      key: `${yyyy}-${mm}-${dd}`,
      label,
      shortDate: `${dd}/${mm}`,
      fullDate: `${dd}/${mm}/${yyyy}`,
    });
  }

  return result;
}

// Định dạng tiền VNĐ (ví dụ: 75000 -> "75.000đ")
export function formatVND(amount) {
  return `${Math.round(amount).toLocaleString('vi-VN')}đ`;
}

// Tính toán giá gốc, giá ưu đãi và số tiền tiết kiệm được
export function calculatePricing({ format = '2D', seatType = 'vip', quantity = 2 }) {
  const formatTable = PRICING_CONFIG[format] || PRICING_CONFIG['2D'];
  const tier = formatTable[seatType] || formatTable.vip;
  const qty = Math.max(1, Number(quantity) || 1);

  const totalOriginal = tier.original * qty;
  const totalDiscount = tier.discount * qty;
  const savings = totalOriginal - totalDiscount;
  const discountPercent = Math.round((savings / totalOriginal) * 100);

  return {
    seatTierLabel: tier.label,
    unitOriginal: tier.original,
    unitDiscount: tier.discount,
    totalOriginal,
    totalDiscount,
    savings,
    discountPercent,
  };
}

// Tạo đoạn tin nhắn đặt vé hoàn chỉnh để khách dán thẳng vào Zalo
export function buildZaloBookingMessage({
  cinema,
  movie,
  dateObj,
  format,
  showtime,
  selectedSeat,
  quantity,
  note,
  pricing,
}) {
  const seatSummary = selectedSeat
    ? `Khu ${selectedSeat.zoneName} (Tham khảo vị trí ${selectedSeat.label})`
    : 'Khu Hàng giữa VIP';

  const lines = [
    '🎬 ĐẶT VÉ CGV GIÁ ƯU ĐÃI (XEM TRƯỚC 3D)',
    '--------------------------------',
    `📍 Rạp: ${cinema?.name || 'Chưa chọn'}`,
    `🎞️ Phim: ${movie?.title || 'Chưa chọn'} (${format || '2D'})`,
    `🗓️ Suất chiếu: ${showtime || '--:--'} | ${dateObj?.label || ''} (${dateObj?.fullDate || ''})`,
    `💺 Vị trí mong muốn: ${seatSummary}`,
    `🎟️ Số lượng vé: ${quantity} vé`,
    `💰 Giá ưu đãi dự kiến: ${formatVND(pricing.totalDiscount)} (Tiết kiệm ${formatVND(pricing.savings)} so với giá gốc ${formatVND(pricing.totalOriginal)})`,
  ];

  if (note && note.trim()) {
    lines.push(`📝 Ghi chú thêm: ${note.trim()}`);
  }

  lines.push('--------------------------------');
  lines.push('Nhờ shop kiểm tra và giữ giúp mình vị trí đẹp nhất ở khu vực này nhé!');

  return lines.join('\n');
}
