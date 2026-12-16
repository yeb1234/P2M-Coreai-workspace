import React from 'react';

interface PageTitleProps {
  title: string;
  subtitle?: string;
  icon?: React.ReactNode;
  action?: React.ReactNode;
  dev?: boolean;
}

export const PageTitle: React.FC<PageTitleProps> = React.memo(({ title, subtitle, icon, action, dev }) => {
  return (
    <div className="page-title mb-5 flex flex-col gap-3 border-b border-[color-mix(in_srgb,var(--border-light)_72%,transparent)] pb-4 pt-1 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between md:pt-0">
      <div className="page-title-main flex min-w-0 items-center gap-3.5">
        {icon && (
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-[12px] border border-[color-mix(in_srgb,var(--accent)_16%,var(--border-light))] bg-[var(--accent-bg)] text-[var(--accent)] shadow-[inset_0_1px_0_rgba(255,255,255,0.65)]">
            {icon}
          </span>
        )}
        <div className="min-w-0">
          <div className="flex min-w-0 items-center gap-2">
            <h2 className="truncate text-[1.3rem] font-semibold leading-[1.2] tracking-[-0.02em] text-[var(--text-primary)] md:text-[1.45rem]">
              {title}
            </h2>
            {dev && (
              <span
                title="这个页面使用示例数据，功能与交互仍在完善"
                className="shrink-0 rounded-full border border-[color-mix(in_srgb,var(--warn)_28%,transparent)] bg-[var(--warn-bg)] px-2 py-0.5 text-[10px] font-medium text-[var(--warn)]"
              >
                演示数据
              </span>
            )}
          </div>
          {subtitle && (
            <p className="mt-1 max-w-3xl text-[12.5px] leading-5 text-[var(--text-muted)]">{subtitle}</p>
          )}
        </div>
      </div>
      {action && <div className="page-title-action flex min-w-0 max-w-full items-center gap-2">{action}</div>}
    </div>
  );
});
