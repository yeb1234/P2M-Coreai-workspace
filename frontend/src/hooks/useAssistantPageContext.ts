import { useEffect, useMemo, useState } from 'react';
import { getAssistantPageContext } from '../lib/assistantPageContext';
import {
  useCalendarStore,
  useInterviewContextStore,
  useNotesStore,
  usePomodoroStore,
  useScheduleStore,
  useTimeCenterStore,
  useUIStore,
  useVideoStore,
} from '../stores';

export function useAssistantPageContext(active: boolean) {
  const activeView = useUIStore((state) => state.activeView);
  const activeNoteId = useUIStore((state) => state.activeNoteId);
  const currentVideo = useVideoStore((state) => state.currentVideo);
  const notes = useNotesStore((state) => state.notes);
  const interviewTab = useInterviewContextStore((state) => state.tab);
  const activeInterviewQuestion = useInterviewContextStore((state) => state.activeQuestion);
  const activeInterviewArticle = useInterviewContextStore((state) => state.activeArticle);
  const interviewBookLocation = useInterviewContextStore((state) => state.bookLocation);
  const interviewProjectGroups = useInterviewContextStore((state) => state.projectGroups);
  const interviewPlanDraft = useInterviewContextStore((state) => state.planDraft);
  const interviewPlanContext = useInterviewContextStore((state) => state.planContext);

  // Todo / Calendar / Pomodoro / Time Center 页面上下文订阅。
  // 这些切片引用在 store 未变更时保持稳定，变化时驱动上下文刷新。
  const scheduleItems = useScheduleStore((state) => state.items);
  const scheduleFilter = useScheduleStore((state) => state.filter);
  const scheduleOrder = useScheduleStore((state) => state.itemOrder);
  const calendarSelectedDate = useCalendarStore((state) => state.selectedDate);
  const calendarMonth = useCalendarStore((state) => state.currentMonth);
  const calendarView = useCalendarStore((state) => state.currentView);
  const calendarEvents = useCalendarStore((state) => state.events);
  const pomodoroTimer = usePomodoroStore((state) => state.timer);
  const pomodoroSessions = usePomodoroStore((state) => state.sessions);
  const timeReminders = useTimeCenterStore((state) => state.reminders);
  const timeAlarms = useTimeCenterStore((state) => state.alarms);
  const timeCountdowns = useTimeCenterStore((state) => state.countdownPresets);
  const timeClocks = useTimeCenterStore((state) => state.worldClocks);

  const [pageContext, setPageContext] = useState(() => getAssistantPageContext());

  const notesFingerprint = useMemo(() => {
    if (activeView !== 'notes') return '';
    return notes.map((note) => `${note.id}:${note.updatedAt}`).join('|');
  }, [activeView, notes]);

  useEffect(() => {
    if (!active) return;
    const id = setTimeout(() => setPageContext(getAssistantPageContext()), 0);
    return () => clearTimeout(id);
  }, [
    active,
    activeView,
    activeNoteId,
    currentVideo?.id,
    currentVideo?.summary,
    currentVideo?.transcription,
    currentVideo?.transcript_segments,
    notesFingerprint,
    interviewTab,
    activeInterviewQuestion?.id,
    activeInterviewQuestion?.title,
    activeInterviewQuestion?.answer,
    activeInterviewQuestion?.oralAnswer,
    activeInterviewQuestion?.contextNote,
    activeInterviewQuestion?.projectId,
    activeInterviewArticle?.id,
    activeInterviewArticle?.title,
    activeInterviewArticle?.body,
    interviewBookLocation?.bookId,
    interviewBookLocation?.page,
    interviewBookLocation?.title,
    interviewBookLocation?.text,
    interviewProjectGroups,
    interviewPlanDraft,
    interviewPlanContext,
    scheduleItems,
    scheduleFilter,
    scheduleOrder,
    calendarSelectedDate,
    calendarMonth,
    calendarView,
    calendarEvents,
    pomodoroTimer,
    pomodoroSessions,
    timeReminders,
    timeAlarms,
    timeCountdowns,
    timeClocks,
  ]);

  return [pageContext, setPageContext] as const;
}
