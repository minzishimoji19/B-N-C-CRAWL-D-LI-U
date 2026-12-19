import React, { useState } from 'react';
import { ArrowUpRight } from 'lucide-react';
import { KTEA_SERVICES_URL } from '../config/kteaConfig';

function CgvSvgFallback() {
  return (
    <svg
      width="72"
      height="32"
      viewBox="0 0 72 32"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-label="CGV"
      className="h-8 w-auto sm:h-9"
    >
      <text
        x="0"
        y="24"
        fill="#E71A0F"
        fontFamily="Arial Black, Impact, system-ui, sans-serif"
        fontWeight="900"
        fontSize="26"
        letterSpacing="-0.5"
      >
        CGV
      </text>
    </svg>
  );
}

export default function Header() {
  const [logoFailed, setLogoFailed] = useState(false);

  return (
    <header className="relative z-20">
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-3 px-4 py-3.5 sm:px-6">
        <a href="#top" className="inline-flex items-center">
          {logoFailed ? (
            <CgvSvgFallback />
          ) : (
            <img
              src="/cgv-logo.png"
              alt="CGV"
              onError={() => setLogoFailed(true)}
              className="h-8 w-auto object-contain sm:h-9"
            />
          )}
        </a>

        <a
          href={KTEA_SERVICES_URL}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-1.5 rounded-full border border-cgv-gold/40 bg-cgv-gold/10 px-3.5 py-1.5 text-xs font-bold tracking-wide text-cgv-gold transition hover:bg-cgv-gold hover:text-black active:scale-95"
        >
          <span>KTEA SERVICES</span>
          <ArrowUpRight className="h-3.5 w-3.5" />
        </a>
      </div>
    </header>
  );
}
