export interface User {
	id: string;
	username: string;
	role: string;
	is_active: boolean;
	last_login_at: string | null;
}

export interface SearchStatus {
	state: "stopped" | "running" | "paused" | "stopping" | "failed";
	started_at: string | null;
	last_error: string | null;
	mode: "list" | "brute_force" | "both";
}

export interface Stats {
	targets: number;
	suspects: number;
	runs: number;
}

export interface Target {
	id: string;
	handle: string;
	tg_id: number | null;
	username: string | null;
	display_name: string | null;
	bio: string | null;
	status: string;
	score: number | null;
	band: string | null;
	first_seen_at: string | null;
}

export interface Run {
	id: string;
	name: string;
	desired_state: string;
	actual_state: string | null;
	started_at: string | null;
	stats: Record<string, unknown>;
}

export interface GraphData {
	nodes: Array<{
		id: string;
		type: string;
		ref: string;
		score?: number;
		band?: string;
	}>;
	edges: Array<{ source: string; target: string; kind: string }>;
}

export interface ListEntries {
	entries: string[];
	total: number;
}

export interface ListImportResult {
	added: number;
	duplicates: number;
	invalid: number;
}

export interface TgSession {
	id: string;
	label: string;
	status: string;
	phone_masked: string | null;
	tg_user_id: number | null;
	enabled: boolean;
	last_used_at: string | null;
	last_error: string | null;
}
