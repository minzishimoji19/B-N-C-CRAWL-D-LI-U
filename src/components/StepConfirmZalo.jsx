import React, { useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  Calendar,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  ExternalLink,
  Film,
  MapPin,
  MessageCircle,
  Minus,
  Plus,
  Popcorn,
  ShieldCheck,
  Ticket,
} from 'lucide-react';
import { KTEA_CONFIG } from '../config/kteaConfig';
import { formatVND } from '../data/cinemaData';
import { HAS_REALTIME_SEAT_API, verifySeatsAvailability } from '../services/cinemaApi';

async function copyTextToClipboard(text) {
  if (navigator?.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Fallback bên dưới
    }
  }
  try {
    const textarea = document.createElement('textarea');
    textarea.value = text;
    textarea.setAttribute('readonly', '');
    textarea.style.position = 'fixed';
    textarea.style.top = '-9999px';
    document.body.appendChild(textarea);
    textarea.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(textarea);
    return ok;
  } catch {
    return false;
  }
}

export default function StepConfirmZalo({
  cinema,
  movie,
  selectedDate,
  showtime,
  selectedSeats = [],
  comboQuantities = {},
  onChangeComboQty,
  note = '',
  onChangeNote,
  onBackToSeats,
}) {
  const [isVerifying, setIsVerifying] = useState(false);
  const [unavailableError, setUnavailableError] = useState('');
  const [toastMsg, setToastMsg] = useState('');
  const [showPreview, setShowPreview] = useState(false);

  const ticketCount = useMemo(
    () => selectedSeats.reduce((sum, s) => sum + (s.span || 1), 0),
    [selectedSeats]
  );

  const seatPricing = useMemo(() => {
    const baseOrig = showtime?.originalBasePrice || 110000;
    const baseKtea = showtime?.kteaBasePrice || 85000;

    return selectedSeats.reduce(
      (acc, seat) => {
        const span = seat.span || 1;
        const orig =
          seat.originalPrice ||
          (seat.type === 'sweetbox'
            ? baseOrig * 2 + 20000
            : seat.type === 'vip'
              ? baseOrig + 15000
              : baseOrig * span);
        const ktea =
          seat.kteaPrice ||
          (seat.type === 'sweetbox'
            ? baseKtea * 2 + 10000
            : seat.type === 'vip'
              ? baseKtea + 10000
              : baseKtea * span);
        acc.originalTotal += orig;
        acc.kteaTotal += ktea;
        return acc;
      },
      { originalTotal: 0, kteaTotal: 0 }
    );
  }, [selectedSeats, showtime]);

  const selectedCombos = useMemo(() => {
    return KTEA_CONFIG.combos
      .map((combo) => ({
        ...combo,
        qty: comboQuantities[combo.id] || 0,
      }))
      .filter((c) => c.qty > 0);
  }, [comboQuantities]);

  const comboTotal = useMemo(
    () => selectedCombos.reduce((sum, c) => sum + c.price * c.qty, 0),
    [selectedCombos]
  );

  const grandOriginalTotal = seatPricing.originalTotal + comboTotal;
  const grandKteaTotal = seatPricing.kteaTotal + comboTotal;
  const savedAmount = Math.max(0, grandOriginalTotal - grandKteaTotal);

  const zaloMessage = useMemo(() => {
    const seatCodes = selectedSeats.map((s) => s.code).join(', ') || 'Chưa chọn';
    const comboLines =
      selectedCombos.length > 0
        ? selectedCombos.map((c) => `- ${c.name} x${c.qty} (${formatVND(c.price * c.qty)})`).join('\n')
        : '- Không chọn combo';

    const seatLine = HAS_REALTIME_SEAT_API
      ? `• Ghế đã chọn (${ticketCount} vé): ${seatCodes}`
      : `• Ghế mong muốn: ${seatCodes} (${ticketCount} vé - nhờ check trống)`;

    return [
      '[ĐẶT VÉ CGV 2D - KTEA]',
      `• Phim: ${movie?.title || 'Chưa chọn'}`,
      `• Rạp: ${cinema?.name || 'Chưa chọn'}`,
      `• Suất chiếu: ${showtime?.startTime || ''} | ${selectedDate || ''} | ${showtime?.roomName || 'Cinema 2D'} | ${showtime?.formatLabel || '2D'} (${showtime?.languageType || 'Phụ đề Việt'})`,
      seatLine,
      `• Combo bắp nước:\n${comboLines}`,
      `• Tạm tính ưu đãi KTEA: ${formatVND(grandKteaTotal)} (Tiết kiệm ${formatVND(savedAmount)})`,
      note?.trim() ? `• Ghi chú: ${note.trim()}` : null,
      'Nhờ KTEA kiểm tra & giữ vé giúp mình nhé!',
    ]
      .filter(Boolean)
      .join('\n');
  }, [
    movie?.title,
    cinema?.name,
    showtime,
    selectedDate,
    selectedSeats,
    ticketCount,
    selectedCombos,
    grandKteaTotal,
    savedAmount,
    note,
  ]);

  const triggerToast = (msg) => {
    setToastMsg(msg);
    setTimeout(() => {
      setToastMsg('');
    }, 3500);
  };

  const handleCheckoutZalo = async () => {
    setUnavailableError('');
    setIsVerifying(true);
    try {
      const seatIds = selectedSeats.map((s) => s.id);
      const res = await verifySeatsAvailability(showtime?.id, seatIds);
      if (!res.ok) {
        const lostList =
          res.unavailableSeatCodes?.length > 0
            ? res.unavailableSeatCodes
            : (res.unavailableSeats || []).map((s) => s.code);
        const lostCodes = lostList.join(', ');
        setUnavailableError(
          `Rất tiếc! Ghế ${lostCodes} vừa có người đặt hoặc đang được giữ. Vui lòng quay lại Bước 4 để chọn ghế khác.`
        );
        return;
      }

      await copyTextToClipboard(zaloMessage);
      triggerToast('Đã copy đơn đặt vé! Đang chuyển sang Zalo KTEA...');
      window.open(KTEA_CONFIG.zaloUrl, '_blank', 'noopener,noreferrer');
    } catch (err) {
      setUnavailableError(err?.message || 'Không thể kiểm tra tình trạng ghế, vui lòng thử lại.');
    } finally {
      setIsVerifying(false);
    }
  };

  const handleCopyOnly = async () => {
    await copyTextToClipboard(zaloMessage);
    triggerToast('Đã copy nội dung đơn đặt vé!');
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          {movie && (
            <div className="inline-flex items-center gap-1.5 rounded-lg bg-white/5 border border-white/10 px-3 py-1.5 text-xs text-zinc-200">
              <Film className="w-3.5 h-3.5 text-red-400" />
              <span className="font-semibold truncate max-w-[180px]">{movie.title}</span>
            </div>
          )}
          {cinema && (
            <div className="inline-flex items-center gap-1.5 rounded-lg bg-white/5 border border-white/10 px-3 py-1.5 text-xs text-zinc-200">
              <MapPin className="w-3.5 h-3.5 text-amber-400" />
              <span className="font-medium truncate max-w-[200px]">{cinema.name}</span>
            </div>
          )}
        </div>

        <button
          type="button"
          onClick={onBackToSeats}
          className="inline-flex items-center gap-1.5 rounded-xl bg-white/5 hover:bg-white/10 border border-white/15 px-3.5 py-2 text-xs font-semibold text-zinc-200 transition cursor-pointer"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          <span>Đổi ghế</span>
        </button>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* Cột trái: Combo KTEA + Bảng giá tham khảo */}
        <div className="lg:col-span-6 space-y-5">
          <div className="rounded-2xl border border-white/10 bg-[#14141c] p-4 sm:p-5 space-y-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Popcorn className="w-5 h-5 text-amber-400" />
                <h3 className="text-base font-bold text-white">Combo Bắp Nước KTEA</h3>
              </div>
              <span className="text-[11px] font-semibold text-amber-300 bg-amber-500/15 border border-amber-500/30 px-2 py-0.5 rounded-full">
                Giá ưu đãi đối tác
              </span>
            </div>

            <div className="space-y-3">
              {KTEA_CONFIG.combos.map((combo) => {
                const qty = comboQuantities[combo.id] || 0;
                return (
                  <div
                    key={combo.id}
                    className={`rounded-xl border p-3.5 flex items-center justify-between gap-3 transition ${
                      qty > 0
                        ? 'bg-amber-500/10 border-amber-400/40'
                        : 'bg-white/[0.02] border-white/10'
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="text-sm font-bold text-white">{combo.name}</div>
                      <div className="text-xs text-zinc-400 mt-0.5">{combo.description}</div>
                      <div className="text-sm font-extrabold text-amber-300 mt-1">
                        {formatVND(combo.price)}
                      </div>
                    </div>

                    <div className="inline-flex items-center gap-2 rounded-xl bg-black/40 border border-white/10 p-1 shrink-0">
                      <button
                        type="button"
                        disabled={qty <= 0}
                        onClick={() => onChangeComboQty?.(combo.id, Math.max(0, qty - 1))}
                        className="w-7 h-7 rounded-lg flex items-center justify-center bg-white/5 hover:bg-white/15 text-zinc-200 disabled:opacity-30 cursor-pointer disabled:cursor-not-allowed"
                        aria-label={`Giảm ${combo.name}`}
                      >
                        <Minus className="w-3.5 h-3.5" />
                      </button>
                      <span className="w-6 text-center text-sm font-bold text-white">
                        {qty}
                      </span>
                      <button
                        type="button"
                        onClick={() => onChangeComboQty?.(combo.id, Math.min(10, qty + 1))}
                        className="w-7 h-7 rounded-lg flex items-center justify-center bg-amber-400 hover:brightness-110 text-zinc-950 cursor-pointer"
                        aria-label={`Tăng ${combo.name}`}
                      >
                        <Plus className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Khung giá vé 2D tham khảo */}
          <div className="rounded-2xl border border-white/10 bg-[#14141c] p-4 sm:p-5 space-y-3">
            <div className="flex items-center gap-2 text-sm font-bold text-white">
              <ShieldCheck className="w-4 h-4 text-emerald-400" />
              <span>Khung giá vé CGV 2D ưu đãi KTEA tham khảo</span>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {KTEA_CONFIG.ticketPriceReference.map((item) => (
                <div
                  key={item.label}
                  className="rounded-xl bg-white/[0.03] border border-white/10 p-3"
                >
                  <div className="text-xs text-zinc-400">{item.label}</div>
                  <div className="text-base font-black text-amber-300 mt-0.5">
                    {item.range}
                  </div>
                  <div className="text-[11px] text-zinc-500 mt-0.5">{item.note}</div>
                </div>
              ))}
            </div>
          </div>
        </div>

        {/* Cột phải: Tóm tắt đơn + Check ghế + Chốt Zalo */}
        <div className="lg:col-span-6 space-y-4">
          <div className="rounded-2xl border border-amber-400/25 bg-[#14141c] p-5 space-y-4 shadow-xl">
            <h3 className="text-base font-bold text-white border-b border-white/10 pb-3">
              Tóm tắt đơn đặt vé
            </h3>

            <div className="space-y-3 text-sm">
              <div className="flex items-start gap-2.5">
                <Film className="w-4 h-4 text-red-400 mt-0.5 shrink-0" />
                <div>
                  <div className="text-xs text-zinc-400">Phim</div>
                  <div className="font-bold text-white">{movie?.title || 'Chưa chọn'}</div>
                </div>
              </div>

              <div className="flex items-start gap-2.5">
                <MapPin className="w-4 h-4 text-amber-400 mt-0.5 shrink-0" />
                <div>
                  <div className="text-xs text-zinc-400">Rạp CGV</div>
                  <div className="font-semibold text-zinc-100">{cinema?.name || 'Chưa chọn'}</div>
                </div>
              </div>

              <div className="flex items-start gap-2.5">
                <Calendar className="w-4 h-4 text-sky-400 mt-0.5 shrink-0" />
                <div>
                  <div className="text-xs text-zinc-400">Suất chiếu</div>
                  <div className="font-semibold text-zinc-100">
                    {showtime?.startTime} • {selectedDate} • {showtime?.roomName} •{' '}
                    {showtime?.formatLabel || '2D'} ({showtime?.languageType})
                  </div>
                </div>
              </div>

              <div className="flex items-start gap-2.5">
                <Ticket className="w-4 h-4 text-emerald-400 mt-0.5 shrink-0" />
                <div className="flex-1">
                  <div className="text-xs text-zinc-400">Ghế đã chọn ({ticketCount} vé)</div>
                  <div className="flex flex-wrap gap-1.5 mt-1">
                    {selectedSeats.map((seat) => (
                      <span
                        key={seat.id}
                        className="rounded-md bg-amber-400/15 border border-amber-400/40 px-2 py-0.5 text-xs font-bold text-amber-200"
                      >
                        {seat.code}
                      </span>
                    ))}
                  </div>
                </div>
              </div>
            </div>

            {selectedCombos.length > 0 && (
              <div className="border-t border-white/10 pt-3 space-y-1.5 text-xs">
                <div className="text-zinc-400 font-semibold">Combo đã chọn:</div>
                {selectedCombos.map((c) => (
                  <div key={c.id} className="flex justify-between text-zinc-200">
                    <span>
                      {c.name} × {c.qty}
                    </span>
                    <span className="font-semibold">{formatVND(c.price * c.qty)}</span>
                  </div>
                ))}
              </div>
            )}

            {/* Ghi chú thêm */}
            <div className="border-t border-white/10 pt-3">
              <label className="block text-xs font-semibold text-zinc-300 mb-1.5">
                Ghi chú cho KTEA (tuỳ chọn)
              </label>
              <input
                type="text"
                value={note}
                onChange={(e) => onChangeNote?.(e.target.value)}
                placeholder="Ví dụ: Lấy bắp phô mai + ít đá, cần xuất vé sớm..."
                className="w-full rounded-xl bg-black/40 border border-white/15 px-3 py-2 text-xs sm:text-sm text-white placeholder:text-zinc-500 focus:outline-none focus:border-amber-400"
              />
            </div>

            {/* Tổng tiền */}
            <div className="border-t border-white/10 pt-4 flex items-end justify-between gap-3">
              <div>
                <div className="text-xs text-zinc-400">Tổng thanh toán ưu đãi</div>
                {savedAmount > 0 && (
                  <div className="mt-1 inline-flex items-center gap-1 rounded-full bg-emerald-500/20 border border-emerald-500/35 px-2.5 py-0.5 text-[11px] font-bold text-emerald-300">
                    Tiết kiệm {formatVND(savedAmount)}
                  </div>
                )}
              </div>
              <div className="text-right">
                {grandOriginalTotal > grandKteaTotal && (
                  <div className="text-xs text-zinc-500 line-through">
                    {formatVND(grandOriginalTotal)}
                  </div>
                )}
                <div className="text-2xl font-black text-amber-300">
                  {formatVND(grandKteaTotal)}
                </div>
              </div>
            </div>

            {/* Cảnh báo nếu ghế bị người khác đặt */}
            {unavailableError && (
              <div className="rounded-xl border border-red-500/40 bg-red-950/35 p-3.5 text-xs sm:text-sm text-red-200 space-y-2.5">
                <div className="flex items-start gap-2">
                  <AlertTriangle className="w-4 h-4 text-red-400 shrink-0 mt-0.5" />
                  <span>{unavailableError}</span>
                </div>
                <button
                  type="button"
                  onClick={onBackToSeats}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-red-600 hover:bg-red-500 px-3 py-1.5 text-xs font-bold text-white cursor-pointer"
                >
                  <ArrowLeft className="w-3.5 h-3.5" />
                  <span>Quay lại Bước 4 chọn lại ghế</span>
                </button>
              </div>
            )}

            {/* Toast xác nhận copy */}
            {toastMsg && (
              <div className="rounded-xl border border-emerald-500/40 bg-emerald-950/35 px-3.5 py-2.5 text-xs font-semibold text-emerald-200 flex items-center gap-2">
                <Check className="w-4 h-4 text-emerald-400 shrink-0" />
                <span>{toastMsg}</span>
              </div>
            )}

            {/* Nút chốt vé chính */}
            <button
              type="button"
              disabled={isVerifying || selectedSeats.length === 0}
              onClick={handleCheckoutZalo}
              className="w-full inline-flex items-center justify-center gap-2.5 rounded-xl bg-gradient-to-r from-blue-600 via-sky-500 to-cyan-500 px-5 py-3.5 text-sm sm:text-base font-extrabold text-white shadow-lg shadow-sky-950/40 hover:brightness-110 transition cursor-pointer disabled:opacity-50"
            >
              <MessageCircle className="w-5 h-5" />
              <span>
                {isVerifying ? 'Đang kiểm tra ghế trống...' : 'Copy đơn & Chốt vé qua Zalo'}
              </span>
              <ExternalLink className="w-4 h-4 opacity-85" />
            </button>

            {/* Xem trước tin nhắn & copy lại */}
            <div className="border-t border-white/10 pt-3">
              <div className="flex items-center justify-between gap-2">
                <button
                  type="button"
                  onClick={() => setShowPreview((v) => !v)}
                  className="inline-flex items-center gap-1.5 text-xs font-semibold text-zinc-400 hover:text-white cursor-pointer"
                >
                  {showPreview ? (
                    <ChevronUp className="w-3.5 h-3.5" />
                  ) : (
                    <ChevronDown className="w-3.5 h-3.5" />
                  )}
                  <span>Xem trước nội dung tin nhắn gửi Zalo</span>
                </button>

                <button
                  type="button"
                  onClick={handleCopyOnly}
                  className="inline-flex items-center gap-1 text-xs font-semibold text-amber-300 hover:text-amber-200 cursor-pointer"
                >
                  <Copy className="w-3.5 h-3.5" />
                  <span>Copy lại tin nhắn</span>
                </button>
              </div>

              {showPreview && (
                <pre className="mt-3 rounded-xl bg-black/50 border border-white/10 p-3 text-[11px] leading-relaxed text-zinc-300 whitespace-pre-wrap font-mono">
                  {zaloMessage}
                </pre>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
