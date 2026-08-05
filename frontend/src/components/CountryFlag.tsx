import React from 'react';
import './CountryFlag.css';

const CODES: Record<string, string> = {
  USA: 'US', UK: 'GB', FRANCE: 'FR', GERMANY: 'DE', RUSSIA: 'RU', INDIA: 'IN',
  VATICAN_CITY: 'VA', SAUDI_ARABIA: 'SA', JEFF: 'JF', NDONGO: 'ND', JAPAN: 'JP',
  AUSTRALIA: 'AU', MEXICO: 'MX', COLOMBIA: 'CO', NORMAL: 'WC',
};

export default function CountryFlag({ country, size = 'md' }: { country: string; size?: 'sm' | 'md' | 'lg' }) {
  return (
    <span
      className={`country-flag country-flag--${country.toLowerCase()} country-flag--${size}`}
      role="img"
      aria-label={`${country.replace(/_/g, ' ')} flag`}
    >
      <span>{CODES[country] ?? country.slice(0, 2)}</span>
    </span>
  );
}
