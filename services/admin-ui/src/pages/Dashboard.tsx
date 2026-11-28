import { useEffect, useRef, useState } from "react";
import { api, wsUrl } from "../api";
import { useAuth } from "../auth";
import type { Run, SearchStatus, Stats } from "../types";

interface LiveEvent {
	at: string;
	text: string;
}

export function Dashboard() {
	const { user } = useAuth();
	const [search, setSearch] = useState<SearchStatus | null>(null);
	const [busy, setBusy] = useState(false);
	const [error, setError] = useState("");
	const [statusError, setStatusError] = useState("");
	const canControl = user?.role === "admin" || user?.role === "investigator";
	const [stats, setStats] = useState<Stats | null>(null);
	const [runs, setRuns] = useState<Run[]>([]);
	const [events, setEvents] = useState<LiveEvent[]>([]);
	const wsRef = useRef<WebSocket | null>(null);

	useEffect(() => {
		api
			.get<Stats>("/stats")
			.then(setStats)
			.catch(() => setStats(null));
		api
			.get<Run[]>("/runs")
			.then(setRuns)
			.catch(() => setRuns([]));
		const ws = new WebSocket(wsUrl());
		wsRef.current = ws;
		ws.onmessage = (ev) => {
			setEvents((prev) =>
				[
					{ at: new Date().toLocaleTimeString(), text: ev.data as string },
					...prev,
				].slice(0, 50),
			);
		};
		return () => ws.close();
	}, []);

	useEffect(() => {
		if (busy) return;
		let active = true;
		let timer: ReturnType<typeof setTimeout>;
		async function refresh() {
			try {
				const status = await api.get<SearchStatus>("/search");
				if (active) {
					setSearch(status);
					setStatusError("");
				}
				const latestStats = await api.get<Stats>("/stats").catch(() => null);
				if (active && latestStats) setStats(latestStats);
			} catch {
				if (active) {
					setSearch(null);
					setStatusError("Search status unavailable");
				}
			}
			if (active) timer = setTimeout(refresh, 3000);
		}
		void refresh();
		return () => {
			active = false;
			clearTimeout(timer);
		};
	}, [busy]);

	async function control(action: "start" | "pause" | "resume" | "stop") {
		setBusy(true);
		setError("");
		try {
			setSearch(await api.post<SearchStatus>(`/search/${action}`));
		} catch (err) {
			setError(err instanceof Error ? err.message : "Search control failed");
		} finally {
			setBusy(false);
		}
	}

	async function setMode(mode: SearchStatus["mode"]) {
		setError("");
		try {
			setSearch(await api.put<SearchStatus>("/search/mode", { mode }));
		} catch (err) {
			setError(err instanceof Error ? err.message : "Mode change failed");
		}
	}

	return (
		<div>
			<h2>Dashboard</h2>
			<section className="card search-controls" aria-label="Search controls">
				<div className="search-actions">
					<h3>Search</h3>
					<span role="status" className="badge">
						{search?.state ?? "unavailable"}
					</span>
					{canControl && (
						<>
							<select
								value={search?.mode ?? "both"}
								disabled={
									!search || !["stopped", "failed"].includes(search.state)
								}
								onChange={(e) =>
									void setMode(e.target.value as SearchStatus["mode"])
								}
								title="Discovery source"
							>
								<option value="both">List + brute force</option>
								<option value="list">Handle list only</option>
								<option value="brute_force">Brute force only</option>
							</select>
							<button
								disabled={
									busy ||
									!search ||
									!["stopped", "failed"].includes(search.state)
								}
								onClick={() => void control("start")}
							>
								Start search
							</button>
							<button
								disabled={
									busy ||
									!search ||
									!["running", "paused"].includes(search.state)
								}
								onClick={() =>
									void control(search?.state === "paused" ? "resume" : "pause")
								}
							>
								{search?.state === "paused" ? "Resume" : "Pause"}
							</button>
							<button
								className="danger"
								disabled={
									busy ||
									!search ||
									!["running", "paused"].includes(search.state)
								}
								onClick={() => void control("stop")}
							>
								Stop
							</button>
						</>
					)}
					{busy && <span className="muted">Applying…</span>}
				</div>
				<p className="muted">
					Pause finishes in-flight batches before waiting. Resume continues the
					current search; starting after Stop begins a new search.
				</p>
				{!canControl && (
					<p className="muted">
						Only admins and investigators can control searches.
					</p>
				)}
				{(error || statusError || search?.last_error) && (
					<p className="error" role="alert">
						{error || statusError || search?.last_error}
					</p>
				)}
			</section>
			{stats && (
				<div className="cards">
					<Card label="Targets" value={stats.targets} />
					<Card label="Suspects" value={stats.suspects} highlight />
					<Card label="Runs" value={stats.runs} />
				</div>
			)}
			<div className="split">
				<section>
					<h3>Recent runs</h3>
					<table>
						<thead>
							<tr>
								<th>Name</th>
								<th>Desired</th>
								<th>Actual</th>
								<th>Started</th>
							</tr>
						</thead>
						<tbody>
							{runs.map((r) => (
								<tr key={r.id}>
									<td>{r.name}</td>
									<td>{r.desired_state}</td>
									<td>{r.actual_state ?? "—"}</td>
									<td>{r.started_at ?? "—"}</td>
								</tr>
							))}
						</tbody>
					</table>
				</section>
				<section>
					<h3>Live pipeline events</h3>
					<div className="events">
						{events.length === 0 && (
							<p className="muted">waiting for events…</p>
						)}
						{events.map((e, i) => (
							<div key={i} className="event">
								<span className="muted">{e.at}</span> <code>{e.text}</code>
							</div>
						))}
					</div>
				</section>
			</div>
		</div>
	);
}

function Card({
	label,
	value,
	highlight,
}: {
	label: string;
	value: number;
	highlight?: boolean;
}) {
	return (
		<div className={`card stat${highlight ? " highlight" : ""}`}>
			<div className="stat-value">{value}</div>
			<div className="stat-label">{label}</div>
		</div>
	);
}
