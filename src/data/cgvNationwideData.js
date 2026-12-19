// ============================================================================
// BỘ DỮ LIỆU CGV TOÀN QUỐC CHUẨN API-READY (32 TỈNH/THÀNH • 85 CỤM RẠP • 8 PHIM)
// Thiết kế tách bạch 4 tập quan hệ qua ID: CITIES, CINEMAS, MOVIES, SHOWTIMES
// ============================================================================

export function normalizeVietnamese(str = '') {
  return String(str)
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/đ/g, 'd')
    .replace(/Đ/g, 'D')
    .toLowerCase()
    .trim();
}

export const MAJOR_CITY_IDS = [
  'ha-noi',
  'ho-chi-minh',
  'da-nang',
  'hai-phong',
  'can-tho',
  'quang-ninh',
];

export const MOVIES = [
  {
    id: 'avengers-ngay-tan-the',
    title: 'Avengers: Ngày Tận Thế',
    genre: 'Hành động / Viễn tưởng',
    duration: '150 phút',
    ageRating: 'T13',
    poster: '/posters/movie-1.svg',
    isHot: true,
    format: '2D',
  },
  {
    id: 'dune-hanh-tinh-cat-phan-ba',
    title: 'Dune: Hành Tinh Cát - Phần Ba',
    genre: 'Khoa học viễn tưởng',
    duration: '150 phút',
    ageRating: 'T16',
    poster: '/posters/movie-2.svg',
    isHot: true,
    format: '2D',
  },
  {
    id: 'trai-giam-hanh-phuc',
    title: 'Trại Giam Hạnh Phúc',
    genre: 'Tâm lý / Hài',
    duration: '127 phút',
    ageRating: 'T16',
    poster: '/posters/movie-3.svg',
    isHot: true,
    format: '2D',
  },
  {
    id: 'dau-truong-sinh-tu',
    title: 'Đấu Trường Sinh Tử: Bình Minh Ngày Chiêu Quân',
    genre: 'Hành động / Phiêu lưu',
    duration: '158 phút',
    ageRating: 'T16',
    poster: '/posters/movie-4.svg',
    isHot: false,
    format: '2D',
  },
  {
    id: 'chi-chi-em-em-3',
    title: 'Chị Chị Em Em 3',
    genre: 'Tâm lý / Kịch tính',
    duration: '122 phút',
    ageRating: 'T18',
    poster: '/posters/movie-5.svg',
    isHot: false,
    format: '2D',
  },
  {
    id: 'godzilla-tru-khong',
    title: 'Godzilla Trừ Không',
    genre: 'Hành động / Quái vật',
    duration: '135 phút',
    ageRating: 'T16',
    poster: '/posters/movie-6.svg',
    isHot: false,
    format: '2D',
  },
  {
    id: 'con-mat-thu-ba',
    title: 'Con Mắt Thứ Ba',
    genre: 'Kinh dị / Bí ẩn',
    duration: '124 phút',
    ageRating: 'T18',
    poster: '/posters/movie-7.svg',
    isHot: false,
    format: '2D',
  },
  {
    id: 'pororo-lau-dai-banh-keo',
    title: 'Pororo: Giải Cứu Lâu Đài Bánh Kẹo',
    genre: 'Hoạt hình / Gia đình',
    duration: '67 phút',
    ageRating: 'P',
    poster: '/posters/movie-8.svg',
    isHot: false,
    format: '2D',
  },
];

