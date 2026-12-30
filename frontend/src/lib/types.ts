export type JobStatus =
  | "queued"
  | "extracting"
  | "translating"
  | "rebuilding"
  | "completed"
  | "failed"
  | "cancelled";

export interface GlossaryEntry {
  source: string;
  target: string;
}

export interface JobOptions {
  source_lang: string;
  target_lang: "fr";
  preserve_names: boolean;
  preserve_codes: boolean;
  glossary: GlossaryEntry[];
  provider: string;
}

export interface PreviewBlock {
  label: string | null;
  text: string;
}

export interface SourcePreview {
  kind: string;
  summary: string;
  total_blocks: number;
  total_characters: number;
  blocks: PreviewBlock[];
  warnings: string[];
}

export interface JobProgress {
  percent: number;
  message: string;
  chunks_completed: number;
  chunks_total: number;
  current_page: number | null;
  completed_pages: number | null;
  total_pages: number | null;
  current_chapter: string | null;
  current_chapter_index: number | null;
  completed_chapters: number | null;
  total_chapters: number | null;
  eta_seconds: number | null;
  attempts: number;
}

export interface JobStats {
  segments_total: number;
  segments_translated: number;
  chunks_total: number;
  chunks_completed: number;
  characters_total: number;
  images_preserved: number;
  assets_verified: number;
}

export interface IntegrityReport {
  verified: boolean;
  assets_total: number;
  assets_unchanged: number;
  images_total: number;
  images_unchanged: number;
  notes: string[];
}

export interface JobState {
  id: string;
  filename: string;
  format: string;
  media_type: string;
  size_bytes: number;
  created_at: number;
  updated_at: number;
  status: JobStatus;
  options: JobOptions;
  provider_requested: string;
  provider_used: string | null;
  provider_used_label: string | null;
  provider_is_demo: boolean;
  progress: JobProgress;
  stats: JobStats;
  error: string | null;
  error_code: string | null;
  preview: SourcePreview | null;
  output_filename: string | null;
  integrity: IntegrityReport | null;
  warnings: string[];
  completed_at: number | null;
}

export interface JobSummary {
  id: string;
  filename: string;
  format: string;
  size_bytes: number;
  status: JobStatus;
  created_at: number;
  updated_at: number;
  percent: number;
  provider_used_label: string | null;
}

export interface ProviderDescriptor {
  id: string;
  label: string;
  description: string;
  kind: string;
  is_local: boolean;
  requires_key: boolean;
  is_demo: boolean;
  available: boolean;
  detail: string;
  model: string | null;
}

export interface FormatDescriptor {
  format_id: string;
  label: string;
  description: string;
  extensions: string[];
  media_type: string;
  preservation: string;
}

export interface AppConfig {
  app_name: string;
  version: string;
  formats: FormatDescriptor[];
  supported_extensions: string[];
  providers: ProviderDescriptor[];
  default_provider: string;
  auto_order: string[];
  target_lang: string;
  chunk_max_chars: number;
  retention_hours: number;
  ocr_enabled: boolean;
  limits: {
    words: number | null;
    pages: number | null;
    files: number | null;
    bytes: number | null;
  };
  privacy: string;
}
