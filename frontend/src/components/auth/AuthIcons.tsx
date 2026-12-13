import React from 'react';

interface IconProps {
  size?: number;
  className?: string;
}

const Icon: React.FC<IconProps & { children: React.ReactNode }> = ({ size = 16, className, children }) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth={1.8}
    strokeLinecap="round"
    strokeLinejoin="round"
    className={className}
    aria-hidden="true"
    focusable="false"
  >
    {children}
  </svg>
);

export const AlertCircle: React.FC<IconProps> = (props) => (
  <Icon {...props}>
    <circle cx="12" cy="12" r="9" />
    <path d="M12 8v4" />
    <path d="M12 16h.01" />
  </Icon>
);

export const ArrowRight: React.FC<IconProps> = (props) => (
  <Icon {...props}>
    <path d="M5 12h14" />
    <path d="m13 6 6 6-6 6" />
  </Icon>
);

export const Eye: React.FC<IconProps> = (props) => (
  <Icon {...props}>
    <path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12Z" />
    <circle cx="12" cy="12" r="2.5" />
  </Icon>
);

export const EyeOff: React.FC<IconProps> = (props) => (
  <Icon {...props}>
    <path d="M3 3 21 21" />
    <path d="M10.6 6.2A10.9 10.9 0 0 1 12 6c6.5 0 10 6 10 6a17 17 0 0 1-3.2 3.7" />
    <path d="M6.3 6.4A17.6 17.6 0 0 0 2 12s3.5 6 10 6a10.6 10.6 0 0 0 4.1-.8" />
    <path d="M9.9 9.9a3 3 0 0 0 4.2 4.2" />
  </Icon>
);

export const Loader2: React.FC<IconProps> = (props) => (
  <Icon {...props}>
    <path d="M21 12a9 9 0 1 1-5.1-8.1" />
  </Icon>
);

export const LockKeyhole: React.FC<IconProps> = (props) => (
  <Icon {...props}>
    <rect x="5" y="10" width="14" height="10" rx="2" />
    <path d="M8 10V7a4 4 0 0 1 8 0v3" />
    <circle cx="12" cy="15" r="1.1" fill="currentColor" stroke="none" />
  </Icon>
);

export const ShieldCheck: React.FC<IconProps> = (props) => (
  <Icon {...props}>
    <path d="M12 3 5 6v5c0 4.5 3 7.6 7 9 4-1.4 7-4.5 7-9V6l-7-3Z" />
    <path d="m9 12 2 2 4-4" />
  </Icon>
);

export const Sparkles: React.FC<IconProps> = (props) => (
  <Icon {...props}>
    <path d="m12 3 1.7 4.3L18 9l-4.3 1.7L12 15l-1.7-4.3L6 9l4.3-1.7L12 3Z" />
    <path d="m18.5 15 .8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8.8-2.2Z" />
  </Icon>
);

export const UserRound: React.FC<IconProps> = (props) => (
  <Icon {...props}>
    <circle cx="12" cy="8" r="3.5" />
    <path d="M5 20c.8-3.4 3.5-5 7-5s6.2 1.6 7 5" />
  </Icon>
);

export const CheckSquare: React.FC<IconProps> = (props) => (
  <Icon {...props}>
    <rect x="4" y="4" width="16" height="16" rx="3" />
    <path d="m8 12 2.5 2.5L16 9" />
  </Icon>
);

export const CalendarDays: React.FC<IconProps> = (props) => (
  <Icon {...props}>
    <rect x="4" y="5" width="16" height="15" rx="2.5" />
    <path d="M8 3v4M16 3v4M4 10h16" />
    <path d="M8 14h.01M12 14h.01M16 14h.01M8 17h.01M12 17h.01" />
  </Icon>
);

export const NotebookPen: React.FC<IconProps> = (props) => (
  <Icon {...props}>
    <path d="M6 3h10a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z" />
    <path d="M8 7h6M8 11h4" />
    <path d="m14.5 15.5 3-3 1.5 1.5-3 3H14.5v-1.5Z" />
  </Icon>
);

export const PlaySquare: React.FC<IconProps> = (props) => (
  <Icon {...props}>
    <rect x="3.5" y="4.5" width="17" height="15" rx="3" />
    <path d="m10 9 5 3-5 3V9Z" />
  </Icon>
);

export const BookOpenCheck: React.FC<IconProps> = (props) => (
  <Icon {...props}>
    <path d="M4 5.5c2.7-.9 5.3-.5 8 1.2 2.7-1.7 5.3-2.1 8-1.2v13c-2.7-.9-5.3-.5-8 1.2-2.7-1.7-5.3-2.1-8-1.2v-13Z" />
    <path d="M12 6.7v13" />
    <path d="m15.5 10.5 1.2 1.2 2.3-2.4" />
  </Icon>
);

export const ChartBar: React.FC<IconProps> = (props) => (
  <Icon {...props}>
    <path d="M5 20V10M12 20V4M19 20v-6" />
    <path d="M3 20h18" />
  </Icon>
);

export const Bot: React.FC<IconProps> = (props) => (
  <Icon {...props}>
    <rect x="4" y="7" width="16" height="12" rx="3" />
    <path d="M12 4v3M9 12h.01M15 12h.01M9 16h6" />
  </Icon>
);

export const Settings2: React.FC<IconProps> = (props) => (
  <Icon {...props}>
    <path d="M4 7h10M18 7h2M4 17h2M10 17h10" />
    <circle cx="16" cy="7" r="2" />
    <circle cx="8" cy="17" r="2" />
  </Icon>
);