const RAW_CINEMAS = [
  // Hà Nội (22 rạp)
  ['hn-ba-trieu', 'CGV Vincom Center Bà Triệu', 'ha-noi', 'Hà Nội', 'Hai Bà Trưng', 'Tầng 6, Vincom Center Hà Nội, 191 Bà Triệu, Q. Hai Bà Trưng, Hà Nội', true],
  ['hn-metropolis', 'CGV Vincom Metropolis Liễu Giai', 'ha-noi', 'Hà Nội', 'Ba Đình', '29 Liễu Giai, Q. Ba Đình, Hà Nội', true],
  ['hn-royal-city', 'CGV Vincom Royal City', 'ha-noi', 'Hà Nội', 'Thanh Xuân', 'Tầng B2, TTTM Vincom Royal City, 72A Nguyễn Trãi, Q. Thanh Xuân, Hà Nội', true],
  ['hn-times-city', 'CGV Vincom Times City', 'ha-noi', 'Hà Nội', 'Hai Bà Trưng', 'Tầng B1, Vincom Mega Mall Times City, 458 Minh Khai, Q. Hai Bà Trưng, Hà Nội', true],
  ['hn-aeon-long-bien', 'CGV Aeon Long Biên', 'ha-noi', 'Hà Nội', 'Long Biên', 'Tầng 4, TTTM AEON Long Biên, Số 27 Cổ Linh, Q. Long Biên, Hà Nội', true],
  ['hn-aeon-ha-dong', 'CGV Aeon Hà Đông', 'ha-noi', 'Hà Nội', 'Hà Đông', 'Khu đô thị mới Dương Nội, Q. Hà Đông, Hà Nội', true],
  ['hn-nguyen-chi-thanh', 'CGV Vincom Nguyễn Chí Thanh', 'ha-noi', 'Hà Nội', 'Đống Đa', '54A Nguyễn Chí Thanh, P. Láng Thượng, Q. Đống Đa, Hà Nội', false],
  ['hn-indochina', 'CGV Indochina Plaza Hà Nội', 'ha-noi', 'Hà Nội', 'Cầu Giấy', 'Tầng 4, Indochina Plaza Hà Nội, 241 Xuân Thủy, Q. Cầu Giấy, Hà Nội', false],
  ['hn-tran-duy-hung', 'CGV Vincom Trần Duy Hưng', 'ha-noi', 'Hà Nội', 'Cầu Giấy', 'Tầng 5, TTTM Vincom Center Trần Duy Hưng, P. Trung Hòa, Q. Cầu Giấy, Hà Nội', false],
  ['hn-sky-lake', 'CGV Vincom Sky Lake', 'ha-noi', 'Hà Nội', 'Nam Từ Liêm', 'Tầng 3, TTTM Vincom Plaza Skylake, Phạm Hùng, P. Mỹ Đình 1, Q. Nam Từ Liêm, Hà Nội', false],
  ['hn-ocean-park', 'CGV Vincom Ocean Park', 'ha-noi', 'Hà Nội', 'Gia Lâm', 'Tầng 4, TTTM Vincom Ocean Park, Huyện Gia Lâm, Hà Nội', false],
  ['hn-trang-tien', 'CGV Tràng Tiền Plaza', 'ha-noi', 'Hà Nội', 'Hoàn Kiếm', 'Tràng Tiền Plaza, 24 Hai Bà Trưng, Q. Hoàn Kiếm, Hà Nội', false],
  ['hn-ho-guom', 'CGV Hồ Gươm Plaza', 'ha-noi', 'Hà Nội', 'Hà Đông', 'Tầng 3, TTTM Hồ Gươm Plaza, 110 Trần Phú, P. Mỗ Lao, Q. Hà Đông, Hà Nội', false],
  ['hn-mac-plaza', 'CGV Mac Plaza', 'ha-noi', 'Hà Nội', 'Hà Đông', 'Tầng 7, TTTM Mac Plaza, 10 Trần Phú, Q. Hà Đông, Hà Nội', false],
  ['hn-center-point', 'CGV Hà Nội Center Point', 'ha-noi', 'Hà Nội', 'Thanh Xuân', 'Tầng 5, TTTM Hà Nội Centerpoint, 85 Lê Văn Lương, P. Nhân Chính, Q. Thanh Xuân, Hà Nội', false],
  ['hn-rice-city', 'CGV Rice City', 'ha-noi', 'Hà Nội', 'Hoàng Mai', 'Tầng 2 và 4, Tòa nhà Trung, Rice City Linh Đàm, P. Hoàng Liệt, Q. Hoàng Mai, Hà Nội', false],
  ['hn-truong-dinh', 'CGV Trương Định Plaza', 'ha-noi', 'Hà Nội', 'Hoàng Mai', 'Tầng 5, Trương Định Plaza, 461 Trương Định, Q. Hoàng Mai, Hà Nội', false],
  ['hn-vincom-long-bien', 'CGV Vincom Long Biên', 'ha-noi', 'Hà Nội', 'Long Biên', 'Tầng 5, TTTM Vincom Plaza Long Biên, KĐT Vinhomes Riverside, P. Phúc Lợi, Q. Long Biên, Hà Nội', false],
  ['hn-bac-tu-liem', 'CGV Vincom Bắc Từ Liêm', 'ha-noi', 'Hà Nội', 'Bắc Từ Liêm', 'Tòa nhà 21B5, 234 Phạm Văn Đồng, P. Cổ Nhuế, Q. Bắc Từ Liêm, Hà Nội', false],
  ['hn-xuan-dieu', 'CGV Xuân Diệu', 'ha-noi', 'Hà Nội', 'Tây Hồ', "Tầng 2, Tòa nhà D'. Le Roi Soleil, 59 Xuân Diệu, P. Quảng An, Q. Tây Hồ, Hà Nội", false],
  ['hn-thuy-khue', 'CGV Sun Grand Thụy Khuê', 'ha-noi', 'Hà Nội', 'Tây Hồ', 'Tầng 5.1 - 5.2, Sun Grand City Thụy Khuê Residence, 69B Thụy Khuê, Q. Tây Hồ, Hà Nội', false],
  ['hn-luong-yen', 'CGV Sun Grand Lương Yên', 'ha-noi', 'Hà Nội', 'Hai Bà Trưng', 'Tầng 4 - 5, Sun Grand City Ancora Residences, 3 Lương Yên, P. Bạch Đằng, Q. Hai Bà Trưng, Hà Nội', false],

  // TP. Hồ Chí Minh (21 rạp)
  ['hcm-landmark-81', 'CGV Vincom Center Landmark 81', 'ho-chi-minh', 'TP. Hồ Chí Minh', 'Bình Thạnh', 'B1, Vincom Center Landmark 81, 722 Điện Biên Phủ, P. 22, Q. Bình Thạnh, TP. HCM', true],
  ['hcm-su-van-hanh', 'CGV Sư Vạn Hạnh', 'ho-chi-minh', 'TP. Hồ Chí Minh', 'Quận 10', 'Tầng 6, Vạn Hạnh Mall, 11 Sư Vạn Hạnh, Q. 10, TP. HCM', true],
  ['hcm-dong-khoi', 'CGV Vincom Đồng Khởi', 'ho-chi-minh', 'TP. Hồ Chí Minh', 'Quận 1', 'Tầng 3, TTTM Vincom Center Đồng Khởi, 72 Lê Thánh Tôn & 45A Lý Tự Trọng, Q. 1, TP. HCM', true],
  ['hcm-hung-vuong', 'CGV Hùng Vương Plaza', 'ho-chi-minh', 'TP. Hồ Chí Minh', 'Quận 5', 'Tầng 7, Hùng Vương Plaza, 126 Hùng Vương, Q. 5, TP. HCM', true],
  ['hcm-vivo-city', 'CGV Vivo City', 'ho-chi-minh', 'TP. Hồ Chí Minh', 'Quận 7', 'Lầu 5, TTTM SC VivoCity, 1058 Nguyễn Văn Linh, Q. 7, TP. HCM', true],
  ['hcm-crescent-mall', 'CGV Crescent Mall', 'ho-chi-minh', 'TP. Hồ Chí Minh', 'Quận 7', 'Lầu 5, Crescent Mall, Đại lộ Nguyễn Văn Linh, Phú Mỹ Hưng, Q. 7, TP. HCM', false],
  ['hcm-aeon-tan-phu', 'CGV Aeon Tân Phú', 'ho-chi-minh', 'TP. Hồ Chí Minh', 'Tân Phú', 'Lầu 3, Aeon Mall, 30 Bờ Bao Tân Thắng, P. Sơn Kỳ, Q. Tân Phú, TP. HCM', true],
  ['hcm-aeon-binh-tan', 'CGV Aeon Bình Tân', 'ho-chi-minh', 'TP. Hồ Chí Minh', 'Bình Tân', 'Tầng 3, TTTM Aeon Mall Bình Tân, Số 1 đường số 17A, P. Bình Trị Đông B, Q. Bình Tân, TP. HCM', false],
  ['hcm-giga-mall', 'CGV Giga Mall Thủ Đức', 'ho-chi-minh', 'TP. Hồ Chí Minh', 'Thủ Đức', 'Tầng 6, TTTM GIGAMALL, 240-242 Phạm Văn Đồng, P. Hiệp Bình Chánh, TP. Thủ Đức, TP. HCM', false],
  ['hcm-grand-park', 'CGV Vincom Mega Mall Grand Park', 'ho-chi-minh', 'TP. Hồ Chí Minh', 'Thủ Đức', 'TTTM Vincom Mega Mall Grand Park, Đường D2A, KĐT Vinhomes Grand Park, TP. Thủ Đức, TP. HCM', false],
  ['hcm-vincom-thu-duc', 'CGV Vincom Thủ Đức', 'ho-chi-minh', 'TP. Hồ Chí Minh', 'Thủ Đức', 'Tầng 5, TTTM Vincom Thủ Đức, 216 Võ Văn Ngân, P. Bình Thọ, TP. Thủ Đức, TP. HCM', false],
  ['hcm-thao-dien', 'CGV Thảo Điền Pearl', 'ho-chi-minh', 'TP. Hồ Chí Minh', 'Thủ Đức', 'Tầng 2, Thảo Điền Mall, 12 Quốc Hương, P. Thảo Điền, TP. Thủ Đức, TP. HCM', false],
  ['hcm-liberty', 'CGV Liberty Citypoint', 'ho-chi-minh', 'TP. Hồ Chí Minh', 'Quận 1', 'Tầng M - 1, Liberty Center Saigon Citypoint, 59 - 61 Pasteur, Q. 1, TP. HCM', false],
  ['hcm-ly-chinh-thang', 'CGV Lý Chính Thắng', 'ho-chi-minh', 'TP. Hồ Chí Minh', 'Quận 3', 'Tầng 3, Cao ốc Intresco Plaza, 83 Lý Chính Thắng, P. 8, Q. 3, TP. HCM', false],
  ['hcm-menas-mall', 'CGV Menas Mall (CT Plaza)', 'ho-chi-minh', 'TP. Hồ Chí Minh', 'Tân Bình', 'Tầng 10, CT Plaza, 60A Trường Sơn, P. 2, Q. Tân Bình, TP. HCM', false],
  ['hcm-hoang-van-thu', 'CGV Hoàng Văn Thụ', 'ho-chi-minh', 'TP. Hồ Chí Minh', 'Tân Bình', 'Tầng 1 và 2, Gala Center, 415 Hoàng Văn Thụ, P. 2, Q. Tân Bình, TP. HCM', false],
  ['hcm-pandora', 'CGV Pandora City', 'ho-chi-minh', 'TP. Hồ Chí Minh', 'Tân Phú', 'Lầu 3, Pandora City, 1/1 Trường Chinh, Q. Tân Phú, TP. HCM', false],
  ['hcm-go-vap', 'CGV Vincom Gò Vấp', 'ho-chi-minh', 'TP. Hồ Chí Minh', 'Gò Vấp', 'Tầng 5, TTTM Vincom Plaza Gò Vấp, 12 Phan Văn Trị, P. 7, Q. Gò Vấp, TP. HCM', false],
  ['hcm-pearl-plaza', 'CGV Pearl Plaza', 'ho-chi-minh', 'TP. Hồ Chí Minh', 'Bình Thạnh', 'Tầng 5, Pearl Plaza, 561A Điện Biên Phủ, P. 25, Q. Bình Thạnh, TP. HCM', false],
  ['hcm-saigonres', 'CGV Saigonres Nguyễn Xí', 'ho-chi-minh', 'TP. Hồ Chí Minh', 'Bình Thạnh', 'Tầng 4 - 5, Saigonres Plaza, 79/81 Nguyễn Xí, P. 26, Q. Bình Thạnh, TP. HCM', false],
  ['hcm-cu-chi', 'CGV Satra Củ Chi', 'ho-chi-minh', 'TP. Hồ Chí Minh', 'Củ Chi', 'Tầng 3, TTTM Satra Củ Chi, 1239 Tỉnh Lộ 8, Xã Trung An, H. Củ Chi, TP. HCM', false],

  // Đà Nẵng (3 rạp)
  ['dn-vincom', 'CGV Vincom Đà Nẵng', 'da-nang', 'Đà Nẵng', 'Sơn Trà', 'Tầng 4, TTTM Vincom Đà Nẵng, Ngô Quyền, P. An Hải Bắc, Q. Sơn Trà, Đà Nẵng', true],
  ['dn-vinh-trung', 'CGV Vĩnh Trung Plaza', 'da-nang', 'Đà Nẵng', 'Thanh Khê', '255-257 Hùng Vương, Q. Thanh Khê, Đà Nẵng', false],
  ['dn-mm-supercenter', 'CGV MM Supercenter Đà Nẵng', 'da-nang', 'Đà Nẵng', 'Liên Chiểu', 'Tầng 4, TTTM MM Supercenter, Hòa Khánh, Đà Nẵng', false],

  // Cần Thơ (3 rạp)
  ['ct-sense-city', 'CGV Sense City', 'can-tho', 'Cần Thơ', 'Ninh Kiều', 'Lầu 3, Sense City, 1 Đại Lộ Hòa Bình, Q. Ninh Kiều, Cần Thơ', true],
  ['ct-hung-vuong', 'CGV Vincom Hùng Vương', 'can-tho', 'Cần Thơ', 'Ninh Kiều', 'Vincom Hùng Vương, 02 Hùng Vương, Q. Ninh Kiều, Cần Thơ', false],
  ['ct-xuan-khanh', 'CGV Vincom Xuân Khánh', 'can-tho', 'Cần Thơ', 'Ninh Kiều', 'Tầng 5, Tòa nhà 209 Đường 30/04, P. Xuân Khánh, Q. Ninh Kiều, Cần Thơ', false],

  // Quảng Ninh (3 rạp)
  ['qn-ha-long', 'CGV Vincom Center Hạ Long', 'quang-ninh', 'Quảng Ninh', 'Hạ Long', 'Tầng 4, TTTM Vincom Center Hạ Long, Khu Cột Đồng Hồ, P. Bạch Đằng, TP. Hạ Long, Quảng Ninh', true],
  ['qn-mong-cai', 'CGV Vincom Móng Cái', 'quang-ninh', 'Quảng Ninh', 'Móng Cái', 'Tầng 3 & 4, Vincom Plaza Móng Cái, 10 Hòa Bình, P. Trần Phú, TP. Móng Cái, Quảng Ninh', false],
  ['qn-cam-pha', 'CGV Vincom Cẩm Phả', 'quang-ninh', 'Quảng Ninh', 'Cẩm Phả', 'Vincom Shophouse Cẩm Phả, Quốc lộ 18, P. Cẩm Bình, TP. Cẩm Phả, Quảng Ninh', false],

  // Hải Phòng (2 rạp)
  ['hp-aeon', 'CGV Aeon Hải Phòng', 'hai-phong', 'Hải Phòng', 'Lê Chân', 'Tầng 3, TTTM Aeon Mall Hải Phòng Lê Chân, 10 Võ Nguyên Giáp, P. Kênh Dương, Q. Lê Chân, Hải Phòng', true],
  ['hp-vincom', 'CGV Vincom Hải Phòng', 'hai-phong', 'Hải Phòng', 'Hồng Bàng', 'Tầng 4, TTTM Vincom Imperia, Số 1 Bạch Đằng, Q. Hồng Bàng, Hải Phòng', false],

  // Hưng Yên (2 rạp)
  ['hy-ocean-city', 'CGV Vincom Mega Mall Ocean City', 'hung-yen', 'Hưng Yên', 'Văn Giang', 'Tầng 3, TTTM Vincom Mega Mall Ocean City, Hưng Yên', true],
  ['hy-ecopark', 'CGV Ecopark Hưng Yên', 'hung-yen', 'Hưng Yên', 'Văn Giang', 'Tầng 1, Tòa Lake 1, Khu căn hộ Vịnh Thủy, KĐT Ecopark, X. Xuân Quan, H. Văn Giang, Hưng Yên', false],

  // Đồng Nai (2 rạp)
  ['dni-coop-bien-hoa', 'CGV Co.op Mart Biên Hòa', 'dong-nai', 'Đồng Nai', 'Biên Hòa', 'Tầng 3, Siêu thị Co.op Mart, 121 Phạm Văn Thuận, P. Tân Tiến, TP. Biên Hòa, Đồng Nai', false],
  ['dni-bigc', 'CGV BigC Đồng Nai', 'dong-nai', 'Đồng Nai', 'Biên Hòa', 'Siêu thị BigC Đồng Nai, Khu phố 1, P. Long Bình Tân, TP. Biên Hòa, Đồng Nai', false],

  // Bình Dương (2 rạp)
  ['bd-aeon-canary', 'CGV Aeon Canary', 'binh-duong', 'Bình Dương', 'Thuận An', 'Tầng 2, Aeon Bình Dương Canary, Đại lộ Bình Dương, P. Bình Hòa, TP. Thuận An, Bình Dương', true],
  ['bd-square', 'CGV Bình Dương Square', 'binh-duong', 'Bình Dương', 'Thủ Dầu Một', 'Tầng 3, Bình Dương Square, Số 1 Phú Lợi, P. Phú Lợi, Bình Dương', false],

  // Bà Rịa - Vũng Tàu (2 rạp)
  ['vt-lapen', 'CGV Lapen Center Vũng Tàu', 'ba-ria-vung-tau', 'Bà Rịa - Vũng Tàu', 'Vũng Tàu', 'Lapen Center, 33A đường 30/4, TP. Vũng Tàu, Bà Rịa - Vũng Tàu', false],
  ['vt-lam-son', 'CGV Lam Sơn Square', 'ba-ria-vung-tau', 'Bà Rịa - Vũng Tàu', 'Vũng Tàu', 'Tầng 4, Lam Sơn Square, 9 Lê Lợi, TP. Vũng Tàu, Bà Rịa - Vũng Tàu', false],

  // Tiền Giang (2 rạp)
  ['tg-go-my-tho', 'CGV GO! Mỹ Tho', 'tien-giang', 'Tiền Giang', 'Mỹ Tho', 'Tầng 3, TTTM GO! Mỹ Tho, 545 Lê Văn Phẩm, P. 5, TP. Mỹ Tho, Tiền Giang', false],
  ['tg-vincom-my-tho', 'CGV Vincom Mỹ Tho', 'tien-giang', 'Tiền Giang', 'Mỹ Tho', 'Tầng 5, TTTM Vincom Plaza Mỹ Tho, 01A Hùng Vương, P. 1, TP. Mỹ Tho, Tiền Giang', false],

  // 21 Tỉnh/Thành khác (mỗi tỉnh 1 rạp)
  ['kh-nha-trang', 'CGV BigC Nha Trang', 'khanh-hoa', 'Khánh Hòa', 'Nha Trang', 'Tầng Trệt, TTTM GO! Nha Trang, Lô 4 đường 19/5, KĐT Vĩnh Điềm Trung, TP. Nha Trang, Khánh Hòa', false],
  ['bdh-kim-cuc', 'CGV Kim Cúc Plaza', 'binh-dinh', 'Bình Định', 'Quy Nhơn', 'Tầng 3, Kim Cúc Plaza (GO! Quy Nhơn), KĐT Vũng Chua, P. Ghềnh Ráng, TP. Quy Nhơn, Bình Định', false],
  ['na-vinh-centre', 'CGV Vinh Centre', 'nghe-an', 'Nghệ An', 'TP. Vinh', 'Tầng 4, TTTM Vinh Center, 69 Hồ Tùng Mậu, P. Trường Thi, TP. Vinh, Nghệ An', false],
  ['tn-thai-nguyen', 'CGV Vincom Thái Nguyên', 'thai-nguyen', 'Thái Nguyên', 'TP. Thái Nguyên', 'Tầng 4, TTTM Vincom Thái Nguyên, 284 Lương Ngọc Quyến, P. Hoàng Văn Thụ, TP. Thái Nguyên', false],
  ['pt-viet-tri', 'CGV Happyland Việt Trì', 'phu-tho', 'Phú Thọ', 'Việt Trì', 'Tầng 3, Tòa nhà Happyland Việt Trì, 1606A Đại Lộ Hùng Vương, P. Gia Cẩm, TP. Việt Trì, Phú Thọ', false],
  ['dl-bmt', 'CGV Buôn Mê Thuột', 'dak-lak', 'Đắk Lắk', 'Buôn Ma Thuột', 'Tầng 4, TTTM Nguyễn Kim, 1 Nguyễn Chí Thanh, P. Tân An, TP. Buôn Ma Thuột, Đắk Lắk', false],
  ['kg-rach-gia', 'CGV Vincom Rạch Giá', 'kien-giang', 'Kiên Giang', 'Rạch Giá', 'Tầng 5, TTTM Vincom Plaza Kiên Giang, Lô A12 Cô Bắc, P. Vĩnh Bảo, TP. Rạch Giá, Kiên Giang', false],
  ['tni-tay-ninh', 'CGV Vincom Tây Ninh', 'tay-ninh', 'Tây Ninh', 'TP. Tây Ninh', '54 Đặng Ngọc Chinh, Khu phố 1, P. 3, TP. Tây Ninh, Tây Ninh', false],
  ['dt-cao-lanh', 'CGV Vincom Cao Lãnh', 'dong-thap', 'Đồng Tháp', 'Cao Lãnh', 'Tầng 5, TTTM Vincom Cao Lãnh, 02 Đường 30/04, P. 1, TP. Cao Lãnh, Đồng Tháp', false],
  ['bl-bac-lieu', 'CGV Vincom Trần Huỳnh Bạc Liêu', 'bac-lieu', 'Bạc Liêu', 'TP. Bạc Liêu', 'TTTM Vincom Plaza Trần Huỳnh Bạc Liêu, 09 Trần Huỳnh, P. 7, TP. Bạc Liêu, Bạc Liêu', false],
  ['st-soc-trang', 'CGV Vincom Sóc Trăng', 'soc-trang', 'Sóc Trăng', 'TP. Sóc Trăng', 'Vincom Sóc Trăng, Đường Trần Hưng Đạo, P. 2, TP. Sóc Trăng, Sóc Trăng', false],
  ['hg-vi-thanh', 'CGV Vincom Vị Thanh', 'hau-giang', 'Hậu Giang', 'Vị Thanh', 'Tầng 4, TTTM Vincom Plaza Hậu Giang, 1 Đường 3 Tháng 2, P. 5, TP. Vị Thanh, Hậu Giang', false],
  ['vl-vinh-long', 'CGV Vincom Vĩnh Long', 'vinh-long', 'Vĩnh Long', 'TP. Vĩnh Long', 'Tầng 4, TTTM Vincom Plaza Vĩnh Long, 55 Phạm Thái Bường, P. 4, TP. Vĩnh Long, Vĩnh Long', false],
  ['tv-tra-vinh', 'CGV Vincom Trà Vinh', 'tra-vinh', 'Trà Vinh', 'TP. Trà Vinh', 'Tầng 4, TTTM Vincom Plaza Trà Vinh, 24 Nguyễn Thị Minh Khai, P. 2, TP. Trà Vinh, Trà Vinh', false],
  ['qng-quang-ngai', 'CGV Vincom Quảng Ngãi', 'quang-ngai', 'Quảng Ngãi', 'TP. Quảng Ngãi', 'Vincom Quảng Ngãi, 26 Lê Thánh Tôn, P. Nghĩa Chánh Nam, TP. Quảng Ngãi, Quảng Ngãi', false],
  ['py-phu-yen', 'CGV Vincom Phú Yên', 'phu-yen', 'Phú Yên', 'Tuy Hòa', 'Tầng 4, Vincom Plaza Tuy Hòa, Đại lộ Hùng Vương, P. 7, TP. Tuy Hòa, Phú Yên', false],
  ['ht-ha-tinh', 'CGV Vincom Hà Tĩnh', 'ha-tinh', 'Hà Tĩnh', 'TP. Hà Tĩnh', 'Tầng 3, Vincom Hà Tĩnh, P. Hà Huy Tập, TP. Hà Tĩnh, Hà Tĩnh', false],
  ['kt-kon-tum', 'CGV Vincom Kon Tum', 'kon-tum', 'Kon Tum', 'TP. Kon Tum', 'Vincom Shophouse Kon Tum, 2 Phan Đình Phùng, P. Quyết Thắng, TP. Kon Tum, Kon Tum', false],
  ['ls-lang-son', 'CGV Vincom Lạng Sơn', 'lang-son', 'Lạng Sơn', 'TP. Lạng Sơn', 'Lầu 3, Vincom Lạng Sơn, P. Chi Lăng, TP. Lạng Sơn, Lạng Sơn', false],
  ['sl-son-la', 'CGV Vincom Sơn La', 'son-la', 'Sơn La', 'TP. Sơn La', 'Tầng 3, Vincom Sơn La, Trường Chinh, P. Quyết Thắng, TP. Sơn La, Sơn La', false],
  ['yb-yen-bai', 'CGV Vincom Yên Bái', 'yen-bai', 'Yên Bái', 'TP. Yên Bái', 'Tầng 4, TTTM Vincom Yên Bái, Khu Bán Đảo Công Viên Yên Hòa, P. Nguyễn Thái Học, TP. Yên Bái, Yên Bái', false],
];

