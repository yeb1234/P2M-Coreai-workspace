import React, { useEffect, useId, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, Loader2, X } from 'lucide-react';
import { reportInterviewQuestion } from '../../lib/interviewApi';
import type { QuestionReportReason } from '../../data/interview/types';

/** 题目纠错的原因分类；后端 _REPORT_REASONS 必须与此保持一致。 */
const REPORT_REASONS: Array<{
  value: QuestionReportReason;
  label: string;
  hint: string;
}> = [
  { value: 'stem', label: '题目描述有误', hint: '题干、条件、题号或原书页码不对' },
  { value: 'ambiguous', label: '指代/上下文不清', hint: '离开原书或项目背景后，看不懂在问什么' },
  { value: 'answer', label: '参考答案有误', hint: '答案逻辑、结论或代码有问题' },
  { value: 'rubric', label: '评分点/追问有误', hint: '评分点缺失，或追问和题目对不上' },
  { value: 'classification', label: '分类/标签有误', hint: '组别、题型、难度或来源标错' },
  { value: 'typo', label: '错别字/排版', hint: '文字、标点或 Markdown 渲染有问题' },
  { value: 'other', label: '其他问题', hint: '不属于上面几类，请在下面说明' },
];

interface QuestionReportDialogProps {
  questionId: string;
  questionTitle: string;
  /** drawer：贴在题目抽屉内部；page：盖住整页（模拟面试等提问环境） */
  overlay?: 'drawer' | 'page';
  onClose: () => void;
  onReported?: () => void;
}

/** 题目/答案纠错弹层。题目详情抽屉与模拟面试提问卡共用同一套表单和校验。 */
export const QuestionReportDialog: React.FC<QuestionReportDialogProps> = ({
  questionId,
  questionTitle,
  overlay = 'drawer',
  onClose,
  onReported,
}) => {
  const [reason, setReason] = useState<QuestionReportReason>('stem');
  const [detail, setDetail] = useState('');
  const [status, setStatus] = useState<'idle' | 'submitting' | 'success' | 'error'>('idle');
  const [error, setError] = useState('');
  const closeRef = useRef<HTMLButtonElement>(null);
  const onCloseRef = useRef(onClose);
  const titleId = useId();
  const detailId = useId();

  useEffect(() => {
    onCloseRef.current = onClose;
  });

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onCloseRef.current();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

  const submitReport = async () => {
    if (reason === 'other' && detail.trim().length < 5) {
      setError('选择「其他」时，请至少写 5 个字说明具体问题。');
      return;
    }
    setStatus('submitting');
    setError('');
    try {
      await reportInterviewQuestion({
        questionId,
        reason,
        detail: detail.trim(),
      });
      setStatus('success');
      onReported?.();
    } catch (err) {
      setStatus('error');
      setError(err instanceof Error ? err.message : '提交失败，请稍后再试。');
    }
  };

  return (
    <div className={`iv-report-layer ${overlay === 'page' ? 'is-page' : ''}`}>
      <button
        className="iv-report-backdrop"
        aria-label="关闭报告题目错误"
        onClick={onClose}
      />
      <section
        className="iv-report-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
      >
        <header className="iv-report-head">
          <div>
            <span className="iv-section-mark">题目纠错</span>
            <h3 id={titleId}>报告这道题的问题</h3>
            <p>
              {questionId} · {questionTitle}
            </p>
          </div>
          <button
            ref={closeRef}
            className="iv-icon-btn"
            onClick={onClose}
            aria-label="关闭"
          >
            <X size={18} />
          </button>
        </header>

        {status === 'success' ? (
          <div className="iv-report-success">
            <CheckCircle2 size={30} />
            <div>
              <h4>反馈已记录</h4>
              <p>已收到这道题的纠错，后续会按错误类型统一修题。</p>
            </div>
            <div className="iv-report-actions">
              <button
                className="iv-btn"
                onClick={() => {
                  setStatus('idle');
                  setDetail('');
                  setReason('stem');
                }}
              >
                再报一处
              </button>
              <button className="iv-btn iv-btn-primary" onClick={onClose}>
                关闭
              </button>
            </div>
          </div>
        ) : (
          <form
            className="iv-report-form"
            onSubmit={(event) => {
              event.preventDefault();
              void submitReport();
            }}
          >
            <div className="iv-report-field">
              <span className="iv-report-label">问题类型</span>
              <div className="iv-report-reasons">
                {REPORT_REASONS.map((option) => (
                  <button
                    key={option.value}
                    type="button"
                    className={`iv-report-reason ${
                      reason === option.value ? 'is-on' : ''
                    } ${option.value === 'other' ? 'is-wide' : ''}`}
                    onClick={() => setReason(option.value)}
                    aria-pressed={reason === option.value}
                  >
                    <strong>{option.label}</strong>
                    <small>{option.hint}</small>
                  </button>
                ))}
              </div>
            </div>

            <div className="iv-report-field">
              <label className="iv-report-label" htmlFor={detailId}>
                补充说明 <span>{reason === 'other' ? '必填' : '可选'}</span>
                <em>{detail.length}/1200</em>
              </label>
              <textarea
                id={detailId}
                className="iv-report-textarea"
                value={detail}
                maxLength={1200}
                onChange={(event) => setDetail(event.target.value)}
                placeholder="哪里不对？你预期的正确内容是什么？指代不清时，写一下你理解不了的是哪一句。"
              />
            </div>

            {error && (
              <div className="iv-report-error" role="alert">
                <AlertTriangle size={15} />
                {error}
              </div>
            )}

            <div className="iv-report-actions">
              <button type="button" className="iv-btn" onClick={onClose}>
                取消
              </button>
              <button
                type="submit"
                className="iv-btn iv-btn-primary"
                disabled={
                  status === 'submitting' ||
                  (reason === 'other' && detail.trim().length < 5)
                }
              >
                {status === 'submitting' ? (
                  <>
                    <Loader2 size={15} className="iv-spin" /> 提交中
                  </>
                ) : (
                  '提交反馈'
                )}
              </button>
            </div>
          </form>
        )}
      </section>
    </div>
  );
};