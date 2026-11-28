import { useEffect, useState, type FormEvent } from "react";
import { api } from "../api";
import type { GraphData } from "../types";

const CONNECTIONS = [
	{ value: "all", label: "All" },
	{ value: "wallets", label: "Wallets" },
	{ value: "bio_urls", label: "Bio URLs" },
] as const;

export function GraphPage() {
	const [seed, setSeed] = useState("");
	const [connection, setConnection] = useState<string>("all");
	const [data, setData] = useState<GraphData | null>(null);
	const [shared, setShared] = useState<{ wallet: string; targets: string[] }[]>(
		[],
	);

	async function search(e: FormEvent) {
		e.preventDefault();
		if (!seed) return;
		const g = await api.get<GraphData>(
			`/graph/${encodeURIComponent(seed)}?depth=2&connection=${connection}`,
		);
		setData(g);
	}

	useEffect(() => {
		if (!seed || !data) return;
		api
			.get<GraphData>(
				`/graph/${encodeURIComponent(seed)}?depth=2&connection=${connection}`,
			)
			.then(setData)
			.catch(() => {});
	}, [connection]);

	useEffect(() => {
		api
			.get<{ wallet: string; targets: string[] }[]>("/graph/wallets/shared")
			.then(setShared)
			.catch(() => setShared([]));
	}, []);

	return (
		<div>
			<h2>Link graph</h2>
			<form onSubmit={search} className="filters">
				<input
					placeholder="target handle (e.g. shopbot)"
					value={seed}
					onChange={(e) => setSeed(e.target.value)}
				/>
				<select
					value={connection}
					onChange={(e) => setConnection(e.target.value)}
					title="connection filter"
				>
					{CONNECTIONS.map((c) => (
						<option key={c.value} value={c.value}>
							{c.label}
						</option>
					))}
				</select>
				<button>expand</button>
			</form>

			{data && <GraphView data={data} />}

			{shared.length > 0 && (
				<section>
					<h3>Shared wallets</h3>
					<table>
						<thead>
							<tr>
								<th>Wallet</th>
								<th>Targets</th>
							</tr>
						</thead>
						<tbody>
							{shared.map((w) => (
								<tr key={w.wallet}>
									<td>
										<code className="small">{w.wallet}</code>
									</td>
									<td>{w.targets.map((t) => `@${t}`).join(", ")}</td>
								</tr>
							))}
						</tbody>
					</table>
				</section>
			)}
		</div>
	);
}

function GraphView({ data }: { data: GraphData }) {
	const W = 720;
	const H = 480;
	const cx = W / 2;
	const cy = H / 2;
	const n = data.nodes.length;
	const pos = new Map<string, [number, number]>();
	data.nodes.forEach((node, i) => {
		if (i === 0) pos.set(node.id, [cx, cy]);
		else {
			const angle = (2 * Math.PI * (i - 1)) / Math.max(1, n - 1);
			const r = Math.min(W, H) / 2.4;
			pos.set(node.id, [cx + r * Math.cos(angle), cy + r * Math.sin(angle)]);
		}
	});
	const color = (t: string) =>
		(
			({
				target: "#c0392b",
				wallet: "#e67e22",
				invite: "#8e44ad",
				url: "#27ae60",
			}) as Record<string, string>
		)[t] ?? "#2980b9";

	return (
		<svg width={W} height={H} className="graph">
			{data.edges.map((e, i) => {
				const [x1, y1] = pos.get(e.source) ?? [0, 0];
				const [x2, y2] = pos.get(e.target) ?? [0, 0];
				return (
					<line
						key={i}
						x1={x1}
						y1={y1}
						x2={x2}
						y2={y2}
						stroke={e.kind === "bio_link" ? "#27ae60" : "#555"}
					/>
				);
			})}
			{data.nodes.map((node) => {
				const [x, y] = pos.get(node.id) ?? [0, 0];
				return (
					<g key={node.id}>
						<circle
							cx={x}
							cy={y}
							r={node.type === "target" ? 10 : 6}
							fill={color(node.type)}
						/>
						<text
							x={x}
							y={y - 12}
							textAnchor="middle"
							fontSize={10}
							fill="#ccc"
						>
							{node.ref}
						</text>
					</g>
				);
			})}
		</svg>
	);
}
