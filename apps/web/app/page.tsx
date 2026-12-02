"use client";

import { Brand } from "../components/brand";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { ReturnToQuestion } from "../components/question-review";
import { CkaNavigation, Icon } from "../components/workspace-navigation";
import { ApiError, request } from "../lib/api";
import type { Attempt, Lesson, Progress, Session, LessonCatalog, LessonSummary, ObjectiveMap, StudyPlan, StudyPlanResponse, PracticeHistory, PracticeHistoryItem } from "../lib/types";
import { SnapshotEntry } from "../components/cka-snapshot";
import { LessonLibrary, ObjectiveMapPanel, StudyPlanPanel, safeSourceUrl, calendarDate } from "../components/learning";
import { ObjectiveEvidencePanel, evidenceRoute, evidenceHash, hasObjectiveEvidence } from "../components/objective-evidence";
import { PracticeHistoryPanel, SavedResultPanel } from "../components/history";

import { LearnerDashboard, type ReturnActivity } from "../components/learner-dashboard";
import { EnrollmentNavigation, EnrollmentRecords } from "../components/certifications";
import { CertificationPanel, catalogHref, courseLocation } from "../components/certifications";
import { studyAgendaHref } from "../components/study-agenda";
import { CourseDraftContext, SwitchDialog, type SaveCourseDraft } from "../lib/course-switch";
import { CoursePanel, CourseFinalPanel } from "../components/course";
import { NotesList, NoteDetail, MatchingNote } from "../components/notes";
import { PolicyPracticePanel, readPolicyPracticeRoute } from "../components/policy-practice";
import { MockPilot } from "../components/mock-pilot";
import { PracticalHistory, PracticalPanel } from "../components/live-practical";
import { LiveLabHistory, LiveLabPanel, liveLabEntry, liveLabLessonIds, podLabEntry, podLabTitle, rolloutLabEntry, rolloutLabTitle, storageLabEntry, storageLabTitle, type LiveLabRoute } from "../components/live-lab";
import { OverlayPanel, overlayLessonId, overlayTitle, type OverlayRoute } from "../components/overlay";
import { NotePracticePanel, type NotePracticeRoute } from "../components/note-practice";
import { ExerciseEditor, CheckedManifest } from "../components/exercise";
import { CheckpointEntry, CheckpointPanel, type CheckpointRoute } from "../components/checkpoint";
import { serviceCaseId } from "../components/service-case";
import { BlockPlanner, PlannedBlockDetail, PlannedBlocks } from "../components/coach-blocks";
import { CoachPanel, CoachActivity, type CoachRequest } from "../components/coach";
import { CoachFollowups, type FollowupRoute } from "../components/coach-followups";
import type { CoachBlock, CoachDecision, CoachEvidence, CoachResponse, CoachSession } from "../lib/types";

type ExerciseRoute = { id: string; resultId: string | null; draft?: "submitted" | "connection" };
type NoteRoute = { noteId: string };
type CourseRoute = { courseFinalId: string };
type View = "cka-mock" | "live-practical" | "rollout-lab" | "pod-lab" | "storage-lab" | "live-lab" | "overlay" | "course" | "notes" | "dashboard" | "lessons" | "lesson" | "practice" | "objectives" | "plan" | "history" | "review" | "exercise" | "coach" | "coach-review" | "checkpoint" | "coach-block";
type Notice = { text: string; error: boolean } | null;

function dateLabel(value: string | null) {
  if (!value) return "Not yet completed";
  return new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" }).format(new Date(value));
}

function focusIfUnchanged(target: HTMLElement | null, origin: Element | null) {
  // Keep a control the learner has already focused on the new view reachable.
  const active = document.activeElement;
  if (active === origin || active === document.body) target?.focus({ preventScroll: true });
}

