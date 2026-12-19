// ============================================================================
// DỮ LIỆU SƠ ĐỒ GHẾ MẪU CHUẨN API CGV (TÁCH BIỆT HOÀN TOÀN KHỎI LOGIC 3D)
// Sau này chỉ cần thay thế hàm getMockSeatLayout / truyền dữ liệu từ API thật
// mà không cần chỉnh sửa code dựng phòng chiếu 3D.
// ============================================================================

function buildStandardLayout() {
  const rowLabels = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H'];
  const seats = [];

  rowLabels.forEach((row, rowIndex) => {
    if (row === 'H') {
      for (let i = 0; i < 5; i++) {
        const leftNum = i * 2 + 1;
        const rightNum = leftNum + 1;
        const code = `${row}${leftNum}-${row}${rightNum}`;
        seats.push({
          id: code,
          row,
          rowIndex,
          col: leftNum,
          code,
          type: 'sweetbox',
          span: 2,
          status: 'available',
        });
      }
      return;
    }

    for (let col = 1; col <= 10; col++) {
      const isCenter = col >= 3 && col <= 8;
      const type = rowIndex >= 2 && isCenter ? 'vip' : 'standard';
      const code = `${row}${col}`;
      seats.push({
        id: code,
        row,
        rowIndex,
        col,
        code,
        type,
        span: 1,
        status: 'available',
      });
    }
  });

  return {
    formatId: 'standard',
    rows: rowLabels.length,
    cols: 10,
    aisleCols: [],
    rowLabels,
    defaultSeatCode: 'E5',
    seats,
  };
}

export const STANDARD_SEAT_LAYOUT = buildStandardLayout();

export function getMockSeatLayout() {
  return STANDARD_SEAT_LAYOUT;
}