export const CINEMAS = RAW_CINEMAS.map(
  ([id, name, cityId, cityName, district, address, isHot]) => ({
    id,
    name,
    cityId,
    cityName,
    district,
    address,
    isHot,
    format: '2D',
  })
);

export const CITIES = (() => {
  const cityMap = new Map();
  CINEMAS.forEach((c) => {
    if (!cityMap.has(c.cityId)) {
      cityMap.set(c.cityId, {
        id: c.cityId,
        name: c.cityName,
        isMajor: MAJOR_CITY_IDS.includes(c.cityId),
        cinemaCount: 0,
      });
    }
    cityMap.get(c.cityId).cinemaCount += 1;
  });

  const majorCities = MAJOR_CITY_IDS.map((id) => cityMap.get(id)).filter(Boolean);
  const otherCities = Array.from(cityMap.values())
    .filter((c) => !c.isMajor)
    .sort((a, b) => a.name.localeCompare(b.name, 'vi'));

  return [...majorCities, ...otherCities];
})();

const TIME_SETS = {
  7: ['09:00', '11:15', '13:30', '15:45', '18:00', '20:15', '22:30'],
  6: ['09:30', '12:00', '14:30', '17:15', '19:45', '22:15'],
  5: ['10:00', '13:10', '16:20', '19:00', '21:30'],
  4: ['10:30', '14:00', '17:30', '20:45'],
  3: ['11:15', '15:30', '19:40'],
  2: ['13:45', '18:50'],
  1: ['19:15'],
};

