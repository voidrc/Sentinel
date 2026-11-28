import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import type { Target } from "../types";

export function Handles() {
	const [tab, setTab] = useState<"active" | "suspected">("active");
	const [targets, setTargets] = useState<Target[]>([]);

	useEffect(() => {
		const path =
			tab === "active"
				? "/targets?status=active&include_suspected=true"
				: "/targets?status=suspected";
		api
			.get<Target[]>(path)
			.then(setTargets)
			.catch(() => setTargets([]));
	}, [tab]);

	return (
		<div>
			<h2>Handles</h2>
			<div className="tabs">
				<button
					className={tab === "active" ? "tab active" : "tab"}
					onClick={() => setTab("active")}
				>
					Active
				</button>
				<button
					className={tab === "suspected" ? "tab active" : "tab"}
					onClick={() => setTab("suspected")}
				>
					Suspected
				</button>
			</div>
			<p className="muted">
				{tab === "active"
					? "Every resolved bot, including those also marked suspected."
					: "Bots that matched a provided sample keyword."}
			</p>
			<table>
				<thead>
					<tr>
						<th>Handle</th>
						<th>Name</th>
						<th>Status</th>
					</tr>
				</thead>
				<tbody>
					{targets.map((t) => (
						<tr key={t.id}>
							<td>
								<Link to={`/targets/${t.handle}`}>@{t.handle}</Link>
							</td>
							<td>{t.display_name ?? "—"}</td>
							<td>
								<span className={`badge ${t.status}`}>{t.status}</span>
							</td>
						</tr>
					))}
					{!targets.length && (
						<tr>
							<td colSpan={3} className="muted">
								nothing here yet
							</td>
						</tr>
					)}
				</tbody>
			</table>
		</div>
	);
}
