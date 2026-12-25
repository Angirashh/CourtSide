export type UserRole = 'ORGANISER' | 'OPERATOR' | 'PLAYER'

export interface User {
  id: string
  name: string
  first_name: string | null
  last_name: string | null
  email: string | null
  phone: string | null
  role: UserRole
  is_superadmin: boolean
  created_at: string
}

export interface TokenResponse {
  access_token: string
  token_type: string
  role: UserRole
  user: User
  tournament_id?: string | null
}

export interface OrganiserSignupResponse {
  status: string
  message: string
}

export interface PendingOrganiser {
  id: string
  name: string
  email: string | null
  phone: string | null
  created_at: string
}

export type TournamentFormat = 'GROUP_KNOCKOUT' | 'SWISS_KNOCKOUT' | 'KNOCKOUT' | 'TEAM_FRIENDLY' | 'ROUND_ROBIN'
export type TournamentType = 'INDIVIDUAL' | 'TEAM'
export type EventFormat = Exclude<TournamentFormat, 'TEAM_FRIENDLY' | 'ROUND_ROBIN'>
export type TournamentEvent = 'singles' | 'doubles'
export type TeamMatchType = 'SINGLES' | 'DOUBLES' | 'MIXED_DOUBLES'
export type TournamentCategory = 'CORPORATE' | 'COLLEGE' | 'JUNIOR' | 'FRIENDLY'
export type TournamentStatus = 'DRAFT' | 'SCHEDULING' | 'IN_PROGRESS' | 'COMPLETED'
export type MatchStage = 'GROUP' | 'SWISS' | 'KNOCKOUT' | 'CROSSOVER' | 'ROUND_ROBIN'
export type MatchStatus = 'SCHEDULED' | 'IN_PROGRESS' | 'COMPLETED'
export type RegistrationStatus = 'NOT_OPEN' | 'OPEN' | 'CLOSED'

export interface Court {
  id: string
  tournament_id: string
  name: string
  hourly_rate: number
  available_from_minutes: number
}

export interface Player {
  id: string
  tournament_id: string
  athlete_id: string | null
  name: string
  seed: number | null
  is_placeholder: boolean
  is_withdrawn: boolean
  withdrawn_at: string | null
  withdrawal_reason: string | null
  team: 'A' | 'B' | null
  is_captain: boolean
  team_id: string | null
}

export interface AthleteSearchResult {
  id: string
  name: string
  phone: string | null
  email: string | null
  club_or_city: string | null
  tournaments_played: number
  matches_won: number
}

export interface Match {
  id: string
  tournament_id: string
  stage: MatchStage
  round_num: number
  group_id: string | null
  player1_id: string | null
  player2_id: string | null
  winner_id: string | null
  court_id: string | null
  scheduled_start_time: string | null
  scheduled_end_time: string | null
  status: MatchStatus
  actual_start_time: string | null
  actual_end_time: string | null
  is_completed: boolean
  is_bye: boolean
  is_walkover: boolean
  is_no_result: boolean
  scores: { p1: number; p2: number }[] | null
  operator_role: UserRole | null
}

// Phase 2.1's live-scoring engine -- the operator/viewer-facing state shape for an
// individual match being scored point by point, distinct from `Match` above (the old
// one-shot flow's shape). `status` is a plain string, not `MatchStatus`: a LiveMatch row can
// be PENDING, a 4th value `MatchStatus` doesn't have.
export interface LiveGame {
  g: number
  s1: number
  s2: number
  winner: 1 | 2 | null
}

export interface LiveMatchState {
  id: string
  status: string
  court: string | null
  side1: string
  side2: string
  game_no: number
  s1: number
  s2: number
  games: LiveGame[]
  seq: number
}

export interface Tournament {
  id: string
  name: string
  format: TournamentFormat
  tournament_type: TournamentType
  event_formats: Partial<Record<TournamentEvent, EventFormat>> | null
  team_config: TeamTieConfig | null
  scoring: ScoringConfig
  category: TournamentCategory | null
  status: TournamentStatus
  match_duration_minutes: number
  rest_time_minutes: number
  shuttle_cost: number
  shuttle_matches_per_unit: number
  venue: string | null
  venue_link: string | null
  tournament_date: string | null
  registration_status: RegistrationStatus
  max_players: number | null
  created_at: string
  updated_at: string
}

// Phase 2.1's live-scoring engine: per-tournament game rules, organiser-overridable, never
// derived from category. Default (pre-filled server-side) is standard badminton.
export interface ScoringConfig {
  points_to_win: number
  win_by: number
  cap: number
  best_of: number
}

export interface CourtBookingWindow {
  booked_from: string
  booked_until: string
  duration_minutes: number
  billed_hours: number
  court_cost: number
}

export interface ScheduleSummary {
  generated_at: string
  makespan_minutes: number
  total_billable_hours: number
  total_estimated_cost: number
  flat_booking_cost: number
  savings: number
  court_bookings: Record<string, CourtBookingWindow>
}

