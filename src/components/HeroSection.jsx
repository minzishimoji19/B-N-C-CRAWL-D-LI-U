import React from 'react';

export default function HeroSection({ onStartBooking }) {
  return (
    <section className="relative z-10 px-4 pb-6 pt-3 sm:px-6 sm:pb-8 sm:pt-4">
      <div className="mx-auto max-w-4xl text-center">
        <h1 className="mx-auto max-w-3xl bg-gradient-to-r from-cgv-gold via-amber-300 to-orange-500 bg-clip-text pb-2 pt-1 text-2xl/[1.28] font-extrabold tracking-normal text-transparent sm:text-4xl/[1.25] lg:text-5xl/[1.25]">
          Trải nghiệm góc nhìn 180°
          <br />
          chân thực như tại rạp
        </h1>

        <div className="mt-5 flex justify-center">
          <button
            type="button"
            onClick={onStartBooking}
            className="inline-flex w-full max-w-xs items-center justify-center rounded-2xl bg-gradient-to-r from-cgv-red via-rose-600 to-amber-500 px-7 py-3.5 text-sm font-extrabold tracking-wide text-white shadow-xl shadow-cgv-red/30 transition hover:brightness-110 active:scale-[0.98] sm:w-auto sm:text-base"
          >
            ĐẶT VÉ NGAY
          </button>
        </div>
      </div>
    </section>
  );
}
