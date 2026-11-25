import type { components } from "../../../packages/contracts/schema";

// Generated from the backend OpenAPI schema by npm run contracts:generate.
export type User = components["schemas"]["UserView"];
export type Session = components["schemas"]["SessionResponse"];
export type Lesson = components["schemas"]["LessonResponse"];
export type Question = components["schemas"]["QuestionView"];
export type Attempt = components["schemas"]["AttemptResponse"];
export type Progress = components["schemas"]["ProgressResponse"];
export type LessonSummary = components["schemas"]["LessonSummary"];
export type LessonCatalog = components["schemas"]["LessonCatalogResponse"];
export type ObjectiveMap = components["schemas"]["ObjectiveMapResponse"];
export type StudyPlanResponse = components["schemas"]["StudyPlanResponse"];
export type StudyPlan = components["schemas"]["StudyPlan"];
export type PlanEntry = components["schemas"]["PlanEntry"];
export type PracticeHistoryItem = components["schemas"]["PracticeHistoryItem"];
export type PracticeHistory = components["schemas"]["PracticeHistoryResponse"];
export type CoachSession = components["schemas"]["CoachSessionView"];
export type CoachEvidence = NonNullable<CoachSession["evidence"]>[number];
export type CoachObjective = CoachSession["objective_id"];
export type CoachScope = CoachSession["scope"];
export type CoachResponse = components["schemas"]["CoachResponse"];
export type ExerciseWorkspace = components["schemas"]["ExerciseWorkspaceResponse"];
export type ExerciseDraft = components["schemas"]["ExerciseDraftView"];
export type ExerciseResult = components["schemas"]["ExerciseResultView"];
export type FollowupView = components["schemas"]["FollowupView"];
export type OutageHistory = components["schemas"]["OutageHistory"];
export type OutageWorkspace = components["schemas"]["OutageWorkspace"];
export type OutageResult = components["schemas"]["OutageResult"];
