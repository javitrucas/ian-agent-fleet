// Types for the spaced-repetition flashcards API (`/api/flashcards/*`).

export type FlashcardGrade = "again" | "hard" | "good" | "easy";
export type FlashcardState = "new" | "learning" | "review" | "relearning";
export type FlashcardType = "vocab" | "phrase" | "grammar" | "conjugation";
export type FlashcardAudioSide = "front" | "example" | "back";

export interface FlashcardCounts {
  total: number;
  new: number;
  learning: number;
  review: number;
  suspended: number;
  due_today: number;
}

export interface FlashcardDeck {
  id: number;
  name: string;
  language: string;
  native_language: string;
  description: string;
  created_at: string;
  counts?: FlashcardCounts;
}

export interface Flashcard {
  id: number;
  deck_id: number;
  front: string;
  back: string;
  example: string;
  example_translation: string;
  notes: string;
  tags: string[];
  card_type: FlashcardType;
  state: FlashcardState;
  due_at: string;
  interval_days: number;
  ease: number;
  reps: number;
  lapses: number;
  learning_step: number;
  created_at: string;
  updated_at: string;
  suspended: boolean;
}

export interface FlashcardDeckStatsRow extends FlashcardCounts {
  deck_id: number;
  name: string;
}

export interface FlashcardStats {
  due_today: number;
  due_reviews: number;
  new_available_today: number;
  new: number;
  learning: number;
  review: number;
  suspended: number;
  total: number;
  reviewed_today: number;
  streak_days: number;
  studied_today: boolean;
  retention_30d: number | null;
  reviews_30d: number;
  per_deck: FlashcardDeckStatsRow[];
}

export interface FlashcardRemaining {
  new: number;
  learning: number;
  review: number;
  total: number;
}

export type FlashcardIntervals = Partial<Record<FlashcardGrade, string>>;

export interface FlashcardReviewNext {
  card: Flashcard | null;
  intervals: FlashcardIntervals;
  remaining: FlashcardRemaining;
  deck: FlashcardDeck | null;
}

export interface FlashcardReviewResult {
  status: "reviewed";
  card: Flashcard;
  grade: FlashcardGrade;
  next_in: string;
  due_at: string;
  next: FlashcardReviewNext;
}

export interface FlashcardDecksResponse {
  decks: FlashcardDeck[];
  stats: FlashcardStats;
}

export interface FlashcardDeckCardsResponse {
  deck: FlashcardDeck;
  cards: Flashcard[];
  stats: FlashcardStats;
}

export interface FlashcardInput {
  front: string;
  back: string;
  example?: string;
  example_translation?: string;
  notes?: string;
  tags?: string[];
  card_type?: FlashcardType;
}

export interface FlashcardAddResponse {
  status: string;
  created: Flashcard[];
  duplicates: { id: number; front: string }[];
  errors: string[];
}
