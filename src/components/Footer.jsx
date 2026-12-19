import React from 'react';
import { Clock, ExternalLink, Film, MessageCircle, Phone, Send } from 'lucide-react';
import { KTEA_CONFIG } from '../config/kteaConfig';

export default function Footer() {
  return (
    <footer className="border-t border-white/10 bg-[#07070b] text-zinc-400 mt-14">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-10 grid grid-cols-1 md:grid-cols-3 gap-8">
        {/* Cột 1: Thương hiệu KTEA */}
        <div className="space-y-3">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-red-600 to-amber-500 flex items-center justify-center text-white shadow-md">
              <Film className="w-5 h-5" />
            </div>
            <div>
              <div className="text-base font-extrabold text-white">
                {KTEA_CONFIG.brandName}
              </div>
              <div className="text-xs font-semibold text-amber-400">
                {KTEA_CONFIG.brandTagline}
              </div>
            </div>
          </div>
          <p className="text-xs leading-relaxed text-zinc-400">
            Trải nghiệm xem trước góc nhìn ghế 3D chuẩn từng hàng ghế và đặt vé CGV 2D giá ưu đãi đối tác toàn quốc, chốt đơn nhanh gọn qua Zalo.
          </p>
          <div className="inline-flex items-center gap-1.5 text-xs text-zinc-300">
            <Clock className="w-3.5 h-3.5 text-amber-400" />
            <span>Hỗ trợ: {KTEA_CONFIG.supportHours}</span>
          </div>
        </div>

        {/* Cột 2: KTEA Services */}
        <div className="space-y-3">
          <h4 className="text-sm font-bold text-white uppercase tracking-wider">
            KTEA Services
          </h4>
          <ul className="space-y-2">
            {KTEA_CONFIG.otherServices.map((svc) => (
              <li key={svc.title}>
                <a
                  href={svc.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="group flex items-center justify-between rounded-lg bg-white/[0.02] hover:bg-white/[0.06] border border-white/5 px-3 py-2 transition"
                >
                  <div>
                    <div className="text-xs font-semibold text-zinc-200 group-hover:text-amber-300 transition">
                      {svc.title}
                    </div>
                    <div className="text-[11px] text-zinc-500">{svc.description}</div>
                  </div>
                  <ExternalLink className="w-3.5 h-3.5 text-zinc-500 group-hover:text-amber-300 shrink-0" />
                </a>
              </li>
            ))}
          </ul>
        </div>

        {/* Cột 3: Liên hệ nhanh */}
        <div className="space-y-3">
          <h4 className="text-sm font-bold text-white uppercase tracking-wider">
            Liên hệ chốt vé nhanh
          </h4>
          <div className="space-y-2 text-xs">
            <a
              href={KTEA_CONFIG.zaloUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="flex items-center gap-2.5 rounded-xl bg-sky-500/10 hover:bg-sky-500/20 border border-sky-500/30 px-3.5 py-2.5 text-sky-200 font-semibold transition"
            >
              <MessageCircle className="w-4 h-4 text-sky-400" />
              <span>Zalo KTEA (Chốt vé ưu đãi)</span>
            </a>

            <a
              href={`tel:${KTEA_CONFIG.hotline.replace(/\s+/g, '')}`}
              className="flex items-center gap-2.5 rounded-xl bg-white/[0.03] hover:bg-white/[0.07] border border-white/10 px-3.5 py-2.5 text-zinc-200 transition"
            >
              <Phone className="w-4 h-4 text-emerald-400" />
              <span>Hotline: {KTEA_CONFIG.hotline}</span>
            </a>

            <div className="grid grid-cols-2 gap-2 pt-1">
              <a
                href={KTEA_CONFIG.facebookUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center justify-center gap-1.5 rounded-xl bg-white/[0.03] hover:bg-white/[0.07] border border-white/10 px-3 py-2 text-zinc-300 transition"
              >
                <ExternalLink className="w-3.5 h-3.5 text-blue-400" />
                <span>Facebook</span>
              </a>
              <a
                href={KTEA_CONFIG.telegramUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center justify-center gap-1.5 rounded-xl bg-white/[0.03] hover:bg-white/[0.07] border border-white/10 px-3 py-2 text-zinc-300 transition"
              >
                <Send className="w-3.5 h-3.5 text-cyan-400" />
                <span>Telegram</span>
              </a>
            </div>
          </div>
        </div>
      </div>

      <div className="border-t border-white/5 py-4 text-center text-[11px] text-zinc-500">
        © {new Date().getFullYear()} KTEA Services • CGV Cinema 3D Preview Landing Page
      </div>
    </footer>
  );
}
