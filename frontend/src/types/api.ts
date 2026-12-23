/**
 * Typed API DTOs mirroring docs/api-contract.md.
 *
 * These types describe only what the server contract guarantees. Client code
 * must never invent fields (scores, behaviour, roles) the server owns.
 */

export type SessionStatus = "ACTIVE" | "ESCALATED" | "COMPLETED";

export type MessageRole = "learner" | "margaret";

export interface TranscriptMessageDto {
  message_id: string;
  role: MessageRole;
  text: string;
  timestamp: string;
  behaviour: string | null;
}

export interface SessionSnapshotDto {
  session_id: string;
  status: SessionStatus;
  trainer_mode: boolean;
  created_at: string;
  last_activity_at: string;
  turn_count: number;
  behaviour_summary: {
    current: string | null;
    distribution: Record<string, number>;
  };
  evaluation: unknown | null;
  evaluation_error: string | null;
  transcript: TranscriptMessageDto[];
}

export interface CreateSessionResponseDto {
  session_id: string;
  status: SessionStatus;
  trainer_mode: boolean;
  created_at: string;
  opening_message: TranscriptMessageDto;
}

export interface TurnResponseDto {
  turn_id: string;
  client_turn_id: string;
  learner_message: TranscriptMessageDto;
  margaret_message: TranscriptMessageDto;
  session_status: SessionStatus;
  trainer_hints: {
    margaret_state: string;
    distress_flag: boolean;
    escalation_recommended: boolean;
    coaching_note: string;
  } | null;
}

export interface EscalateResponseDto {
  session_id: string;
  status: SessionStatus;
  escalated_at: string | null;
  reason: string | null;
  support_message: string;
}

export interface EndSessionResponseDto {
  session_id: string;
  status: SessionStatus;
  ended_at: string;
  turn_count: number;
  evaluation_pending: boolean;
}

/** Typed error envelope from the API contract. */
export interface ApiErrorShape {
  error: {
    code: string;
    message: string;
    request_id: string;
  };
}

export class ApiError extends Error {
  readonly code: string;
  readonly requestId: string;
  readonly status: number;

  constructor(
    status: number,
    code: string,
    message: string,
    requestId: string,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }

  /** Session is gone (expired, restarted process, unknown id). */
  get isNotFound(): boolean {
    return this.status === 404 && this.code === "session_not_found";
  }

  /** Transient failure where retrying the same turn id is documented. */
  get isRetryable(): boolean {
    return (
      this.status === 0 ||
      this.status === 429 ||
      this.status === 503 ||
      this.code === "network_error" ||
      this.code === "provider_unavailable" ||
      this.code === "capacity_exceeded"
    );
  }
}