// Tạo bảng ánh xạ suất chiếu chuẩn hóa Phim <-> Rạp (phân hóa tự nhiên số suất theo quy mô rạp & độ hot phim)
export const SHOWTIMES = (() => {
  const entries = [];
  const cinemaMovieMap = new Map();
  const movieCinemaMap = new Map();
  const cinemaShowtimesMap = new Map();
  const pairShowtimesMap = new Map();

  MOVIES.forEach((m) => movieCinemaMap.set(m.id, new Set()));
  CINEMAS.forEach((c) => {
    cinemaMovieMap.set(c.id, new Set());
    cinemaShowtimesMap.set(c.id, []);
  });

  CINEMAS.forEach((cinema, cIdx) => {
    const isMajorCity = MAJOR_CITY_IDS.includes(cinema.cityId);

    MOVIES.forEach((movie, mIdx) => {
      // 3 phim bom tấn Hot chiếu ở tất cả các rạp; các phim còn lại chiếu chọn lọc theo tỷ lệ ~55-70%
      let playsHere = movie.isHot;
      if (!playsHere) {
        const hash = (cIdx * 7 + mIdx * 13) % 10;
        if (movie.id === 'pororo-lau-dai-banh-keo') {
          playsHere = hash < 5 || cinema.isHot;
        } else if (movie.id === 'con-mat-thu-ba') {
          playsHere = hash < 6;
        } else if (movie.id === 'godzilla-tru-khong') {
          playsHere = hash < 6 || cIdx % 3 === 0;
        } else {
          playsHere = hash < 7;
        }
      }

      if (playsHere) {
        movieCinemaMap.get(movie.id).add(cinema.id);
        cinemaMovieMap.get(cinema.id).add(movie.id);

        // Phân hóa số suất thực tế: rạp lớn có tổng 24-36 suất (Hot), rạp vừa 11-17 suất (Nhiều suất), rạp nhỏ 6-9 suất (Thường)
        let slotCount = 2;
        if (cinema.isHot) {
          slotCount = movie.isHot ? (cIdx % 2 === 0 ? 7 : 6) : 3 + ((cIdx + mIdx) % 3);
        } else if (isMajorCity) {
          if (cIdx % 4 === 3) {
            slotCount = movie.isHot ? 2 : 1;
          } else {
            slotCount = movie.isHot ? 3 : 1 + ((cIdx + mIdx) % 2);
          }
        } else {
          slotCount = movie.isHot ? (cIdx % 3 === 0 ? 4 : 2) : 1 + (cIdx % 2);
        }

        const times = TIME_SETS[slotCount] || TIME_SETS[4];
        const roomNum = ((cIdx + mIdx) % 6) + 1;
        const entry = {
          movieId: movie.id,
          cinemaId: cinema.id,
          roomName: `Phòng chiếu 0${roomNum} • 2D Standard`,
          times,
        };
        entries.push(entry);
        cinemaShowtimesMap.get(cinema.id).push(...times);
        pairShowtimesMap.set(`${cinema.id}::${movie.id}`, entry);
      }
    });
  });

  return {
    entries,
    movieCinemaMap,
    cinemaMovieMap,
    cinemaShowtimesMap,
    pairShowtimesMap,
  };
})();

