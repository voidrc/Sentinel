import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api } from "../api";
import type { Target } from "../types";

export function TargetDetailPage() {
	const { handle } = useParams<{ handle: string }>();
	const [target, setTarget] = useState<Target | null>(null);

	useEffect(() => {
		if (!handle) return;
		api
			.get<Target>(`/targets/${handle}`)
			.then(setTarget)
			.catch(() => setTarget(null));
	}, [handle]);

	if (!target) return <p className="muted">loading…</p>;

	return (
		<div>
			<h2>
				@{target.handle}{" "}
				<span className={`badge ${target.status}`}>{target.status}</span>
			</h2>
			<div className="card">
				<dl className="meta">
					<dt>Display name</dt>
					<dd>{target.display_name ?? "—"}</dd>
					<dt>Username</dt>
					<dd>{target.username ?? "—"}</dd>
					<dt>Status</dt>
					<dd>{target.status}</dd>
					<dt>Bio</dt>
					<dd>{target.bio ?? "—"}</dd>
				</dl>
			</div>
		</div>
	);
}