export interface CourtRescheduleResponse {
  court_id: string
  delta_minutes: number
  shifted_matches_count: number
  booking: CourtBookingWindow | null
}

export interface TournamentDetail extends Tournament {
  courts: Court[]
  players: Player[]
  matches: Match[]
  schedule_summary: ScheduleSummary | null
  teams: TournamentTeam[]
  team_ties: TeamTie[]
}

export interface TeamTieConfig {
  singles_matches: number
  doubles_matches: number
  mixed_doubles_matches: number
  max_singles_per_player: number
  max_doubles_per_player: number
  max_mixed_doubles_per_player: number
  match_order: TeamMatchType[]
  completion_mode: 'MAJORITY' | 'PLAY_ALL'
}

export interface TournamentTeam {
  id: string
  tournament_id: string
  name: string
  seed: number | null
  captain_player_id: string | null
  player_ids: string[]
}

export interface TeamTieGame {
  id: string
  order_num: number
  match_type: TeamMatchType
  team1_player_ids: string[] | null
  team2_player_ids: string[] | null
  winner_team_id: string | null
  scores: { p1: number; p2: number }[] | null
  court_id: string | null
  scheduled_start_time: string | null
  scheduled_end_time: string | null
  actual_start_time: string | null
  actual_end_time: string | null
  status: MatchStatus
  is_completed: boolean
  is_skipped: boolean
}

export interface TeamTie {
  id: string
  tournament_id: string
  stage: MatchStage
  round_num: number
  group_id: string | null
  team1_id: string | null
  team2_id: string | null
  winner_team_id: string | null
  is_draw: boolean
  is_completed: boolean
  lineups_locked: boolean
  my_team_id?: string | null
  games: TeamTieGame[]
}

// =====================================================================
// PUBLIC (UNAUTHENTICATED) SHOWCASE
// =====================================================================
export interface PublicLiveMatch {
  id: string
  stage: MatchStage
  round_num: number
  round_label: string
  court_name: string | null
  player1_name: string
  player2_name: string
}

export interface PublicCourtMatch {
  id: string
  stage: MatchStage
  round_num: number
  round_label: string
  status: MatchStatus
  scheduled_start_time: string | null
  player1_name: string
  player2_name: string
  player1_is_placeholder: boolean
  player2_is_placeholder: boolean
}

export interface PublicCourtQueue {
  court_id: string
  court_name: string
  matches: PublicCourtMatch[]
  more_upcoming: number
}

export interface TeamFriendlyResult {
  winner: 'A' | 'B' | null
  team_a_matches_won: number
  team_b_matches_won: number
  team_a_point_diff: number
  team_b_point_diff: number
}

export interface PublicTournamentSummary {
  id: string
  name: string
  format: TournamentFormat
  tournament_type: TournamentType
  category: TournamentCategory | null
  status: TournamentStatus
  venue: string | null
  venue_link: string | null
  tournament_date: string | null
  earliest_match_start_time: string | null
  players_count: number
  participant_names: string[]
  courts_count: number
  registration_status: RegistrationStatus
  max_players: number | null
  created_at: string
  live_matches: PublicLiveMatch[]
  court_queues: PublicCourtQueue[]
  champion_name: string | null
  runner_up_name: string | null
  team_friendly_result: TeamFriendlyResult | null
  matches_completed: number
  matches_total: number
}

export interface PublicTournamentDetail {
  id: string
  name: string
  format: TournamentFormat
  event_formats: Partial<Record<TournamentEvent, EventFormat>> | null
  category: TournamentCategory | null
  status: TournamentStatus
  venue: string | null
  venue_link: string | null
  tournament_date: string | null
  registration_status: RegistrationStatus
  max_players: number | null
  courts: Court[]
  players: Player[]
  matches: Match[]
  tournament_type: TournamentType
  teams: TournamentTeam[]
  team_config: TeamTieConfig | null
  team_ties: TeamTie[]
}

export interface TeamStandingRow {
  rank: number
  team_id: string
  team_name: string
  matches_played: number
  matches_won: number
  matches_lost: number
  matches_drawn: number
  match_points: number
  games_won: number
  games_lost: number
  points_won: number
  points_lost: number
}

export type PublicTeamStandings = Record<string, TeamStandingRow[]>

export interface PublicStandingRow {
  rank: number
  player_id: string
  player_name: string
  matches_played: number
  matches_won: number
  matches_lost: number
  games_won: number
  games_lost: number
  points_won: number
  points_lost: number
  match_points: number
}

export type PublicStandings = Record<string, PublicStandingRow[]>

export interface PublicHubStats {
  live_tournaments: number
  upcoming_tournaments: number
  matches_completed_live: number
  courts_in_use: number
  athletes_in_competition: number
}

export interface ScheduleGenerationResponse {
  tournament_id: string
  status: string
  makespan_minutes: number
  total_billable_hours: number
  total_estimated_cost: number
  flat_booking_cost: number
  savings: number
  court_bookings: Record<string, CourtBookingWindow>
  scheduled_matches_count: number
}