export function getCinemasForMovie(movieId) {
  if (!movieId) return CINEMAS;
  const allowedIds = SHOWTIMES.movieCinemaMap.get(movieId);
  if (!allowedIds) return CINEMAS;
  return CINEMAS.filter((c) => allowedIds.has(c.id));
}

export function getMoviesForCinema(cinemaId) {
  if (!cinemaId) return MOVIES;
  const allowedIds = SHOWTIMES.cinemaMovieMap.get(cinemaId);
  if (!allowedIds) return MOVIES;
  return MOVIES.filter((m) => allowedIds.has(m.id));
}

export function getShowtimesForCinema(cinemaId) {
  return SHOWTIMES.cinemaShowtimesMap.get(cinemaId) || [];
}

export function getShowtimesForCinemaMovie(cinemaId, movieId) {
  const entry = SHOWTIMES.pairShowtimesMap.get(`${cinemaId}::${movieId}`);
  return entry ? entry.times : [];
}

export function getShowtimeEntry(movieId, cinemaId) {
  const found = SHOWTIMES.pairShowtimesMap.get(`${cinemaId}::${movieId}`);
  return (
    found || {
      movieId,
      cinemaId,
      roomName: 'Phòng chiếu 02 • 2D Standard',
      times: TIME_SETS[5],
    }
  );
}
