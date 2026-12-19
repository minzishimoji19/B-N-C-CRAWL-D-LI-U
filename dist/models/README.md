# Hướng dẫn thay thế / nâng cấp Model 3D (.glb / .gltf)

Thư mục `public/models/` dùng để chứa các file mô hình 3D thật (tải từ Sketchfab hoặc các nguồn 3D khác) nếu sau này bạn muốn nâng cấp phòng chiếu mặc định.

## 1. Cách tìm và tải model 3D miễn phí trên Sketchfab
1. Truy cập [Sketchfab](https://sketchfab.com/)
2. Tìm kiếm với các từ khóa: `cinema`, `cinema hall`, `seat`, `theatre`, `movie theater`.
3. Lọc theo **Downloadable** (Có thể tải) và chọn định dạng tải về là **glTF / GLB** (`.glb` là gọn nhất vì gộp tất cả texture vào 1 file duy nhất).
4. **Mẹo tối ưu cho điện thoại 4G**: Nên chọn model có dung lượng dưới **5MB – 10MB** để khách bấm từ quảng cáo tải trang nhanh và mượt.

## 2. Đặt file vào đúng thư mục
- Nếu thay toàn bộ **không gian phòng chiếu**: đặt file vào đường dẫn:
  `public/models/cinema-hall.glb`
- Nếu thay **mô hình chiếc ghế**: đặt file vào đường dẫn:
  `public/models/cinema-seat.glb`

## 3. Bật công tắc sử dụng model mới
Mở file `src/data/cinemaData.js`, tìm phần `MODEL_3D_CONFIG`:

```js
export const MODEL_3D_CONFIG = {
  // Đổi false -> true nếu bạn đã bỏ file cinema-hall.glb vào public/models/
  useCustomHallModel: true,
  customHallModelPath: '/models/cinema-hall.glb',

  // Đổi false -> true nếu bạn đã bỏ file cinema-seat.glb vào public/models/
  useCustomSeatModel: false,
  customSeatModelPath: '/models/cinema-seat.glb',

  // Chỉnh tỷ lệ (scale) nếu model tải về quá to hoặc quá nhỏ
  hallScale: 1,
  hallPosition: [0, 0, 0],
  seatScale: 1,
};
```

> **Lưu ý:** Khi `useCustomHallModel` và `useCustomSeatModel` đang là `false`, trang web sử dụng phòng chiếu 3D dựng sẵn siêu nhẹ (chạy mượt 60fps trên mọi điện thoại) và không tải file `.glb` nên sẽ không gây lỗi thiếu file.