// Schedule generation runs in the background (docs/deployment_aws.md WI-2) -- POST
// generate-schedule returns this immediately, then GET schedule-runs/{run_id} is polled for
// the outcome. ScheduleGenerationResponse above becomes that poll's terminal `summary`.
export interface ScheduleRunAccepted {
  run_id: string
  status: string
}

export type ScheduleRunStatus = "QUEUED" | "RUNNING" | "DONE" | "FAILED" | "APPLIED" | "SUPERSEDED"

export interface ScheduleRunStatusResponse {
  run_id: string
  status: ScheduleRunStatus
  error: string | null
  summary: ScheduleGenerationResponse | null
}

export interface CoOrganiser {
  organiser_id: string
  name: string
  email: string | null
  phone: string | null
  added_at: string
}

export interface OperatorInvite {
  operator_id: string
  name: string
  tournament_id: string
  invite_code: string
}

export interface OperatorCourtInfo {
  id: string
  name: string
}

export interface OperatorStatus {
  operator_id: string
  name: string
  email: string | null
  phone: string | null
  invited_at: string
  is_revoked: boolean
  is_busy: boolean
  current_court: OperatorCourtInfo | null
  current_match_id: string | null
}

export interface WithdrawResponse {
  player: Player
  walkover_matches: Match[]
}

export interface PlayerImportResult {
  added: Player[]
  skipped_count: number
}

export interface MyRegistration {
  tournament_id: string
  tournament_name: string
  tournament_format: TournamentFormat
  tournament_status: TournamentStatus
  tournament_date: string | null
  venue: string | null
  player_id: string
  seed: number | null
  is_withdrawn: boolean
}

export interface NextMatch {
  match_id: string
  round_label: string
  court_name: string | null
  status: 'SCHEDULED' | 'IN_PROGRESS'
  scheduled_start_time: string | null
  opponent_name: string
  opponent_is_placeholder: boolean
}

export interface AthleteTournamentHistoryEntry {
  tournament_id: string
  tournament_name: string
  tournament_date: string
  category: TournamentCategory | null
  format: TournamentFormat
  tournament_status: TournamentStatus
  seed: number | null
  final_placement: number | null
  points_earned: number
  matches_played: number
  matches_won: number
  win_rate_percentage: number
}

/** One genuinely-played match from the athlete's point of view -- `games` is [[mine, theirs], ...]. */
export interface AthleteFormResult {
  match_id: string
  won: boolean
  opponent_name: string
  opponent_athlete_id: string | null
  tournament_id: string
  tournament_name: string
  stage: MatchStage
  games: [number, number][]
}

export interface AthleteRival {
  opponent_name: string
  opponent_athlete_id: string | null
  played: number
  won: number
  lost: number
}

/** Match-level stats derived on read by the backend (byes, walkovers and no-results excluded). */
export interface AthleteInsights {
  titles: number
  runner_ups: number
  podiums: number
  best_finish: number | null
  current_streak_kind: 'W' | 'L' | null
  current_streak_length: number
  longest_win_streak: number
  recent_form: AthleteFormResult[] // newest first
  games_won: number
  games_lost: number
  game_win_rate_percentage: number
  points_won: number
  points_lost: number
  avg_point_margin_per_game: number
  straight_game_wins: number
  comeback_wins: number
  deciding_games_played: number
  deciding_games_won: number
  close_games_played: number
  close_games_won: number
  knockout_matches_played: number
  knockout_matches_won: number
  opponents_faced: number
  biggest_win: AthleteFormResult | null
  rivals: AthleteRival[]
}

export interface AthleteCategoryStats {
  category: TournamentCategory | null
  tournaments_played: number
  matches_played: number
  matches_won: number
  matches_lost: number
  win_rate_percentage: number
  insights?: AthleteInsights
}

export type Gender = 'MALE' | 'FEMALE' | 'PREFER_NOT_TO_SAY'
export type DominantHand = 'LEFT' | 'RIGHT'
export type PreferredFormat = 'SINGLES' | 'DOUBLES' | 'MIXED_DOUBLES'

/** Shape returned by both `GET /athletes/me` and `GET /athletes/{id}` -- identical whether
    you're looking at your own profile or someone else's. */
export interface MyAthleteProfile {
  id: string
  name: string
  club_or_city: string | null
  gender: Gender | null
  dominant_hand: DominantHand | null
  preferred_formats: PreferredFormat[]
  bio: string | null
  tournaments_played: number
  matches_played: number
  matches_won: number
  matches_lost: number
  win_rate_percentage: number
  history: AthleteTournamentHistoryEntry[]
  stats_by_category: AthleteCategoryStats[]
  /** Optional so an older backend deploy (pre-insights) still renders the basic profile. */
  insights?: AthleteInsights
}

export interface ApiErrorBody {
  detail?: string | { msg: string }[]
  message?: string
}
