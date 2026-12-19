import React from 'react';
import { Check } from 'lucide-react';

export default function StepProgress({
  bookingMode = 'by_movie',
  currentStep,
  maxReachedStep,
  onStepClick,
}) {
  const steps =
    bookingMode === 'by_cinema'
      ? [
          { id: 1, shortLabel: 'Rạp', fullLabel: '1. Chọn Rạp' },
          { id: 2, shortLabel: 'Phim', fullLabel: '2. Chọn Phim' },
          { id: 3, shortLabel: 'Suất', fullLabel: '3. Suất chiếu' },
          { id: 4, shortLabel: 'Ghế 3D', fullLabel: '4. Xem 3D & Ghế' },
          { id: 5, shortLabel: 'Zalo', fullLabel: '5. Chốt Zalo' },
        ]
      : [
          { id: 1, shortLabel: 'Phim', fullLabel: '1. Chọn Phim' },
          { id: 2, shortLabel: 'Rạp', fullLabel: '2. Chọn Rạp' },
          { id: 3, shortLabel: 'Suất', fullLabel: '3. Suất chiếu' },
          { id: 4, shortLabel: 'Ghế 3D', fullLabel: '4. Xem 3D & Ghế' },
          { id: 5, shortLabel: 'Zalo', fullLabel: '5. Chốt Zalo' },
        ];

  return (
    <div className="mb-6 rounded-2xl border border-white/10 bg-cinema-surface/90 p-3 sm:p-4">
      <div className="grid grid-cols-5 gap-1.5 sm:gap-3">
        {steps.map((step) => {
          const isActive = currentStep === step.id;
          const isDone = currentStep > step.id;
          const isClickable = step.id <= maxReachedStep;

          return (
            <button
              key={step.id}
              type="button"
              disabled={!isClickable}
              onClick={() => isClickable && onStepClick(step.id)}
              className={`group flex flex-col items-center gap-1.5 rounded-xl px-1 py-2 text-center transition sm:flex-row sm:justify-center sm:gap-2 sm:px-3 ${
                isActive
                  ? 'bg-cgv-red/15 text-white ring-1 ring-cgv-red/60'
                  : isDone
                    ? 'bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/15'
                    : isClickable
                      ? 'text-zinc-300 hover:bg-white/5'
                      : 'cursor-not-allowed text-zinc-600'
              }`}
            >
              <span
                className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold ${
                  isActive
                    ? 'bg-cgv-red text-white'
                    : isDone
                      ? 'bg-emerald-500 text-black'
                      : 'bg-white/10 text-zinc-400'
                }`}
              >
                {isDone ? <Check className="h-3.5 w-3.5 stroke-[3]" /> : step.id}
              </span>
              <span className="text-[11px] font-semibold leading-tight sm:hidden">
                {step.shortLabel}
              </span>
              <span className="hidden text-xs font-semibold sm:inline">{step.fullLabel}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