export default function Home() {
  const [session, setSession] = useState<Session | null>(null);
  const [authMode, setAuthMode] = useState<"account" | "invitation" | "recovery">("account");
  const sessionRef = useRef<Session | null>(null);
  const [loading, setLoading] = useState(true);
  const [lesson, setLesson] = useState<Lesson | null>(null);
  const [catalog, setCatalog] = useState<LessonSummary[]>([]);
  const [objectives, setObjectives] = useState<ObjectiveMap | null>(null);
  const [plan, setPlan] = useState<StudyPlan | null>(null);
  const [planConflict, setPlanConflict] = useState(false);
  const reservedPlanRequest = useRef(0);
  const [planRefreshKey, setPlanRefreshKey] = useState(0);
  const [planFocusRequest, setPlanFocusRequest] = useState<{ entryId: string; sequence: number } | null>(null);
  const planFocusSequence = useRef(0);
  const navigationFocusFrame = useRef<number | null>(null);
  const [history, setHistory] = useState<PracticeHistoryItem[]>([]);
  const [archivedAttempt, setArchivedAttempt] = useState<Attempt | null>(null);
  const archivedRef = useRef<Attempt | null>(null);
  const requestedArchive = useRef<string | null>(null);
  const selectedLesson = useRef("cka-service-selectors");
  const requestedAttempt = useRef<string | null>(null);
  const selectionEpoch = useRef(0);
  const attemptCache = useRef<Record<string, Attempt>>({});
  const [progress, setProgress] = useState<Progress | null>(null);
  const [attempt, setAttempt] = useState<Attempt | null>(null);
  const attemptRef = useRef<Attempt | null>(null);
  const [evidenceId, setEvidenceId] = useState<string | null>(null);
  const [returnObjective, setReturnObjective] = useState<string | null>(null);
  const [mapFocus, setMapFocus] = useState<string | null>(null);
  const [view, setView] = useState<View>("dashboard");
  const [liveLab, setLiveLab] = useState<LiveLabRoute | null>(null);
  const [overlay, setOverlay] = useState<OverlayRoute | null>(null);
  const [mockRoute, setMockRoute] = useState({ id: "", task: "" });
  const [courseFinalId, setCourseFinalId] = useState<string | null>(null);
  const [courseLinked, setCourseLinked] = useState(false);
  const [coach, setCoach] = useState<CoachSession | null>(null);
  const [followupRoute, setFollowupRoute] = useState<FollowupRoute | null>(null);
  const [block, setBlock] = useState<CoachBlock | null>(null);
  const [coachActivity, setCoachActivity] = useState(false);
  const [checkpointRoute, setCheckpointRoute] = useState<CheckpointRoute | null>(null);
  const [policyPracticeRoute, setPolicyPracticeRoute] = useState<ReturnType<typeof readPolicyPracticeRoute>>(null);
  const [exerciseRoute, setExerciseRoute] = useState<ExerciseRoute | null>(null);
  const [noteId, setNoteId] = useState<string | null>(null);
  const [notePractice, setNotePractice] = useState<NotePracticeRoute | null>(null);
  const [enrollmentRoute, setEnrollmentRoute] = useState<ReturnType<typeof courseLocation>>(null);
  const courseDraftSave = useRef<SaveCourseDraft | null>(null);
  const [switchTo, setSwitchTo] = useState<string | null>(null);
  const [switchSaving, setSwitchSaving] = useState(false);
  const [switchError, setSwitchError] = useState("");
  const unsavedManifest = useRef(false);
  const recordDraftChange = useCallback((unsaved: boolean) => { unsavedManifest.current = unsaved; }, []);
  const allowLeavingDraft = useCallback(() =>
    !unsavedManifest.current || window.confirm("Leave without saving your latest edits?"), []);
  const [questionIndex, setQuestionIndex] = useState(0);
  const [busy, setBusy] = useState<string | null>(null);
  const busyRef = useRef(false);
  const [notice, setNotice] = useState<Notice>(null);
  const [saveStatus, setSaveStatus] = useState("Answers save when you choose an option.");
  const [needsReconcile, setNeedsReconcile] = useState(false);
  const [optimistic, setOptimistic] = useState<{ itemId: string; optionId: string | null } | null>(null);
  const [clock, setClock] = useState(Date.now());
  const serverOffset = useRef(0);
  const expiryCheck = useRef<string | null>(null);
  const startKey = useRef<{ lessonId: string; key: string } | null>(null);
  const epoch = useRef(0);
  const mainRef = useRef<HTMLElement>(null);
  const questionHeadingRef = useRef<HTMLHeadingElement>(null);

  const [returnActivity, setReturnActivity] = useState<ReturnActivity | null>(null);

  const [selectedEnrollment, setSelectedEnrollment] = useState<string | null>(null);
  const rememberEnrollment = useCallback((id: string) => {
    const owner = sessionRef.current?.user?.id;
    if (!owner) return;
    setSelectedEnrollment(id);
    try { sessionStorage.setItem("cloudforge-sidebar-" + owner, id); }
    catch { /* Keep the selection for this visit when tab storage is unavailable. */ }
  }, []);

  const sharedHome = view === "dashboard" && !enrollmentRoute && !evidenceId && !policyPracticeRoute;
  const nativeCoursePage = !enrollmentRoute && !sharedHome;
  const signedInOwner = session?.user?.id;
  useEffect(() => {
    if (nativeCoursePage && signedInOwner && !loading) rememberEnrollment(signedInOwner);
  }, [nativeCoursePage, signedInOwner, loading, rememberEnrollment]);

  const acceptSession = useCallback((next: Session) => {
    if (sessionRef.current?.user?.id !== next.user?.id) {
      let previous: ReturnActivity | null = null;
      let selected: string | null = null;
      try {
        if (next.user) selected = sessionStorage.getItem("cloudforge-sidebar-" + next.user.id);
        const saved = next.user && JSON.parse(sessionStorage.getItem("cloudforge-return-" + next.user.id) ?? "null");
        if (saved && typeof saved.href === "string" && typeof saved.title === "string" && typeof saved.course === "string") {
          const url = new URL(saved.href, window.location.origin);
          if (url.origin === window.location.origin && url.pathname === "/" && url.hash) {
            previous = {...saved, href: url.href};
            const priorRoute = courseLocation(url.hash, url.search);
            if (!selected && priorRoute && typeof priorRoute === "object") selected = priorRoute.id;
          }
        }
      } catch { /* Navigation still works without browser storage. */ }
      setReturnActivity(previous);
      setSelectedEnrollment(selected);
    }
    sessionRef.current = next;
    setSession(next);
  }, []);

  const acceptAttempt = useCallback((next: Attempt | null) => {
    attemptRef.current = next;
    setAttempt(next);
    if (next) {
      attemptCache.current[next.lesson_id] = next;
      serverOffset.current = Date.parse(next.server_now) - Date.now();
      if (next.status === "in_progress" && Date.parse(next.deadline_at) > Date.parse(next.server_now)) expiryCheck.current = null;
      setClock(Date.now());
    }
  }, []);

  const loadLearning = useCallback(async (signal?: AbortSignal, expectedEpoch?: number) => {
    // Other workspace reads settle overdue attempts. Opening evidence only reads the projection.
    if (evidenceRoute(window.location.hash) || readPolicyPracticeRoute(window.location.hash) || courseLocation(window.location.hash, window.location.search)) return;
    const hash = window.location.hash;
    const home = !hash || hash === "#dashboard";
    const projecting = !hash.startsWith("#practice");
    const projection = projecting ? "?projected=true" : "";
    const [nextCatalog, nextProgress, nextObjectives, nextPlan, nextHistory] = await Promise.all([
      request<LessonCatalog>("/lessons" + projection, { signal }), request<Progress>("/progress" + projection, { signal }),
      request<ObjectiveMap>("/objectives" + projection, { signal }), request<StudyPlanResponse>("/study-plan", { signal }),
      request<PracticeHistory>("/practice-history" + projection, { signal }),
    ]);
    const coachMarker = !home && new URLSearchParams(window.location.search).get("coach");
    const blockMarker = !home && new URLSearchParams(window.location.search).get("block");
    const blockId = window.location.hash.startsWith("#coach-block/") ? window.location.hash.slice(13) : blockMarker;
    let savedBlock: CoachBlock | null = null;
    if (blockId) {
      try { savedBlock = await request<CoachBlock>(`/coach/blocks/${encodeURIComponent(blockId)}` + (requestedArchive.current ? "?projected=true" : ""), { signal }); }
      catch (error) { if (!(error instanceof ApiError && error.status === 404)) throw error; }
    }
    const restoreCoachPage = window.location.hash === "#coach";
    let savedCoach: CoachSession | null = null;
    if (restoreCoachPage || coachMarker) {
      const path = coachMarker ? `/coach?session_id=${encodeURIComponent(coachMarker)}` : "/coach?scope=dashboard";
      try {
        savedCoach = (await request<CoachResponse>(path + (requestedArchive.current ? "&projected=true" : ""), { signal })).session;
      } catch (error) {
        if (!(error instanceof ApiError && error.status === 404)) throw error;
      }
      if (restoreCoachPage && savedCoach?.status === "active") {
        try {
          savedCoach = (await request<CoachResponse>("/coach/session", {
            method: "POST", csrf: sessionRef.current?.csrf_token, signal,
            body: { session_id: savedCoach.id, revision: savedCoach.revision, command: "refresh" },
          })).session;
        } catch (error) {
          if (!(error instanceof ApiError && error.status === 409)) throw error;
          savedCoach = (await request<CoachResponse>(path, { signal })).session;
        }
      }
    }
    const selected = nextCatalog.lessons.find((item) => item.id === selectedLesson.current) ?? nextCatalog.lessons[0];
    if (!selected) throw new Error("No lessons are available in this installation.");
    const nextLesson = await request<Lesson>(`/lessons/${encodeURIComponent(selected.id)}`, { signal });
    let nextAttempt = nextProgress.latest_attempt?.lesson_id === selected.id ? nextProgress.latest_attempt : null;
    const plannedPractice = !!savedBlock && savedBlock.activity.action === "diagnostic"
      && savedBlock.activity.target_id === selected.id && window.location.hash.startsWith("#practice/");
    const attemptId = plannedPractice ? savedBlock?.attempt_id : requestedAttempt.current ?? selected.active_attempt_id;
    if (plannedPractice && !attemptId) nextAttempt = null;
    if (attemptId) {
      try {
        const found = await request<Attempt>(`/attempts/${encodeURIComponent(attemptId)}` + projection, { signal });
        if (found.lesson_id === selected.id) nextAttempt = found;
      } catch (error) { if (!(error instanceof ApiError && error.status === 404)) throw error; }
    }
    const resumingDiagnostic = savedCoach?.action === "diagnostic" && coachMarker === savedCoach.id
      && savedCoach.target_id === selected.id && window.location.hash.startsWith("#practice/");
    if (resumingDiagnostic && !attemptId && nextAttempt?.status !== "in_progress") nextAttempt = null;
    let restoredArchive: Attempt | null = null;
    if (requestedArchive.current) {
      try {
        const found = await request<Attempt>(`/attempts/${encodeURIComponent(requestedArchive.current)}` + projection, { signal });
        if (found.status !== "in_progress") restoredArchive = found;
      } catch (error) { if (!(error instanceof ApiError && error.status === 404)) throw error; }
    }
    if (signal?.aborted || (expectedEpoch !== undefined && expectedEpoch !== epoch.current)) return;
    setCoach(savedCoach); setBlock(savedBlock);
    setCoachActivity(!restoreCoachPage && !!savedCoach && coachMarker === savedCoach.id);
    selectedLesson.current = selected.id;
    setLesson(nextLesson); setCatalog(nextCatalog.lessons); setProgress(nextProgress);
    setObjectives(nextObjectives); setPlan(nextPlan.plan); setPlanConflict(false); setHistory(nextHistory.attempts);
    archivedRef.current = restoredArchive; setArchivedAttempt(restoredArchive);
    acceptAttempt(nextAttempt);
    if (nextAttempt?.status === "in_progress") {
      const unanswered = nextAttempt.questions.findIndex((question) => question.selected_option_id === null);
      setQuestionIndex(unanswered < 0 ? 0 : unanswered);
    }
  }, [acceptAttempt]);

  const bootstrap = useCallback(async (signal?: AbortSignal) => {
    const currentEpoch = ++epoch.current;
    setLoading(true);
    setNotice(null);
    try {
      const next = await request<Session>("/auth/session", { signal });
      if (signal?.aborted || currentEpoch !== epoch.current) return;
      acceptSession(next);
      if (next.user) await loadLearning(signal, currentEpoch);
      else { setLesson(null); setProgress(null); setCatalog([]); setObjectives(null); setPlan(null); setHistory([]); setArchivedAttempt(null); archivedRef.current = null; acceptAttempt(null); }
    } catch (error) {
      if (signal?.aborted || currentEpoch !== epoch.current) return;
      setNotice({ text: error instanceof Error ? error.message : "Unable to open the learning workspace.", error: true });
    } finally {
      if (!signal?.aborted && currentEpoch === epoch.current) setLoading(false);
    }
  }, [acceptSession, acceptAttempt, loadLearning]);

  useEffect(() => {
    let controller = new AbortController();
    function restoreLocation() {
      const [hash, lessonId, attemptId, followupResult, handoff, focusPod] = window.location.hash.slice(1).split("/");
      setEnrollmentRoute(courseLocation(window.location.hash, window.location.search));
      const evidence = evidenceRoute(window.location.hash);
      setEvidenceId(evidence);
      setPolicyPracticeRoute(readPolicyPracticeRoute(window.location.hash));
      setMapFocus(hash === "objectives" && !evidence && hasObjectiveEvidence(lessonId) ? lessonId : null);
      const sourceObjective = new URLSearchParams(window.location.search).get("fromObjective");
      setReturnObjective(hasObjectiveEvidence(sourceObjective) ? sourceObjective : null);
      if (!hash || hash === "dashboard") setView("dashboard");
      requestedAttempt.current = null;
      requestedArchive.current = null;
      setCourseLinked(new URLSearchParams(window.location.search).get("course") === "cka");
      if (hash === "live-lab" || hash === "storage-lab" || hash === "rollout-lab" || hash === "pod-lab" || hash === "live-practical") {
        try {
          setLiveLab(lessonId ? { labId: decodeURIComponent(lessonId), eventId: attemptId ? decodeURIComponent(attemptId) : null,
            practicalPage: hash === "live-practical" && attemptId && (followupResult === "coach" || followupResult === "storage-practice" || followupResult === "service-practice") ? followupResult : undefined } : null);
          setView(hash);
        } catch { setView("course"); }
      }
      if (hash === "cka-mock") {
        setMockRoute({ id: lessonId || "", task: attemptId || "" });
        setView("cka-mock");
      }
      if (hash === "overlay") {
        try {
          if (!lessonId) throw new Error("Missing overlay exercise");
          setOverlay({ overlayId: decodeURIComponent(lessonId), resultId: attemptId ? decodeURIComponent(attemptId) : null });
          setView("overlay");
        } catch { setView("objectives"); }
      }
      if (hash === "course") {
        try { setCourseFinalId(lessonId === "final" && attemptId ? decodeURIComponent(attemptId) : null); }
        catch { setCourseFinalId(null); }
        setView("course");
      }
      if (["lesson", "practice", "lessons", "objectives", "plan", "history", "coach", "coach-block"].includes(hash)) setView(hash as View);
      if ((hash === "lesson" || hash === "practice") && lessonId) {
        try { selectedLesson.current = decodeURIComponent(lessonId); } catch { /* Keep the legacy default for an invalid URL. */ }
      }
      if (hash === "note-practice") {
        try {
          if (!lessonId) throw new Error("Missing practice");
          const resultId = attemptId === "result" && followupResult ? decodeURIComponent(followupResult) : null;
          setNotePractice({ notePracticeId: decodeURIComponent(lessonId), resultId,
            destination: resultId && handoff === "repair" ? { repair: true }
              : resultId && handoff === "pod" && focusPod ? { podId: decodeURIComponent(focusPod) } : undefined });
        } catch { setNotePractice(null); }
        setNoteId(null);
        setView("notes");
      }
      if (hash === "notes") {
        setNotePractice(null);
        try { setNoteId(lessonId ? decodeURIComponent(lessonId) : null); }
        catch { setNoteId(null); }
        setView("notes");
      }
      if (hash === "checkpoint") {
        try {
          if (!lessonId) throw new Error("Missing checkpoint");
          setCheckpointRoute({ runId: decodeURIComponent(lessonId),
            resultId: attemptId === "result" && followupResult ? decodeURIComponent(followupResult) : null });
          setView("checkpoint");
        } catch { setView("dashboard"); }
      }
      if (hash === "coach-review" && lessonId) {
        try {
          const id = decodeURIComponent(lessonId);
          if (attemptId === "result" && followupResult) setFollowupRoute({ id, screen: "result", resultId: decodeURIComponent(followupResult) });
          else setFollowupRoute({ id, screen: attemptId === "exercise" ? "exercise" : "detail" });
          setView("coach-review");
        } catch { setView("plan"); }
      }
      if (hash === "exercise" && lessonId) {
        try {
          setExerciseRoute({ id: decodeURIComponent(lessonId), resultId: attemptId ? decodeURIComponent(attemptId) : null, draft: attemptId && followupResult === "draft" ? "submitted" :
              attemptId && followupResult === "connection-draft" && lessonId === "cka-network-policy-ingress" ? "connection" : undefined });
          setView("exercise");
        } catch { setView("objectives"); }
      }
      if (hash === "practice" && attemptId) {
        try { requestedAttempt.current = decodeURIComponent(attemptId); } catch { /* Ignore an invalid URL component. */ }
      }
      if (hash === "history" && lessonId) {
        try { requestedArchive.current = decodeURIComponent(lessonId); setView("review"); } catch { /* Invalid archived IDs show the history list. */ }
      }
      if (hash === "history" && attemptId) {
        try { selectedLesson.current = decodeURIComponent(attemptId); } catch { /* Keep the prior default lesson. */ }
      }
      void bootstrap(controller.signal);
    }
    function syncNativeFragment(event: PopStateEvent) {
      // A native fragment entry has no router state. Register its URL with Next
      // before a pending router commit can restore the previous fragment.
      if (event.state === null) window.history.replaceState(null, "", window.location.href);
    }
    function followBookmark(event: HashChangeEvent) {
      const { hash } = window.location;
      if (event.newURL !== window.location.href) return;
      const route = hash.slice(1).split("/")[0];
      // In-page anchors such as the skip link keep the current workspace.
      if (!["certifications", "enrollments", "study-agenda", "", "dashboard", "course", "lessons", "lesson", "practice", "history", "objectives", "plan", "coach", "exercise", "coach-review", "checkpoint", "coach-block", "notes", "note-practice", "overlay", "live-lab", "storage-lab", "rollout-lab", "pod-lab", "live-practical", "cka-mock"].includes(route)) return;
      if (unsavedManifest.current && (courseLocation(hash, window.location.search) || courseLocation(new URL(event.oldURL).hash, new URL(event.oldURL).search))) {
        window.history.replaceState(null, "", event.oldURL);
        setSwitchError("");
        setSwitchTo(event.newURL);
        return;
      }
      if (!allowLeavingDraft()) {
        window.history.replaceState(null, "", event.oldURL);
        return;
      }
      if (route === "dashboard" || route === "certifications") {
        const previous = new URL(event.oldURL);
        const oldCourse = courseLocation(previous.hash, previous.search);
        const title = mainRef.current?.querySelector("h1")?.textContent;
        // Keep the exact page the learner left, including CKA lab and coach context.
        if (title && previous.hash && previous.hash !== "#dashboard" && previous.hash !== catalogHref) {
          const course = oldCourse && typeof oldCourse === "object"
            ? document.querySelector(".course-nav-name")?.textContent : "Certified Kubernetes Administrator";
          if (course && sessionRef.current?.user) {
            const activity = { href: previous.pathname + previous.search + previous.hash, title, course };
            setReturnActivity(activity);
            try { sessionStorage.setItem("cloudforge-return-" + sessionRef.current.user.id, JSON.stringify(activity)); }
            catch { /* Keep the in-memory return link when tab storage is unavailable. */ }
          }
        }
        window.history.replaceState(null, "", window.location.pathname + hash);
        setReturnObjective(null);
      }
      controller.abort();
      controller = new AbortController();
      selectionEpoch.current += 1;
      // The new route owns focus, even if the previous view still has a frame pending.
      if (navigationFocusFrame.current !== null) window.cancelAnimationFrame(navigationFocusFrame.current);
      navigationFocusFrame.current = null;
      restoreLocation();
    }
    restoreLocation();
    window.addEventListener("popstate", syncNativeFragment);
    window.addEventListener("hashchange", followBookmark);
    return () => {
      window.removeEventListener("popstate", syncNativeFragment);
      window.removeEventListener("hashchange", followBookmark);
      controller.abort();
    };
  }, [bootstrap, allowLeavingDraft]);

  useEffect(() => {
    const timer = window.setInterval(() => setClock(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const recoverSession = useCallback(async (error: unknown) => {
    if (error instanceof ApiError && error.status === 401 && sessionRef.current?.user) {
      epoch.current += 1; selectionEpoch.current += 1;
      setLesson(null); setProgress(null); setCatalog([]); setObjectives(null); setPlan(null); setHistory([]); setArchivedAttempt(null); archivedRef.current = null; requestedArchive.current = null; attemptCache.current = {}; acceptAttempt(null);
      try { acceptSession(await request<Session>("/auth/session")); }
      catch { acceptSession({ user: null, csrf_token: "", setup_required: false }); }
      setNotice({ text: "Your session ended. Sign in to return to your saved work.", error: true });
      return true;
    }
    return false;
  }, [acceptAttempt, acceptSession]);

  async function refreshProgress() {
    const currentEpoch = epoch.current;
    const [nextProgress, nextCatalog, nextObjectives, nextPlan, nextHistory] = await Promise.all([
      request<Progress>("/progress"), request<LessonCatalog>("/lessons"),
      request<ObjectiveMap>("/objectives"), request<StudyPlanResponse>("/study-plan"), request<PracticeHistory>("/practice-history"),
    ]);
    if (currentEpoch !== epoch.current) return;
    setProgress(nextProgress); setCatalog(nextCatalog.lessons); setObjectives(nextObjectives); setPlan(nextPlan.plan); setHistory(nextHistory.attempts);
  }

  async function openLesson(lessonId: string, practice = false, fromCoach = false, fromBlock: CoachBlock | null = null) {
    if (busyRef.current) return;
    busyRef.current = true; setBusy("lesson"); setNotice(null);
    const ticket = ++selectionEpoch.current;
    try {
      const inCourse = (view === "course" || courseLinked) && !fromCoach && !fromBlock;
      if (!fromCoach && !fromBlock) await request("/course/resume", { method: "PUT", csrf: sessionRef.current?.csrf_token,
        body: { kind: practice ? "practice" : "lesson", lesson_id: lessonId } });
      const nextLesson = await request<Lesson>(`/lessons/${encodeURIComponent(lessonId)}`);
      const summary = catalog.find((item) => item.id === lessonId);
      let nextAttempt: Attempt | null = attemptCache.current[lessonId] ?? (progress?.latest_attempt?.lesson_id === lessonId ? progress.latest_attempt : null);
      const plannedPractice = fromBlock && practice;
      const attemptId = plannedPractice ? fromBlock.attempt_id : summary?.active_attempt_id ?? nextAttempt?.id;
      if (plannedPractice && !attemptId) nextAttempt = null;
      if (attemptId) nextAttempt = await request<Attempt>(`/attempts/${encodeURIComponent(attemptId)}`);
      if (ticket !== selectionEpoch.current) return;
      if (fromCoach && practice && nextAttempt?.status !== "in_progress") nextAttempt = null;
      selectedLesson.current = lessonId; requestedAttempt.current = null;
      setLesson(nextLesson); acceptAttempt(nextAttempt?.lesson_id === lessonId ? nextAttempt : null);
      const unanswered = (inCourse || fromCoach || plannedPractice) && practice && nextAttempt?.status === "in_progress"
        ? nextAttempt.questions.findIndex((question) => question.selected_option_id === null) : 0;
      setQuestionIndex(Math.max(0, unanswered)); setOptimistic(null); setNeedsReconcile(false);
      setSaveStatus("Showing the latest saved answers.");
      navigate(practice ? "practice" : "lesson", undefined, undefined, fromCoach ? coach : null, fromBlock);
    } catch (error) {
      if (ticket === selectionEpoch.current && !await recoverSession(error)) setNotice({ text: error instanceof Error ? error.message : "This lesson could not be opened. Please try again.", error: true });
    } finally { busyRef.current = false; setBusy(null); }
  }

  async function refreshHistory() {
    if (busyRef.current) return;
    busyRef.current = true; setBusy("history"); setNotice(null);
    try { setHistory((await request<PracticeHistory>("/practice-history")).attempts); }
    catch (error) {
      if (!await recoverSession(error)) setNotice({ text: error instanceof Error ? error.message : "Practice history could not be refreshed.", error: true });
    } finally { busyRef.current = false; setBusy(null); }
  }

  async function openArchived(attemptId: string, fromCoach: CoachSession | null = null, fromBlock: CoachBlock | null = null) {
    if (busyRef.current) return;
    busyRef.current = true; setBusy("history"); setNotice(null);
    const ticket = ++selectionEpoch.current;
    try {
      const saved = await request<Attempt>(`/attempts/${encodeURIComponent(attemptId)}?projected=true`);
      if (ticket !== selectionEpoch.current) return;
      if (saved.status === "in_progress") throw new Error("This practice is still in progress. Resume it from Practice before opening its saved result.");
      // Archived results never replace the selected lesson, active attempt, timer, or attempt cache.
      archivedRef.current = saved; setArchivedAttempt(saved); requestedArchive.current = null;
      navigate("review", undefined, undefined, fromCoach, fromBlock);
    } catch (error) {
      if (ticket === selectionEpoch.current && !await recoverSession(error)) setNotice({ text: error instanceof Error ? error.message : "This saved result could not be opened.", error: true });
    } finally { busyRef.current = false; setBusy(null); }
  }

  async function scheduleReview(attemptId: string, date: string, revision: number) {
    if (busyRef.current || planConflict) return;
    busyRef.current = true; setBusy("review"); setNotice(null);
    try {
      const next = await request<StudyPlanResponse>("/study-plan/reviews", { method: "POST", csrf: sessionRef.current?.csrf_token, body: { attempt_id: attemptId, scheduled_date: date, revision } });
      setPlan(next.plan); setPlanConflict(false);
      setNotice({ text: "Follow-up review scheduled. Your existing study dates and choices have been kept.", error: false });
    } catch (error) {
      if (!await recoverSession(error)) {
        if (error instanceof ApiError && error.code === "plan_required") { setPlan(null); setPlanConflict(false); }
        else if (!(error instanceof ApiError && [404, 422].includes(error.status))) setPlanConflict(true);
        setNotice({ text: error instanceof Error ? error.message : "The review could not be saved. Refresh the plan before trying again.", error: true });
      }
    } finally { busyRef.current = false; setBusy(null); }
  }

  async function refreshReservedMinutes() {
    const currentEpoch = epoch.current;
    const sequence = ++reservedPlanRequest.current;
    try {
      const { plan: updated } = await request<StudyPlanResponse>("/study-plan");
      if (currentEpoch !== epoch.current || sequence !== reservedPlanRequest.current || !updated) return;
      // Preserve edits in the plan form while updating the totals for separate reservations.
      setPlan(current => current?.revision === updated.revision
        ? { ...current, remaining_minutes: updated.remaining_minutes, warnings: updated.warnings } : current);
    } catch (error) {
      if (currentEpoch === epoch.current && !await recoverSession(error))
        setNotice({ text: "Refresh the study plan to see its updated minutes.", error: true });
    }
  }

  async function refreshPlan() {
    if (busyRef.current) return;
    busyRef.current = true; setBusy("plan"); setNotice(null);
    try {
      setPlan((await request<StudyPlanResponse>("/study-plan")).plan); setPlanConflict(false); setPlanRefreshKey((key) => key + 1);
      setNotice({ text: "Showing your saved study plan.", error: false });
    } catch (error) {
      if (!await recoverSession(error)) setNotice({ text: error instanceof Error ? error.message : "The study plan could not be refreshed.", error: true });
    } finally { busyRef.current = false; setBusy(null); }
  }

  async function savePlan(weeklyMinutes: number, startDate: string, revision: number | null) {
    if (busyRef.current || planConflict) return;
    busyRef.current = true; setBusy("plan"); setNotice(null);
    try {
      const next = await request<StudyPlanResponse>("/study-plan", { method: "PUT", csrf: sessionRef.current?.csrf_token, body: { weekly_minutes: weeklyMinutes, start_date: startDate, revision } });
      setPlan(next.plan); setPlanConflict(false);
      setNotice({ text: revision === null ? "Study plan created and saved." : "Study plan regenerated and saved.", error: false });
    } catch (error) {
      if (!await recoverSession(error)) {
        if (!(error instanceof ApiError && error.status === 422)) setPlanConflict(true);
        setNotice({ text: error instanceof ApiError && error.status === 409 ? "This plan changed elsewhere. Refresh it before making another change." : error instanceof Error ? error.message : "The plan save could not be confirmed.", error: true });
      }
    } finally { busyRef.current = false; setBusy(null); }
  }

  async function editPlanEntry(id: string, changes: { scheduled_date?: string; skipped?: boolean; completed?: boolean }, revision: number) {
    if (busyRef.current || planConflict) return;
    busyRef.current = true; setBusy("plan"); setNotice(null);
    try {
      const next = await request<StudyPlanResponse>(`/study-plan/entries/${encodeURIComponent(id)}`, { method: "PATCH", csrf: sessionRef.current?.csrf_token, body: { revision, ...changes } });
      setPlan(next.plan); setPlanConflict(false); setNotice({ text: "Study plan change saved.", error: false });
    } catch (error) {
      if (!await recoverSession(error)) {
        if (!(error instanceof ApiError && error.status === 422)) setPlanConflict(true);
        setNotice({ text: error instanceof ApiError && error.status === 409 ? "This plan changed elsewhere. Your edit was not applied; refresh the saved plan before trying again." : error instanceof Error ? error.message : "The plan edit could not be confirmed.", error: true });
      }
    } finally { busyRef.current = false; setBusy(null); }
  }

  async function refreshAttempt() {
    const current = attemptRef.current;
    if (!current || busyRef.current) return;
    busyRef.current = true; setBusy("refresh"); setNotice(null);
    try {
      const next = await request<Attempt>(`/attempts/${encodeURIComponent(current.id)}`);
      acceptAttempt(next);
      setNeedsReconcile(false);
      setSaveStatus("Showing the latest answers saved by the server.");
      if (next.status !== "in_progress") await refreshProgress();
    } catch (error) {
      if (!await recoverSession(error)) setNotice({ text: error instanceof Error ? error.message : "Could not refresh this practice.", error: true });
    } finally { busyRef.current = false; setBusy(null); }
  }

  const remainingSeconds = attempt?.status === "in_progress"
    ? Math.max(0, Math.ceil((Date.parse(attempt.deadline_at) - (clock + serverOffset.current)) / 1000)) : 0;

  useEffect(() => {
    if (view !== "practice" || courseLocation(window.location.hash, window.location.search) || !attempt || attempt.status !== "in_progress" || remainingSeconds > 0 || busy) return;
    if (expiryCheck.current === attempt.id) return;
    expiryCheck.current = attempt.id;
    void refreshAttempt();
    // The deadline comes from the server. A failed expiry check remains recoverable via Refresh saved answers.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attempt, remainingSeconds, busy, view]);

  function openExercise(id: string, resultId: string | null = null) {
    navigate("exercise", undefined, { id, resultId });
  }

  async function openOverlay() {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy("overlay");
    setNotice(null);
    const ticket = ++selectionEpoch.current;
    try {
      const run = await request<{ id: string }>("/overlay/runs", {
        method: "POST", csrf: sessionRef.current?.csrf_token, body: { variant: "summary" },
      });
      if (ticket === selectionEpoch.current) navigate({ overlayId: run.id, resultId: null });
    } catch (reason) {
      if (ticket === selectionEpoch.current && !await recoverSession(reason)) {
        setNotice({ text: reason instanceof Error ? reason.message : "Unable to open the overlay exercise.", error: true });
      }
    } finally {
      busyRef.current = false;
      setBusy(null);
    }
  }

  function navigate(target: View | LiveLabRoute | OverlayRoute | CourseRoute | FollowupRoute | CheckpointRoute | NoteRoute | NotePracticeRoute, planEntryId?: string, nextExercise?: ExerciseRoute, fromCoach: CoachSession | null = null, fromBlock: CoachBlock | null = null) {
    if (!allowLeavingDraft()) return false;
    if ((evidenceId || policyPracticeRoute) && typeof target === "string") {
      window.location.assign(window.location.pathname + "#" + target);
      return true;
    }
    const labTarget = typeof target !== "string" && "labId" in target ? target : null;
    const overlayTarget = typeof target !== "string" && "overlayId" in target ? target : null;
    const courseTarget = typeof target !== "string" && "courseFinalId" in target ? target : null;
    const checkpoint = typeof target !== "string" && "runId" in target ? target : null;
    const followup = typeof target !== "string" && "screen" in target ? target : null;
    const note = typeof target !== "string" && "noteId" in target ? target : null;
    const practiceNote = typeof target !== "string" && "notePracticeId" in target ? target : null;
    const next = typeof target === "string" ? target : labTarget ? (labTarget.lab ?? "live-lab") : overlayTarget ? "overlay" : courseTarget ? "course" : note || practiceNote ? "notes" : checkpoint ? "checkpoint" : "coach-review";
    if (next === "live-lab" || next === "storage-lab" || next === "rollout-lab" || next === "pod-lab" || next === "live-practical") setLiveLab(labTarget);
    if (overlayTarget) setOverlay(overlayTarget);
    if (next === "course") setCourseFinalId(courseTarget?.courseFinalId ?? null);
    if (next === "notes") {
      setNoteId(note?.noteId ?? null);
      setNotePractice(practiceNote);
    }
    if (checkpoint) setCheckpointRoute(checkpoint);
    if (followup) setFollowupRoute(followup);
    if (nextExercise) setExerciseRoute(nextExercise);
    selectionEpoch.current += 1;
    if (navigationFocusFrame.current !== null) window.cancelAnimationFrame(navigationFocusFrame.current);
    navigationFocusFrame.current = null;
    const targetPlanEntry = next === "plan" && planEntryId;
    setPlanFocusRequest(targetPlanEntry ? { entryId: targetPlanEntry, sequence: ++planFocusSequence.current } : null);
    setView(next);
    const lessonPart = next === "lesson" || next === "practice" ? `/${encodeURIComponent(selectedLesson.current)}` : "";
    const active = attemptRef.current;
    const attemptPart = next === "practice" && active?.lesson_id === selectedLesson.current ? `/${encodeURIComponent(active.id)}` : "";
    const archive = archivedRef.current;
    const route = next === "review" && archive
      ? `#history/${encodeURIComponent(archive.id)}/${encodeURIComponent(selectedLesson.current)}`
      : next === "history" ? `#history//${encodeURIComponent(selectedLesson.current)}` : `#${next}${lessonPart}${attemptPart}`;
    let destination = nextExercise
      ? `#exercise/${encodeURIComponent(nextExercise.id)}${nextExercise.resultId ? "/" + encodeURIComponent(nextExercise.resultId) : ""}${nextExercise.draft === "submitted" ? "/draft" : nextExercise.draft === "connection" ? "/connection-draft" : ""}`
      : route;
    if (labTarget) destination = `#${next}/${encodeURIComponent(labTarget.labId)}`
      + (labTarget.eventId ? `/${encodeURIComponent(labTarget.eventId)}` : "")
      + (next === "live-practical" && labTarget.eventId && labTarget.practicalPage ? "/" + labTarget.practicalPage : "");
    if (overlayTarget) destination = `#overlay/${encodeURIComponent(overlayTarget.overlayId)}`
      + (overlayTarget.resultId ? `/${encodeURIComponent(overlayTarget.resultId)}` : "");
    if (courseTarget) destination = `#course/final/${encodeURIComponent(courseTarget.courseFinalId)}`;
    if (note) destination = `#notes/${encodeURIComponent(note.noteId)}`;
    if (practiceNote) {
      destination = `#note-practice/${encodeURIComponent(practiceNote.notePracticeId)}`
        + (practiceNote.resultId ? `/result/${encodeURIComponent(practiceNote.resultId)}` : "");
      if (practiceNote.destination) {
        destination += "podId" in practiceNote.destination ? `/pod/${encodeURIComponent(practiceNote.destination.podId)}` : "/repair";
      }
    }
    if (followup) {
      const suffix = followup.screen === "result" && followup.resultId ? `/result/${encodeURIComponent(followup.resultId)}`
        : followup.screen === "exercise" ? "/exercise" : "";
      destination = `#coach-review/${encodeURIComponent(followup.id)}${suffix}`;
    }
    if (checkpoint) {
      const suffix = checkpoint.resultId ? `/result/${encodeURIComponent(checkpoint.resultId)}` : "";
      destination = `#checkpoint/${encodeURIComponent(checkpoint.runId)}${suffix}`;
    }
    const continuingRoute = (
      (next === "exercise" && view === "exercise" && nextExercise?.id === exerciseRoute?.id)
      || (followup && view === "coach-review" && followup.id === followupRoute?.id)
      || (checkpoint && view === "checkpoint" && checkpoint.runId === checkpointRoute?.runId)
      || (next === "practice" && view === "practice" && selectedLesson.current === (block?.activity.target_id ?? coach?.target_id))
    );
    const planned = fromBlock ?? (continuingRoute && !fromCoach ? block : null);
    const linked = planned ? null : fromCoach ?? ((coachActivity && continuingRoute) || next === "coach" ? coach : null);
    setBlock(planned);
    setCoachActivity(!!linked && next !== "coach");
    const url = new URL(window.location.href);
    const continuingCourse = !linked && !planned && (view === "course" || courseLinked)
      && ["lesson", "practice", "exercise", "review", "overlay"].includes(next);
    setCourseLinked(continuingCourse);
    if (continuingCourse) url.searchParams.set("course", "cka");
    else url.searchParams.delete("course");
    if (linked) url.searchParams.set("coach", linked.id);
    else url.searchParams.delete("coach");
    if (planned && next !== "coach-block") url.searchParams.set("block", planned.id);
    else url.searchParams.delete("block");
    url.hash = next === "coach-block" && planned ? `#coach-block/${encodeURIComponent(planned.id)}` : destination;
    window.history.replaceState(null, "", url);
    setNotice(null);
    if (!targetPlanEntry && !(practiceNote?.destination && "podId" in practiceNote.destination)) {
      const origin = document.activeElement;
      navigationFocusFrame.current = window.requestAnimationFrame(() => {
        navigationFocusFrame.current = null;
        focusIfUnchanged(mainRef.current, origin);
      });
      window.scrollTo({ top: 0 });
    }
    return true;
  }

  async function coachCommand(input: CoachRequest) {
    const { command } = input;
    if (busyRef.current || (command !== "start" && !coach)) return;
    busyRef.current = true; setBusy("coach"); setNotice(null);
    try {
      const starting = command === "start";
      const next = await request<CoachResponse>(starting ? "/coach/start" : "/coach/session", {
        method: "POST", csrf: sessionRef.current?.csrf_token,
        body: input.command === "start" ? { scope: input.scope } : { session_id: coach!.id, revision: coach!.revision, ...input },
      });
      setCoach(next.session);
      if (starting) navigate("coach", undefined, undefined, next.session);
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        try {
          const path = input.command === "start" ? `/coach?scope=${input.scope}` : `/coach?session_id=${encodeURIComponent(coach!.id)}`;
          const current = await request<CoachResponse>(path);
          setCoach(current.session);
          if (command !== "refresh") setNotice({ text: "Your coaching session changed. Review the latest step before trying again.", error: true });
        } catch (reloadError) {
          if (!await recoverSession(reloadError)) setNotice({ text: "Refresh the page to load your saved coaching session.", error: true });
        }
      } else if (!await recoverSession(error)) {
        setNotice({ text: error instanceof Error ? error.message : "The coaching session could not be loaded.", error: true });
      }
    } finally { busyRef.current = false; setBusy(null); }
  }

  function openCoachedReview(route: FollowupRoute) {
    navigate(route, undefined, undefined, coach);
  }

  function openCoachEvidence(item: CoachEvidence, planned: CoachBlock | null = null) {
    const linked = planned ? null : coach;
    if (item.kind === "quiz") {
      void openArchived(item.result_id, linked, planned);
    } else if (item.kind === "delayed_review" && item.review_id) {
      navigate({ id: item.review_id, screen: "result", resultId: item.result_id }, undefined, undefined, linked, planned);
    } else if (item.kind === "manifest" && item.exercise_id) {
      navigate("exercise", undefined, { id: item.exercise_id, resultId: item.result_id }, linked, planned);
    } else if (item.kind === "checkpoint" && item.run_id) {
      navigate({ runId: item.run_id, resultId: item.result_id }, undefined, undefined, linked, planned);
    } else {
      setNotice({ text: "This recommendation is missing its saved result location.", error: true });
    }
  }

  function returnToCoach() {
    if (navigate("coach") && coach?.status === "active") void coachCommand({ command: "refresh" });
  }

  function openActivity(activity: CoachDecision, planned: CoachBlock | null = null) {
    if (!activity.target_id) return;
    const linked = planned ? null : coach;
    if (activity.action === "followup") {
      navigate({ id: activity.target_id, screen: "exercise" }, undefined, undefined, linked, planned);
    } else if (activity.action === "checkpoint") {
      navigate({ runId: activity.target_id, resultId: null }, undefined, undefined, linked, planned);
    } else if (activity.action === "diagnostic" || activity.action === "lesson") {
      void openLesson(activity.target_id, activity.action === "diagnostic", !planned, planned);
    } else {
      navigate("exercise", undefined, { id: activity.target_id, resultId: null }, linked, planned);
    }
  }

  async function loadBlock(id: string, command?: "switch" | "finish") {
    if (busyRef.current) return;
    busyRef.current = true; setBusy("block");
    const path = `/coach/blocks/${encodeURIComponent(id)}`;
    try {
      const saved = command && block ? await request<CoachBlock>(`${path}/${command}`, {
        method: "POST", csrf: sessionRef.current?.csrf_token,
        body: command === "switch" ? { revision: block.revision, decision_key: block.candidate_key } : { revision: block.revision },
      }) : await request<CoachBlock>(path);
      navigate("coach-block", undefined, undefined, null, saved);
      if (command === "finish") void refreshReservedMinutes();
    } catch (error) {
      if (!await recoverSession(error)) {
        if (error instanceof ApiError && error.status === 409) {
          try { setBlock(await request<CoachBlock>(path)); } catch { /* Keep the confirmed block visible. */ }
        }
        setNotice({ text: error instanceof Error ? error.message : "Could not open this study block.", error: true });
      }
    } finally { busyRef.current = false; setBusy(null); }
  }

  async function authenticate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busyRef.current || !sessionRef.current?.csrf_token) return;
    const fields = new FormData(event.currentTarget);
    const setup = sessionRef.current.setup_required;
    const betaAction = sessionRef.current.beta_invites_enabled ? authMode : "account";
    busyRef.current = true; setBusy("auth"); setNotice(null);
    try {
      if (betaAction !== "account") {
        const invitation = betaAction === "invitation";
        await request<void>(invitation ? "/auth/beta-invitations/redeem" : "/auth/beta-recovery/redeem", {
          method: "POST", csrf: sessionRef.current.csrf_token,
          body: { email: fields.get("email"), password: fields.get("password"), code: fields.get("code"),
            ...(invitation ? { display_name: fields.get("display_name") } : {}) },
        });
        setAuthMode("account");
        setNotice({ text: invitation ? "Your learner account is ready. Sign in with the password you just chose."
          : "Your password was reset. Sign in with your new password.", error: false });
        return;
      }
      const body = { email: fields.get("email"), password: fields.get("password"), ...(setup ? { display_name: fields.get("display_name") } : {}) };
      const submit = (csrf: string) => request<Session>(setup ? "/auth/setup" : "/auth/login", { method: "POST", csrf, body });
      let next: Session;
      try {
        next = await submit(sessionRef.current.csrf_token);
      } catch (error) {
        if (setup || !(error instanceof ApiError) || error.code !== "csrf_rejected") throw error;
        // A late session response can replace the anonymous cookie after sign-out.
        const refreshed = await request<Session>("/auth/session");
        if (refreshed.user || refreshed.setup_required || !refreshed.csrf_token) throw error;
        acceptSession(refreshed);
        next = await submit(refreshed.csrf_token);
      }
      acceptSession(next);
      const currentEpoch = ++epoch.current;
      await loadLearning(undefined, currentEpoch);
      if (courseLocation(window.location.hash, window.location.search) || /^#(?:lesson|practice|history)\//.test(window.location.hash)) return;
      const returningToLab = view === "cka-mock" || view === "live-practical" || view === "storage-lab" || view === "rollout-lab" || view === "pod-lab" || view === "live-lab";
      if (!evidenceRoute(window.location.hash) && !returnObjective && !returningToLab && view !== "course" && !courseLinked && view !== "notes" && view !== "coach-block" && !new URLSearchParams(window.location.search).has("block") && view !== "coach-review" && view !== "coach" && view !== "checkpoint" && !(view === "exercise" && exerciseRoute) && !new URLSearchParams(window.location.search).has("coach")) navigate("dashboard");
    } catch (error) {
      setNotice({ text: error instanceof Error ? error.message : "Sign-in failed. Please try again.", error: true });
    } finally { busyRef.current = false; setBusy(null); }
  }

  async function logout() {
    if (busyRef.current || !allowLeavingDraft()) return;
    busyRef.current = true; setBusy("logout"); setNotice(null);
    try {
      const next = await request<Session>("/auth/logout", { method: "POST", body: {}, csrf: sessionRef.current?.csrf_token });
      epoch.current += 1; selectionEpoch.current += 1;
      setLoading(false);
      acceptSession(next); setLesson(null); setProgress(null); setCatalog([]); setObjectives(null); setPlan(null); setPlanConflict(false); setHistory([]); setArchivedAttempt(null); archivedRef.current = null; requestedArchive.current = null; attemptCache.current = {}; acceptAttempt(null);
      setQuestionIndex(0); setOptimistic(null); setNeedsReconcile(false); setCoach(null); setBlock(null); setCoachActivity(false); setCourseLinked(false); setCourseFinalId(null); setView("dashboard");
      setEvidenceId(null); setReturnObjective(null); setMapFocus(null); setEnrollmentRoute(null); setSwitchTo(null);
      window.history.replaceState(null, "", window.location.pathname);
    } catch (error) {
      if (!await recoverSession(error)) setNotice({ text: error instanceof Error ? error.message : "Could not sign out. Please try again.", error: true });
    } finally { busyRef.current = false; setBusy(null); }
  }

  async function toggleCompletion() {
    if (!lesson || busyRef.current) return;
    busyRef.current = true; setBusy("completion"); setNotice(null);
    try {
      const result = await request<{ completed: boolean; completed_at: string | null }>(`/lessons/${encodeURIComponent(lesson.id)}/completion`, {
        method: "PUT", csrf: sessionRef.current?.csrf_token, body: { completed: !lesson.completed },
      });
      setLesson({ ...lesson, ...result });
      await refreshProgress();
      setNotice({ text: result.completed ? "Lesson completion saved to your account." : "Lesson marked incomplete in your account.", error: false });
    } catch (error) {
      if (!await recoverSession(error)) setNotice({ text: error instanceof Error ? error.message : "Completion could not be saved. Please try again.", error: true });
    } finally { busyRef.current = false; setBusy(null); }
  }

  async function startPractice() {
    if (busyRef.current) return;
    busyRef.current = true; setBusy("start"); setNotice(null);
    if (startKey.current?.lessonId !== selectedLesson.current) startKey.current = { lessonId: selectedLesson.current, key: crypto.randomUUID() };
    try {
      const planned = block?.activity.action === "diagnostic" && block.activity.target_id === selectedLesson.current ? block : null;
      const next = planned ? await request<Attempt>(`/coach/blocks/${encodeURIComponent(planned.id)}/attempt`, {
        method: "POST", csrf: sessionRef.current?.csrf_token, body: { revision: planned.revision },
      }) : await request<Attempt>("/attempts", { method: "POST", body: { lesson_id: selectedLesson.current }, csrf: sessionRef.current?.csrf_token, idempotencyKey: startKey.current.key });
      acceptAttempt(next); setQuestionIndex(0); setNeedsReconcile(false); setSaveStatus("Answers save when you choose an option.");
      startKey.current = null; expiryCheck.current = null;
      await refreshProgress();
      navigate("practice", undefined, undefined, null, planned && { ...planned, attempt_id: next.id });
    } catch (error) {
      if (block && error instanceof ApiError && error.status === 409) {
        try {
          const updated = await request<CoachBlock>(`/coach/blocks/${encodeURIComponent(block.id)}`);
          navigate("coach-block", undefined, undefined, null, updated);
        } catch (reloadError) { if (await recoverSession(reloadError)) return; }
      }
      if (!await recoverSession(error)) setNotice({ text: error instanceof Error ? error.message : "Practice could not start. Please try again.", error: true });
    } finally { busyRef.current = false; setBusy(null); }
  }

  async function saveAnswer(itemId: string, optionId: string | null) {
    const current = attemptRef.current;
    if (!current || current.status !== "in_progress" || busyRef.current || needsReconcile) return;
    busyRef.current = true; setBusy("save"); setNotice(null);
    setOptimistic({ itemId, optionId }); setSaveStatus("Saving your answer…");
    try {
      const next = await request<Attempt>(`/attempts/${encodeURIComponent(current.id)}/responses/${encodeURIComponent(itemId)}`, {
        method: "PUT", csrf: sessionRef.current?.csrf_token, body: { option_id: optionId, revision: current.revision },
      });
      acceptAttempt(next); setNeedsReconcile(false); setSaveStatus("Answer saved to your account.");
      if (next.status !== "in_progress") await refreshProgress();
    } catch (error) {
      if (!await recoverSession(error)) {
        let reloaded = false;
        try {
          const latest = await request<Attempt>(`/attempts/${encodeURIComponent(current.id)}`);
          acceptAttempt(latest); reloaded = true;
          if (latest.status !== "in_progress") await refreshProgress();
        } catch { /* Preserve the last confirmed server state if recovery is unavailable. */ }
        setNeedsReconcile(!reloaded);
        setSaveStatus(reloaded ? "Showing the latest saved answers. Check your selection before continuing." : "Save not confirmed. Refresh saved answers before continuing.");
        setNotice({ text: error instanceof ApiError && error.status === 409
          ? "This practice changed or closed. The latest saved answers have been requested; check your selection and choose again if needed."
          : "The answer save could not be confirmed. Check the saved selection, then choose again if needed.", error: true });
      }
    } finally { setOptimistic(null); busyRef.current = false; setBusy(null); }
  }

  async function submitPractice(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const current = attemptRef.current;
    if (!current || busyRef.current || current.status !== "in_progress" || needsReconcile) return;
    busyRef.current = true; setBusy("submit"); setNotice(null);
    try {
      const next = await request<Attempt>(`/attempts/${encodeURIComponent(current.id)}/submit`, { method: "POST", body: {}, csrf: sessionRef.current?.csrf_token });
      acceptAttempt(next);
      await refreshProgress();
      window.requestAnimationFrame(() => mainRef.current?.focus({ preventScroll: true }));
    } catch (error) {
      if (!await recoverSession(error)) setNotice({ text: error instanceof Error ? error.message : "Submission could not be confirmed. Refresh saved answers to check its status.", error: true });
    } finally { busyRef.current = false; setBusy(null); }
  }

  function changeQuestion(index: number) {
    const origin = document.activeElement;
    setQuestionIndex(index);
    window.requestAnimationFrame(() => focusIfUnchanged(questionHeadingRef.current, origin));
  }

  const noticeElement = notice && <div className={`notice ${notice.error ? "error" : "success"}`} role={notice.error ? "alert" : "status"}>{notice.text}</div>;

  const skipLink = <a className="skip-link" href="#main-content" onClick={event => {
    // The workspace bookmark lives in the hash. Moving focus should preserve it.
    event.preventDefault();
    mainRef.current?.focus();
  }}>Skip to main content</a>;

  if (loading || (busy === "auth" && session?.user)) return <div className="boot-screen"><Brand /><main id="main-content"><div className="loading-line" aria-hidden="true" /><h1>Opening your workspace</h1><p role="status">Connecting to your saved learning progress…</p></main></div>;

  const betaAction = session?.beta_invites_enabled ? authMode : "account";
  const redeemInvitation = betaAction === "invitation";
  const recoverPassword = betaAction === "recovery";
  const choosePassword = session?.setup_required || betaAction !== "account";
  function selectAuthMode(mode: typeof authMode) {
    setNotice(null);
    setAuthMode(mode);
  }
  if (!session || !session.user) return <div className="auth-shell">
    {skipLink}
    <aside className="auth-story"><Brand /><div><span className="eyebrow">YOUR PERSONAL CLOUD WORKBENCH</span><h1>Understand it.<br />Put it to practice.</h1><p>A focused place to learn cloud concepts, check your understanding, and keep a record of your progress.</p><div className="auth-path"><span>01 <strong>Learn a concept</strong></span><span>02 <strong>Test your understanding</strong></span><span>03 <strong>See what to revisit</strong></span></div></div><small>CloudForge AI · Personal learning</small></aside>
    <main id="main-content" ref={mainRef} tabIndex={-1} className="auth-main">
      <div className="auth-form-wrap"><span className="badge"><span className="status-dot" /> Personal workspace</span>
        <h2>{recoverPassword ? "Reset your beta password" : redeemInvitation ? "Redeem your invitation" : session?.setup_required ? "Make this workspace yours." : "Welcome back."}</h2>
        <p className="muted">{betaAction !== "account" ? "Use the email and single-use code your operator gave you." :
          session?.setup_required ? "Create the owner account to begin." : "Sign in to continue your lesson and saved practice."}</p>
        {noticeElement}
        {session?.csrf_token ? <form key={betaAction} onSubmit={authenticate} className="auth-form">
          {(session.setup_required || redeemInvitation) && <label>Display name<input name="display_name" autoComplete="name" required maxLength={80} disabled={!!busy} /></label>}
          <label>Email<input name="email" type="email" autoComplete="username" required maxLength={254} disabled={!!busy} /></label>
          {betaAction !== "account" && <label>{recoverPassword ? "Recovery code" : "Invitation code"}<input name="code" autoComplete="off" spellCheck={false} required maxLength={128} disabled={!!busy} /></label>}
          <label>{recoverPassword ? "New password" : "Password"}<input name="password" type="password" autoComplete={choosePassword ? "new-password" : "current-password"} minLength={choosePassword ? 12 : undefined} maxLength={128} required disabled={!!busy} aria-describedby={choosePassword ? "password-help" : undefined} /></label>
          {choosePassword && <p id="password-help" className="field-help">Use 12–128 characters. Keep this password somewhere safe.</p>}
          <button type="submit" className="button primary full-width" disabled={!!busy}>{busy === "auth"
            ? recoverPassword ? "Resetting password…" : redeemInvitation ? "Redeeming invitation…" : "Opening workspace…"
            : recoverPassword ? "Reset password" : redeemInvitation ? "Redeem invitation" : session.setup_required ? "Create account" : "Sign in"}<Icon name="arrow" /></button>
          {session.beta_invites_enabled && (betaAction === "account" ? <>
            <button type="button" className="text-button" disabled={!!busy} onClick={() => selectAuthMode("invitation")}>Use an invitation</button>
            <button type="button" className="text-button" disabled={!!busy} onClick={() => selectAuthMode("recovery")}>Use a recovery code</button>
          </> : <button type="button" className="text-button" disabled={!!busy} onClick={() => selectAuthMode("account")}>Back to sign in</button>)}
        </form> : <button className="button primary" onClick={() => void bootstrap()}>Retry connection</button>}
        {notice?.error && session?.csrf_token && <button className="text-button" disabled={!!busy} onClick={() => void bootstrap()}>Refresh connection</button>}
        <p className="auth-footnote">Your lessons and results stay in this installation. Start with a lesson or local practice. Live labs require separate approval from your operator.</p>
      </div>
    </main>
  </div>;

  const question = attempt?.questions[questionIndex];
  const selected = question && optimistic?.itemId === question.id ? optimistic.optionId : question?.selected_option_id;
  const answered = attempt?.questions.filter((item) => item.selected_option_id !== null).length ?? 0;
  const firstName = session.user.display_name.trim().split(/\s+/)[0] || session.user.display_name;
  const latest = progress?.latest_attempt;
  const nextPlanEntry = plan?.entries.filter((entry) => !entry.completed && !entry.skipped).sort((a, b) => a.scheduled_date.localeCompare(b.scheduled_date))[0];
  const recommended = catalog.find((item) => item.id === nextPlanEntry?.lesson_id) ?? catalog.find((item) => !item.completed) ?? catalog.find((item) => item.attempt_count === 0) ?? catalog[0];
  const courseAvailable = !!evidenceId || !!policyPracticeRoute || (objectives?.pack_revision ?? 0) >= 4;
  const coachAvailable = catalog.some((item) => item.id === "cka-application-configuration");
  const hasServiceCase = objectives?.domains.some((domain) => domain.objectives.some((objective) =>
    objective.exercises.some((exercise) => exercise.id === serviceCaseId)));
  const followupProps = { csrf: session.csrf_token, onOpen: (route: FollowupRoute) => { navigate(route); }, onPlan: () => { navigate("plan"); },
    onSessionError: recoverSession, onDraftChange: recordDraftChange, onScheduleChanged: refreshReservedMinutes };
  const openNote = (id: string) => navigate({ noteId: id }, undefined, undefined, coachActivity || view === "coach" ? coach : null, block);
  const openNotePractice = (notePracticeId: string, resultId: string | null = null, destination?: NotePracticeRoute["destination"]) =>
    navigate({ notePracticeId, resultId, destination }, undefined, undefined, coachActivity ? coach : null, block);
  const openNoteSourceResult = (id: string, resultId: string) =>
    navigate("exercise", undefined, { id, resultId }, coachActivity ? coach : null, block);
  const coachRepair = coach?.status === "active" && coach.action === "repair" && coach.target_id === serviceCaseId
    ? coach.evidence?.find(item => item.kind === "manifest" && item.exercise_id === serviceCaseId && item.outcome === "failed") : null;
  const selectedSummary = catalog.find((item) => item.id === lesson?.id);
  const mappedObjectives = objectives?.domains.flatMap(domain => domain.objectives).filter(item => lesson?.objective_ids.includes(item.id)) ?? [];
  const nextCourseLesson = courseLinked && selectedSummary ? catalog[catalog.indexOf(selectedSummary) + 1] : null;

  const switchPrompt = switchTo && <SwitchDialog saving={switchSaving} error={switchError}
    canSave={!!courseDraftSave.current} onStay={() => setSwitchTo(null)} onSave={() => {
      const save = courseDraftSave.current;
      if (!save || switchSaving) return;
      setSwitchSaving(true);
      void save().then(ok => {
        if (ok) {
          unsavedManifest.current = false;
          setSwitchTo(null);
          window.location.assign(switchTo);
        } else setSwitchError("The save could not be confirmed. Stay here to review your draft.");
      }).catch(() => setSwitchError("The save could not be confirmed. Stay here to review your draft."))
        .finally(() => setSwitchSaving(false));
    }} />;
  const adminLink = session.user.installation_owner && <a className="text-button sidebar-admin-link" href="/admin"
    onClick={event => { if (!allowLeavingDraft()) event.preventDefault(); }}>Admin Center</a>;
  const operatorLabs = !session.user.beta_learner;
  const rememberedCourseId = enrollmentRoute === "catalog" || (sharedHome && selectedEnrollment !== session.user.id)
    ? selectedEnrollment : null;
  const sidebar = <aside className="sidebar">
    {adminLink ? <header className="sidebar-heading"><Brand dashboard />{adminLink}</header> : <Brand dashboard />}
    <nav aria-label="Main navigation">
      <button className={`nav-item ${sharedHome ? "active" : ""}`} aria-current={sharedHome ? "page" : undefined}
        onClick={() => { window.location.hash = "#dashboard"; }}><Icon name="dashboard" />Dashboard</button>
      <a className={`nav-item ${enrollmentRoute === "catalog" ? "active" : ""}`} href={catalogHref}
        aria-current={enrollmentRoute === "catalog" ? "page" : undefined}><Icon name="catalog" />Certification catalog</a>
    </nav>
    {enrollmentRoute && typeof enrollmentRoute === "object"
      ? <EnrollmentNavigation key={JSON.stringify(enrollmentRoute)} page={enrollmentRoute.page} onCourseOpen={rememberEnrollment} />
      : rememberedCourseId
        ? <EnrollmentRecords key={rememberedCourseId} id={rememberedCourseId} onSessionError={recoverSession}>
            <EnrollmentNavigation />
          </EnrollmentRecords>
      : !enrollmentRoute && <CkaNavigation key={view} title="Certified Kubernetes Administrator" courseAvailable={courseAvailable}
          current={view === "lesson" ? "lessons" : view === "review" ? "history" : view} onOpen={navigate} busy={!!busy} />}
  </aside>;
  if (enrollmentRoute) {
    const workspace = (
    <div className="app-shell">{skipLink}{sidebar}<div className="workspace">
      <header className="topbar"><span>{enrollmentRoute === "catalog" ? "Certification catalog" : enrollmentRoute === "agenda" ? "Study agenda" : "Course workspace"}</span>
        <div className="user-menu">{enrollmentRoute !== "agenda" && <a className="text-button" href={studyAgendaHref}>Study agenda</a>}<span className="user-name">{session.user.display_name}</span>
        <button className="text-button" onClick={()=>void logout()} disabled={!!busy}>Sign out</button></div></header>
      <main id="main-content" tabIndex={-1} ref={mainRef} className="cert-main">
        {noticeElement}<CertificationPanel key={typeof enrollmentRoute === "string" ? enrollmentRoute : JSON.stringify(enrollmentRoute)}
          location={enrollmentRoute} operatorLabs={operatorLabs} onDirty={recordDraftChange} csrf={session.csrf_token} onSessionError={recoverSession} />
      </main></div>{switchPrompt}
    </div>);
    return <CourseDraftContext.Provider value={courseDraftSave}>{typeof enrollmentRoute === "object"
      ? <EnrollmentRecords key={enrollmentRoute.id} id={enrollmentRoute.id} onSessionError={recoverSession}>{workspace}</EnrollmentRecords>
      : workspace}</CourseDraftContext.Provider>;
  }
  return <CourseDraftContext.Provider value={courseDraftSave}><div className="app-shell">
    {switchPrompt}{skipLink}{sidebar}
    <div className="workspace">
      <header className="topbar"><div className="breadcrumb">{sharedHome ? "CloudForge" : "CKA v1.37"} <span>/</span> <strong>{view === "cka-mock" ? "CKA mock pilot" : view === "live-practical" ? "Timed live practical" : view === "pod-lab" ? "Pod incident lab" : view === "rollout-lab" ? "Deployment rollout lab" : view === "storage-lab" ? "Live storage lab" : view === "live-lab" ? "Live Kubernetes lab" : view === "overlay" ? "Local render exercise" : view === "dashboard" ? "Overview" : view === "course" ? "CKA course" : view === "checkpoint" ? "Checkpoint" : view === "coach-block" ? "Planned activity" : view === "coach" ? "Learning coach" : view === "coach-review" ? "Coach review" : view === "lesson" || view === "lessons" ? "Learning center" : view === "exercise" ? (exerciseRoute?.id === serviceCaseId ? "Troubleshooting case" : "Configuration exercise") : view === "notes" ? "My notes" : view === "objectives" ? "Objective map" : view === "plan" ? "Study plan" : view === "history" || view === "review" ? "Practice history" : "Concept practice"}</strong></div><div className="user-menu">{sharedHome && <a className="text-button" href={studyAgendaHref}>Study agenda</a>}<span className="avatar" aria-hidden="true">{session.user.display_name.slice(0, 1).toUpperCase()}</span><span className="user-name">{session.user.display_name}</span><button className="text-button" onClick={() => void logout()} disabled={!!busy}>Sign out</button></div></header>
      {!sharedHome && !evidenceId && <div className="release-strip"><span>{courseAvailable ? "CKA COURSE" : "CKA LEARNING STARTER"}</span><p>{progress && <>{progress.total_lessons} lessons and {progress.available_questions} concept questions. </>}{courseAvailable ? "Local manifest checks and troubleshooting snapshots." : "Partial curriculum."}</p></div>}
      <main id="main-content" ref={mainRef} tabIndex={-1} className="main-content">
        {noticeElement}
        {sharedHome && <LearnerDashboard firstName={firstName} returnActivity={returnActivity} csrf={session.csrf_token} onSessionError={recoverSession} />}
        {returnObjective && !evidenceId && <a className="text-button" href={window.location.pathname + evidenceHash(returnObjective)}
          onClick={event => { if (!allowLeavingDraft()) event.preventDefault(); }}>Return to objective evidence</a>}
        {policyPracticeRoute ? <PolicyPracticePanel key={JSON.stringify(policyPracticeRoute)} route={policyPracticeRoute}
          csrf={session.csrf_token} onDraftChange={recordDraftChange} onSessionError={recoverSession} />
          : evidenceId ? <ObjectiveEvidencePanel key={evidenceId} id={evidenceId} csrf={session.csrf_token} onSessionError={recoverSession} /> : !lesson || !progress ? <section className="empty-state"><h1>Your progress is unavailable</h1><p>We could not load the learning service. Your saved work has not been replaced.</p><button className="button primary" disabled={!!busy} onClick={() => void bootstrap()}>Retry connection</button></section> : <>
          {block && view !== "coach-block" && <aside className="coach-activity coach-activity-row" aria-label="Planned activity">
            <span>Study block · {calendarDate(block.scheduled_date)}</span>
            <button className="text-button" data-testid="coach-block-return" disabled={!!busy} onClick={() => void loadBlock(block.id)}>Return to study block →</button>
          </aside>}
          {view === "coach-block" && (block
            ? <PlannedBlockDetail block={block} busy={!!busy} onAction={() => openActivity(block.activity, block)}
                onEvidence={(item) => openCoachEvidence(item, block)} onSwitch={() => void loadBlock(block.id, "switch")}
                onFinish={() => void loadBlock(block.id, "finish")} onPlan={() => navigate("plan")}
                onDue={(id) => navigate({ id, screen: "exercise" }, undefined, undefined, null, block)} />
            : <section><h1>Study block unavailable</h1><button className="text-button" onClick={() => navigate("plan")}>Open study plan</button></section>)}
          {coachActivity && coach && (view === "notes" || view === "lesson" || view === "practice" || view === "exercise" || view === "review" || view === "checkpoint") &&
            <CoachActivity coach={coach} busy={!!busy} showHint={view === "exercise" && exerciseRoute?.id === coach.target_id &&
              !exerciseRoute?.resultId && exerciseRoute?.id !== serviceCaseId}
              onReturn={returnToCoach}
              onHint={() => void coachCommand({ command: "hint" })} />}
          {coachRepair && (view === "coach" || (coachActivity && view === "exercise" && exerciseRoute?.id === serviceCaseId && !exerciseRoute?.resultId)) &&
            <MatchingNote key={coachRepair.result_id} resultId={coachRepair.result_id} csrf={session.csrf_token} onOpenNote={openNote} onSessionError={recoverSession} />}
          {view === "notes" && (notePractice
            ? <NotePracticePanel key={`${notePractice.notePracticeId}/${notePractice.resultId ?? ""}`} route={notePractice}
                csrf={session.csrf_token} onSessionError={recoverSession} onOpen={openNotePractice} onNote={openNote}
                onOriginal={resultId => openNoteSourceResult(serviceCaseId, resultId)} onDirty={recordDraftChange} />
            : noteId ? <NoteDetail key={noteId} noteId={noteId} csrf={session.csrf_token} onSessionError={recoverSession} onList={() => navigate("notes")}
                onDirty={recordDraftChange} onPractice={openNotePractice} onResult={openNoteSourceResult} />
            : <NotesList csrf={session.csrf_token} onSessionError={recoverSession} onOpenNote={openNote} onPractice={openNotePractice} />)}
          {view === "checkpoint" && checkpointRoute && <CheckpointPanel key={`${checkpointRoute.runId}/${checkpointRoute.resultId ?? ""}`}
            route={checkpointRoute} csrf={session.csrf_token} onOpen={navigate} onBack={() => navigate("dashboard")}
            resultFollowup={coachAvailable && checkpointRoute.resultId && <CoachFollowups surface="checkpoint"
              sourceResultId={checkpointRoute.resultId} {...followupProps} />}
            handoff={block?.activity.action === "checkpoint" && block.activity.target_id === checkpointRoute.runId
              ? block.activity.evidence?.find((item) => item.kind === "checkpoint" && item.run_id === checkpointRoute.runId)
              : coachActivity && coach?.action === "checkpoint" && coach.target_id === checkpointRoute.runId
              ? coach.evidence?.find((item) => item.kind === "checkpoint" && item.run_id === checkpointRoute.runId) : undefined}
            onCoach={!coachActivity && coachAvailable ? () => void coachCommand({ command: "start", scope: "dashboard" }) : undefined} coachBusy={!!busy}
            onSessionError={recoverSession} onDraftChange={recordDraftChange} />}
          {view === "coach-review" && followupRoute && <CoachFollowups surface="detail" route={followupRoute} {...followupProps} onCoach={coachActivity ? returnToCoach : undefined}
            currentActivity={coach?.status === "active" && coach.action === "followup" && coach.target_id === followupRoute.id} />}
          {view === "coach" && <CoachPanel key={coach?.id} coach={coach} busy={!!busy} onAction={() => coach && openActivity(coach)} onReview={openCoachedReview} onEvidence={openCoachEvidence}
            planning={coach?.scope === "dashboard" && coach.status === "active" && !coach.due_review && coach.action !== "complete" && coach.action !== "followup" &&
              <BlockPlanner onEvidence={openCoachEvidence} key={coach.revision} coach={coach} busy={!!busy} csrf={session.csrf_token} onPlan={() => navigate("plan")}
                onBlock={(saved) => { navigate("coach-block", undefined, undefined, null, saved); void refreshReservedMinutes(); }} onSessionError={recoverSession} />}
            onNetworkResult={(id) => navigate("exercise", undefined, { id: "cka-network-policy-ingress", resultId: id }, coach)} onCommand={coachCommand} />}
          {view === "coach" && coachAvailable && <CoachFollowups surface="coach" scope={coach?.scope} coachRevision={coach?.revision} {...followupProps}
            onScheduleChanged={() => { void refreshReservedMinutes(); if (coach?.status === "active") void coachCommand({ command: "refresh" }); }} />}
          {courseLinked && <button className="text-button back-link" disabled={!!busy} onClick={() => navigate("course")}>← Back to CKA course</button>}
          {!operatorLabs && ["cka-mock", "live-practical", "live-lab", "storage-lab", "rollout-lab", "pod-lab"].includes(view) &&
            <section className="empty-state"><h1>Operator access required</h1><p>This activity is reserved for the operator.</p>
              <button className="button secondary" onClick={() => navigate("course")}>Back to CKA course</button></section>}
          {operatorLabs && view === "cka-mock" && <MockPilot key={mockRoute.id} {...mockRoute} csrf={session.csrf_token} onSessionError={recoverSession} />}
          {view === "course" && objectives && (courseFinalId
            ? <CourseFinalPanel key={courseFinalId} id={courseFinalId} csrf={session.csrf_token} objectives={objectives} onDirty={recordDraftChange}
                onSessionError={recoverSession} onBack={() => navigate("course")} onOpenFinal={(id) => navigate({ courseFinalId: id })}
                onLesson={(id) => void openLesson(id)} lessons={catalog} />
            : <CoursePanel operatorLabs={operatorLabs} onPractical={() => navigate("live-practical")} onStorageLab={() => navigate("storage-lab")} onLiveLab={() => navigate("live-lab")} csrf={session.csrf_token} objectives={objectives} busy={!!busy} onSessionError={recoverSession}
                onLesson={(id, practice) => void openLesson(id, practice)} onExercise={openExercise}
                onOpenFinal={(id) => navigate({ courseFinalId: id })} onPlan={() => navigate("plan")}
                onCoach={() => void coachCommand({ command: "start", scope: "dashboard" })} />)}
          {view === "dashboard" && <>
            <h2 className="cka-tools-title">CKA study tools</h2>
            <div className="stats-row" aria-label="Saved progress">
              <div className="stat"><span>LESSONS STUDIED</span><strong>{progress.completed_lessons}<small> / {progress.total_lessons}</small></strong><p>Self-reported lesson completion</p></div>
              <div className="stat"><span>CONCEPT PRACTICE</span><strong>{progress.attempt_count}<small> attempts</small></strong><p>{progress.available_questions} questions across the learning pack</p></div>
              <div className="stat"><span>PRACTICAL EVIDENCE</span><strong className="stat-text">Local checks</strong><p>Saved manifests and snapshot repairs</p></div>
            </div>
            {courseAvailable && <section className="course-entry" aria-label="CKA course introduction"><div>
              <h2>Study for the Certified Kubernetes Administrator exam</h2><p>Follow the five-domain syllabus, practice a repair, and check what you learned in the final assessment.</p></div>
              <button className="button primary" disabled={!!busy} onClick={() => navigate("course")}>Open CKA course <Icon name="arrow" /></button></section>}
            {coachAvailable && <section className="coach-entry" aria-label="Coached study">
              <div><h2>Choose my next CKA activity</h2><p>Your review dates and saved results guide practice in {hasServiceCase ? "application configuration, NetworkPolicy, and Service troubleshooting" : "application configuration and NetworkPolicy"}.</p></div>
              <button className="button primary" data-testid="dashboard-coach" disabled={!!busy} onClick={() => void coachCommand({ command: "start", scope: "dashboard" })}>Coach my next 15 minutes <Icon name="arrow" /></button>
            </section>}
            <CoachFollowups surface="dashboard" ckaAvailable={coachAvailable} {...followupProps} />
            {coachAvailable && <PlannedBlocks surface="dashboard" busy={!!busy} onOpen={(saved) => void loadBlock(saved.id)} onSessionError={recoverSession} />}
            <CheckpointEntry csrf={session.csrf_token} onOpen={navigate} onSessionError={recoverSession} />
            {recommended && <section className="next-step"><div className="next-step-copy"><div className="section-kicker"><span className="eyebrow">YOUR NEXT STEP</span><span className="badge teal">{nextPlanEntry?.source_attempt_id ? `${nextPlanEntry.estimated_minutes} min review` : `${recommended.minutes} min lesson`}</span></div><h2>{nextPlanEntry?.source_attempt_id ? nextPlanEntry.title : recommended.title}</h2><p>{nextPlanEntry?.source_attempt_id ? "Revisit the choices and explanations saved with this practice." : recommended.subtitle}</p><button className="button primary" disabled={!!busy} onClick={() => nextPlanEntry?.source_attempt_id ? void openArchived(nextPlanEntry.source_attempt_id) : void openLesson(recommended.id)}>{nextPlanEntry?.source_attempt_id ? "Open saved result" : recommended.completed ? "Review lesson" : "Open lesson"}<Icon name="arrow" /></button>{nextPlanEntry && <p className="next-date">Scheduled {calendarDate(nextPlanEntry.scheduled_date)}</p>}</div><div className="next-step-context"><span className="eyebrow">LEARN → PRACTICE → REFLECT</span><h3>{recommended.domain}</h3><p>{recommended.question_count} questions follow this lesson.</p><span className="badge">{recommended.completed ? "Lesson studied" : "Ready to study"}</span><button className="text-button" disabled={!!busy} onClick={() => navigate("lessons")}>Explore all lessons →</button></div></section>}
            <div className="dashboard-bottom"><section><div className="section-title"><h2>Your study rhythm</h2><button className="text-button" disabled={!!busy} onClick={() => navigate("plan")}>{plan ? "Open study plan" : "Create a study plan"} →</button></div>{plan ? <><div className="plan-dashboard-stat"><strong>{plan.remaining_minutes}</strong><span>minutes remaining in your plan</span></div><p className="muted">{plan.weekly_minutes} minutes per week, starting {calendarDate(plan.start_date)}. Your dates and skipped activities stay as you set them.</p>{plan.warnings.length > 0 && <p className="small-note">Your plan has {plan.warnings.length} schedule {plan.warnings.length === 1 ? "warning" : "warnings"} to review.</p>}</> : <><p className="muted">Choose your weekly study time and a start date. Build a schedule for the {catalog.length} lessons, then adjust it as life changes.</p><button className="button secondary" disabled={!!busy} onClick={() => navigate("plan")}>Set your study rhythm<Icon name="arrow" /></button></>}<p className="small-note">Activity completion records study and a submitted practice. It does not measure practical competency.</p></section><section className="recent-section"><div className="section-title"><h2>Latest practice</h2><span>SAVED RECORD</span></div>{latest ? <><h3>{latest.lesson_title}</h3>{latest.status === "in_progress" ? <><div className="record-status"><span className="status-dot" /> Practice in progress</div><p className="muted">Your timer continues while you are away.</p></> : <><div className="latest-score">{latest.score}<span> / {latest.total}</span></div><p className="muted">{latest.status === "expired" ? "Time expired" : "Submitted"} · {dateLabel(latest.submitted_at)}</p></>}<button className="text-button" disabled={!!busy} onClick={() => latest.status === "in_progress" ? void openLesson(latest.lesson_id, true) : void openArchived(latest.id)}>{latest.status === "in_progress" ? "Resume practice" : "Review answers"} →</button></> : <><div className="empty-symbol" aria-hidden="true"><Icon name="practice" /></div><p className="muted">No scored practice yet. Start with a lesson, then check your understanding.</p></>}</section></div>
          </>}
          {view === "lessons" && <LessonLibrary courseAvailable={courseAvailable} lessons={catalog} busy={!!busy} onOpen={(id, practice) => void openLesson(id, practice)} />}
          {operatorLabs && view === "live-practical" && <PracticalPanel key={`${liveLab?.labId ?? ""}/${liveLab?.eventId ?? ""}`}
            route={liveLab} csrf={session.csrf_token} onOpen={target => navigate(target ? {...target, lab: "live-practical"} : "live-practical")}
            onCourse={() => navigate("course")} onLesson={id => void openLesson(id)} onSessionError={recoverSession} />}
          {operatorLabs && (view === "live-lab" || view === "storage-lab" || view === "rollout-lab" || view === "pod-lab") && <LiveLabPanel kind={view} key={`${view}/${liveLab?.labId ?? ""}/${liveLab?.eventId ?? ""}`}
            route={liveLab} csrf={session.csrf_token} onOpen={target => navigate(target ? {...target, lab: view === "live-lab" ? undefined : view} : view)}
            onCourse={() => navigate("course")} onSessionError={recoverSession} />}
          {view === "overlay" && overlay && <OverlayPanel key={`${overlay.overlayId}/${overlay.resultId ?? ""}`}
            route={overlay} csrf={session.csrf_token} onOpen={target => navigate(target)}
            onLesson={() => void openLesson(overlayLessonId)} onDirty={recordDraftChange} onSessionError={recoverSession} />}
          {view === "objectives" && objectives && <ObjectiveMapPanel operatorLabs={operatorLabs} focusObjective={mapFocus} onPodLab={() => navigate("pod-lab")} onRolloutLab={() => navigate("rollout-lab")} onStorageLab={() => navigate("storage-lab")} onLiveLab={() => navigate("live-lab")} onOverlay={() => void openOverlay()} map={objectives} lessons={catalog} busy={!!busy} onExercise={openExercise} onCoach={coachAvailable ? (scope) => void coachCommand({ command: "start", scope }) : undefined} onOpen={(id, practice) => void openLesson(id, practice)} />}
          {view === "history" && <PracticeHistoryPanel history={history} busy={!!busy} onOpen={(id) => void openArchived(id)} onRefresh={refreshHistory} onLessons={() => navigate("lessons")} />}
          {operatorLabs && view === "history" && courseAvailable && <>
            <PracticalHistory onOpen={target => navigate(target ? {...target, lab: "live-practical"} : "live-practical")} onSessionError={recoverSession} />
            <LiveLabHistory onOpen={target => navigate(target ?? "live-lab")} onSessionError={recoverSession} />
            <LiveLabHistory kind="pod-lab" onOpen={target => navigate(target ? {...target, lab: "pod-lab"} : "pod-lab")} onSessionError={recoverSession} />
            <LiveLabHistory kind="rollout-lab" onOpen={target => navigate(target ? {...target, lab: "rollout-lab"} : "rollout-lab")} onSessionError={recoverSession} />
            <LiveLabHistory kind="storage-lab" onOpen={target => navigate(target ? {...target, lab: "storage-lab"} : "storage-lab")} onSessionError={recoverSession} />
          </>}
          {view === "review" && (archivedAttempt ? <SavedResultPanel key={archivedAttempt.id} attempt={archivedAttempt} plan={plan} busy={!!busy} conflict={planConflict} onHistory={() => navigate("history")} onPlan={() => navigate("plan")} onScheduledReview={(entryId) => navigate("plan", entryId)} onSchedule={scheduleReview} onRefreshPlan={refreshPlan} /> : <section className="empty-state"><h1>Saved result unavailable</h1><p>This result could not be opened. It may be unfinished or unavailable to this account.</p><button className="button secondary" disabled={!!busy} onClick={() => navigate("history")}>Back to history</button></section>)}
          {view === "plan" && <>{archivedAttempt && <button className="text-button back-link" disabled={!!busy} onClick={() => void openArchived(archivedAttempt.id)}>← Return to saved result</button>}<StudyPlanPanel coachReviews={coachAvailable && <><CoachFollowups surface="plan" {...followupProps} />
            <PlannedBlocks surface="plan" busy={!!busy} onOpen={(saved) => void loadBlock(saved.id)} onSessionError={recoverSession} /></>} plan={plan} lessonCount={catalog.length} focusRequest={planFocusRequest} refreshKey={planRefreshKey} busy={!!busy} conflict={planConflict} onGenerate={savePlan} onEdit={editPlanEntry} onRefresh={refreshPlan} onOpen={(id) => void openLesson(id)} onArchive={(id) => void openArchived(id)} /></>}

          {view === "exercise" && exerciseRoute && (exerciseRoute.resultId && !exerciseRoute.draft
            ? <CheckedManifest csrf={session.csrf_token} key={exerciseRoute.resultId} exerciseId={exerciseRoute.id} resultId={exerciseRoute.resultId} onBack={() => openExercise(exerciseRoute.id)}
                onOpenNote={openNote} onSubmittedDraft={() => navigate("exercise", undefined, { ...exerciseRoute, draft: "submitted" })}
                onConnectionDraft={() => navigate("exercise", undefined, { ...exerciseRoute, draft: "connection" })} onSessionError={recoverSession} />
            : <ExerciseEditor key={`${exerciseRoute.id}/${exerciseRoute.resultId ?? ""}`} exerciseId={exerciseRoute.id} csrf={session.csrf_token}
                submittedResultId={exerciseRoute.draft === "submitted" ? exerciseRoute.resultId ?? undefined : undefined}
                connectionResultId={exerciseRoute.draft === "connection" ? exerciseRoute.resultId ?? undefined : undefined}
                onSavedSubmission={() => openExercise(exerciseRoute.id)} onResult={(id) => openExercise(exerciseRoute.id, id)}
                backLabel={exerciseRoute.draft ? "Back to saved result" : courseLinked ? "Course syllabus" : undefined}
                onMap={() => exerciseRoute.draft ? openExercise(exerciseRoute.id, exerciseRoute.resultId) : navigate(courseLinked ? "course" : "objectives")}
                onSessionError={recoverSession} onDraftChange={recordDraftChange} />)}

          {view === "lesson" && <>
            <ReturnToQuestion />
            {!courseLinked && <button className="text-button back-link" disabled={!!busy} onClick={() => navigate("lessons")}>← Back to lessons</button>}
            <div className="page-heading"><div><p className="eyebrow">LEARNING CENTER / KUBERNETES</p><h1>{lesson.title}</h1><p className="lead">{lesson.subtitle}</p></div><span className={`badge ${lesson.completed ? "teal" : ""}`}>{lesson.completed ? "Completed" : `${lesson.minutes} min read`}</span></div>
            <div className="lesson-layout"><article className="lesson-article"><div className="lesson-meta"><span>{lesson.domain}</span><span>Lesson revision {lesson.revision}</span></div>{lesson.sections.map((section, index) => <section key={`${section.heading}-${index}`}><h2>{section.heading}</h2>{section.paragraphs.map((paragraph, i) => <p key={i}>{paragraph}</p>)}{section.code && <pre><code>{section.code}</code></pre>}</section>)}<div className="completion-block"><div><h2>{lesson.completed ? "Lesson complete" : "Ready for a knowledge check?"}</h2><p>Marking complete records that you studied this lesson.</p></div><button className={`button ${lesson.completed ? "secondary" : "primary"}`} onClick={() => void toggleCompletion()} disabled={!!busy}>{busy === "completion" ? "Saving…" : lesson.completed ? "Mark lesson incomplete" : "Mark lesson complete"}{lesson.completed && <Icon name="check" />}</button></div>{lesson.exercises.map((exercise) => <section className="lesson-exercise" key={exercise.id}><div><p className="eyebrow">{exercise.id === serviceCaseId ? "Troubleshooting case" : "Configuration exercise"}</p><h2>{exercise.title}</h2></div><button className="button secondary" data-testid={`lesson-exercise-${exercise.id}`} aria-label={`Open ${exercise.id === serviceCaseId ? "case" : "exercise"}: ${exercise.title}`} disabled={!!busy} onClick={() => openExercise(exercise.id)}>Open {exercise.id === serviceCaseId ? "case" : "exercise"} <Icon name="arrow" /></button></section>)}{courseAvailable && <SnapshotEntry surface="lesson" id={lesson.id} />}{lesson.id === overlayLessonId && <section className="lesson-exercise">
              <div><p className="eyebrow">Local render exercise</p><h2>{overlayTitle}</h2></div>
              <button className="button secondary" aria-label={overlayTitle} disabled={!!busy} onClick={() => void openOverlay()}>Open exercise <Icon name="arrow" /></button>
            </section>}{operatorLabs && courseAvailable && liveLabLessonIds.includes(lesson.id) && <section className="lesson-exercise">
              <div><p className="eyebrow">Live Kubernetes lab</p><h2>Repair the reporting Service</h2></div>
              <button className="button secondary" disabled={!!busy} onClick={() => navigate("live-lab")}>{liveLabEntry}</button>
            </section>}{operatorLabs && courseAvailable && lesson.id === "cka-deployments" && <section className="lesson-exercise">
              <div><p className="eyebrow">Guided Kubernetes lab</p><h2>{rolloutLabTitle}</h2></div>
              <button className="button secondary" disabled={!!busy} onClick={() => navigate("rollout-lab")}>{rolloutLabEntry}</button>
            </section>}{operatorLabs && courseAvailable && lesson.id === "cka-deployments" && <section className="lesson-exercise">
              <div><p className="eyebrow">Guided Kubernetes lab</p><h2>{podLabTitle}</h2></div>
              <button className="button secondary" disabled={!!busy} onClick={() => navigate("pod-lab")}>{podLabEntry}</button>
            </section>}{operatorLabs && courseAvailable && lesson.id === "cka-storage" && <section className="lesson-exercise">
              <div><p className="eyebrow">Live storage lab</p><h2>{storageLabTitle}</h2></div>
              <button className="button secondary" disabled={!!busy} onClick={() => navigate("storage-lab")}>{storageLabEntry}</button>
            </section>}<ReturnToQuestion afterReading /><div className="lesson-next"><p>Put the concept into practice{selectedSummary ? ` with ${selectedSummary.question_count} questions` : ""}.</p><button className="button secondary" onClick={() => courseLinked ? void openLesson(lesson.id, true) : navigate("practice")}>Open practice<Icon name="arrow" /></button></div></article><aside className="lesson-aside"><p className="eyebrow">OFFICIAL DOCUMENTATION</p><h2>Go to the source.</h2><p>Use the documentation to explore the concept in more detail.</p><ul className="source-list">{lesson.sources.map((source, index) => { const url = safeSourceUrl(source.url); return <li key={index}>{url ? <a href={url} target="_blank" rel="noopener noreferrer">{source.title}<span aria-hidden="true">↗</span><span className="sr-only"> (opens in a new tab)</span></a> : <span>{source.title} — link unavailable</span>}</li>; })}</ul><div className="scope-note"><span className="eyebrow">WHAT THIS COVERS</span><p>{mappedObjectives.map(item => item.title).join(" · ") || lesson.mapping_note}</p></div></aside></div>
          </>}

          {view === "practice" && <>
            <div className="page-heading"><div><p className="eyebrow">ASSESSMENT CENTER / CONCEPT PRACTICE</p><h1>{attempt && attempt.status !== "in_progress" ? "Practice results" : "Check your understanding."}</h1><p className="lead">A short knowledge check on the lesson. This is not a CKA exam simulation.</p></div><span className="badge">Knowledge only</span></div>
            <div className="practice-lesson-picker"><label>Practice lesson<select value={lesson.id} disabled={!!busy} onChange={(event) => void openLesson(event.target.value, true)}>{catalog.map((item) => <option key={item.id} value={item.id}>{item.title}{item.active_attempt_id ? " · in progress" : ""}</option>)}</select></label><p>{selectedSummary?.attempt_count ?? 0} scored attempts for this lesson · Best: {selectedSummary?.best_score === null || selectedSummary?.best_score === undefined ? "Not assessed" : `${selectedSummary.best_score} / ${selectedSummary.question_count}`}</p></div>
            {!attempt && <section className="practice-intro"><span className="large-line-icon" aria-hidden="true"><Icon name="practice" /></span><h2>{selectedSummary ? `${selectedSummary.question_count} questions. One focused concept.` : "Check the concept."}</h2><p className="practice-topic">{lesson.title}</p><p>Choose one answer per question. Each selection saves to your account, and explanations appear after you submit.</p><dl className="practice-rules"><div><dt>Questions</dt><dd>{selectedSummary?.question_count ?? "—"}</dd></div><div><dt>Time limit</dt><dd>10 minutes</dd></div><div><dt>Scoring</dt><dd>1 point per correct answer</dd></div></dl><p className="small-note">The timer continues if you leave. Unanswered questions receive no credit. Repeated practice uses the same small question bank and is not fresh readiness evidence.</p><div className="button-row"><button className="button primary" onClick={() => void startPractice()} disabled={!!busy}>{busy === "start" ? "Starting…" : "Start practice"}<Icon name="arrow" /></button><button className="text-button" onClick={() => courseLinked ? void openLesson(lesson.id) : navigate("lesson")}>Review the lesson</button></div></section>}

            {attempt?.status === "in_progress" && question && <div className="practice-layout"><section className="question-panel"><div className="question-top"><h2 tabIndex={-1} ref={questionHeadingRef}>Question {questionIndex + 1} of {attempt.questions.length}</h2><span className={`timer ${remainingSeconds < 60 ? "urgent" : ""}`} aria-label={`${Math.floor(remainingSeconds / 60)} minutes ${remainingSeconds % 60} seconds remaining`}><span aria-hidden="true">◷</span> {String(Math.floor(remainingSeconds / 60)).padStart(2, "0")}:{String(remainingSeconds % 60).padStart(2, "0")}</span></div>{remainingSeconds === 0 && <p className="notice error" role="status">The time limit has been reached. Checking the saved result… If this does not update, refresh saved answers.</p>}<form onSubmit={submitPractice}><fieldset className="question-fieldset" disabled={!!busy || remainingSeconds === 0 || needsReconcile}><legend>{question.prompt}</legend><div className="answer-options">{question.options.map((option, index) => <label key={option.id} className={`answer-option ${selected === option.id ? "selected" : ""}`}><input type="radio" name={`question-${question.id}`} value={option.id} checked={selected === option.id} onChange={() => void saveAnswer(question.id, option.id)} /><span className="option-letter" aria-hidden="true">{String.fromCharCode(65 + index)}</span><span>{option.text}</span></label>)}</div></fieldset><div className="save-row"><span className="save-status" role="status">{saveStatus}</span><button type="button" className="text-button" disabled={!!busy || remainingSeconds === 0 || !selected || needsReconcile} onClick={() => void saveAnswer(question.id, null)}>Clear answer</button></div><div className="question-actions"><button type="button" className="button secondary" disabled={questionIndex === 0 || !!busy} onClick={() => changeQuestion(questionIndex - 1)}>Previous question</button>{questionIndex < attempt.questions.length - 1 ? <button key="next-question" type="button" className="button primary" disabled={!!busy} onClick={() => changeQuestion(questionIndex + 1)}>Next question<Icon name="arrow" /></button> : <button key="submit-answers" type="submit" className="button primary" disabled={!!busy || remainingSeconds === 0 || needsReconcile}>{busy === "submit" ? "Submitting…" : "Submit answers"}<Icon name="check" /></button>}</div>{questionIndex === attempt.questions.length - 1 && <p className="small-note">{answered} of {attempt.questions.length} answered. Submitting ends this attempt and reveals explanations.</p>}</form></section><aside className="practice-aside"><p className="eyebrow">YOUR ATTEMPT</p><h2>{answered} of {attempt.questions.length} answered</h2><div className="question-jumps" aria-label="Jump to a question">{attempt.questions.map((item, index) => <button key={item.id} disabled={!!busy} onClick={() => changeQuestion(index)} aria-label={`Go to question ${index + 1}${item.selected_option_id ? ", answered" : ", unanswered"}`} aria-current={index === questionIndex ? "step" : undefined} className={`${item.selected_option_id ? "answered" : ""} ${index === questionIndex ? "current" : ""}`}>{index + 1}</button>)}</div><p>Selections save as you go. You can revisit them before submitting.</p><button className="text-button" onClick={() => void refreshAttempt()} disabled={!!busy}>{busy === "refresh" ? "Refreshing…" : "Refresh saved answers"}</button><div className="scope-note"><span className="eyebrow">KEEP IT USEFUL</span><p>Use your own understanding first. Your result is a learning signal, not a certification readiness score.</p></div></aside></div>}

            {attempt && attempt.status !== "in_progress" && <>
              <section className="result-summary"><div><p className="eyebrow">{attempt.status === "expired" ? "TIME LIMIT REACHED" : "PRACTICE COMPLETE"}</p><div className="result-score" aria-label={`Score: ${attempt.score} out of ${attempt.total}`}>{attempt.score}<span> / {attempt.total}</span></div><p>Correct answers · {dateLabel(attempt.submitted_at)}</p></div><div className="result-copy"><h2>A result to learn from.</h2><p>Review the explanations below and revisit the lesson where needed. This small concept check does not assess practical skills.</p><div className="button-row"><button className="button secondary" onClick={() => courseLinked ? void openLesson(lesson.id) : navigate("lesson")}>Review lesson</button>{!block && <button className="button primary" onClick={() => void startPractice()} disabled={!!busy}>{busy === "start" ? "Starting…" : "New practice"}<Icon name="arrow" /></button>}</div><button className="text-button" disabled={!!busy} onClick={() => void openArchived(attempt.id)}>Review missed answers and schedule a follow-up →</button><p className="small-note">A new attempt uses the same question bank; repeated scores are not independent evidence.</p></div></section>
              {courseLinked && <div className="course-quiz-next"><h2>{(attempt.score ?? 0) >= 4 ? "Lesson quiz passed" : "Review this lesson"}</h2>
                <p>{(attempt.score ?? 0) >= 4 ? "Your score meets the course threshold of four correct answers." : "Review the missed answers below, then return to the worked example."}</p>
                {nextCourseLesson ? <button className="button secondary" disabled={!!busy} onClick={() => void openLesson(nextCourseLesson.id)}>Next lesson · {nextCourseLesson.title}</button>
                  : <button className="button secondary" onClick={() => navigate("course")}>Return to syllabus</button>}</div>}
              <section aria-label="Answer review" className="answer-review"><div className="section-title"><h2>Answer review</h2><span>REVIEW AND LEARN</span></div>{attempt.questions.map((item, index) => {
                const review = attempt.review?.find((result) => result.item_id === item.id);
                const chosen = item.options.find((option) => option.id === item.selected_option_id);
                const correct = item.options.find((option) => option.id === review?.correct_option_id);
                return <article className="review-item" key={item.id}><div className="review-heading"><span className="path-number">{String(index + 1).padStart(2, "0")}</span><h3>{item.prompt}</h3><span className={`badge ${review?.correct ? "teal" : "amber"}`}>{review ? review.correct ? "Correct" : chosen ? "Revisit" : "Unanswered" : "Review unavailable"}</span></div><dl><div><dt>Your answer</dt><dd>{chosen?.text ?? "No answer selected"}</dd></div>{correct && <div><dt>Correct answer</dt><dd>{correct.text}</dd></div>}</dl>{review && <p className="review-explanation">{review.explanation}</p>}</article>;
              })}</section>
            </>}
          </>}
          <footer className="page-footer"><span>CLOUDFORGE AI</span><p>Your study marks, practice scores and lab findings are saved separately.</p></footer>
        </>}
      </main>
    </div>
  </div></CourseDraftContext.Provider>;
}
