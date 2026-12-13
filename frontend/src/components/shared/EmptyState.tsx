import React from 'react';

interface EmptyStateProps {
  icon: React.ReactNode;
  title: string;
  description?: string;
  action?: React.ReactNode;
}

export const EmptyState: React.FC<EmptyStateProps> = React.memo(({
  icon,
  title,
  description,
  action,
}) => {
  return (
    <div className="flex flex-col items-center justify-center px-4 py-10">
      <div className="mb-3 flex h-14 w-14 items-center justify-center rounded-full border border-[color-mix(in_srgb,var(--border-light)_70%,transparent)] bg-[var(--bg-base)]">
        {icon}
      </div>
      <h3 className="mb-1 text-[15px] font-medium text-[var(--text-primary)]">{title}</h3>
      {description && (
        <p className="mb-3 max-w-sm text-center text-[12.5px] leading-5 text-[var(--text-muted)]">{description}</p>
      )}
      {action}
    </div>
  );
});
