import { useEffect, useState, type ChangeEvent, type FormEvent } from "react";
import { api } from "../api";
import type { ListEntries, ListImportResult } from "../types";

const MAX_UPLOAD_BYTES = 1024 * 1024 * 1024; // strict 1 GiB

export function Targets() {
	const [tab, setTab] = useState<"targets" | "keywords" | "sources">("targets");
	return (
		<div>
			<h2>Targets</h2>
			<div className="tabs">
				<button
					className={tab === "targets" ? "tab active" : "tab"}
					onClick={() => setTab("targets")}
				>
					Target Handles
				</button>
				<button
					className={tab === "keywords" ? "tab active" : "tab"}
					onClick={() => setTab("keywords")}
				>
					Sample Keywords
				</button>
				<button
					className={tab === "sources" ? "tab active" : "tab"}
					onClick={() => setTab("sources")}
				>
					Web Sources
				</button>
			</div>
			{tab === "targets" && (
				<ManagedList
					kind="targets"
					itemLabel="handle"
					placeholder="@shop_bot"
					hint="Plain text, one handle per line. Handles must end in bot, 5–32 chars, letters/digits/underscore."
				/>
			)}
			{tab === "keywords" && (
				<ManagedList
					kind="keywords"
					itemLabel="keyword"
					placeholder="sample keyword"
					hint="Plain text, one keyword per line. Matching ignores case, Unicode variants, spaces and punctuation. Minimum 4 letters/digits."
				/>
			)}
			{tab === "sources" && (
				<ManagedList
					kind="sources"
					itemLabel="URL"
					placeholder="https://example.com/bot-directory"
					hint="Plain text, one URL per line (http/https). These pages are scanned for Telegram handle links during search."
				/>
			)}
		</div>
	);
}

function ManagedList({
	kind,
	itemLabel,
	placeholder,
	hint,
}: {
	kind: "targets" | "keywords" | "sources";
	itemLabel: string;
	placeholder: string;
	hint: string;
}) {
	const [page, setPage] = useState<ListEntries | null>(null);
	const [offset, setOffset] = useState(0);
	const [input, setInput] = useState("");
	const [result, setResult] = useState<ListImportResult | null>(null);
	const [error, setError] = useState("");
	const [busy, setBusy] = useState(false);
	const limit = 100;

	function load(off = offset) {
		api
			.get<ListEntries>(`/lists/${kind}?limit=${limit}&offset=${off}`)
			.then(setPage)
			.catch((err) => setError(err instanceof Error ? err.message : "failed"));
	}
	useEffect(() => {
		setInput("");
		setResult(null);
		setOffset(0);
		load(0);
	}, [kind]);

	async function add(e: FormEvent) {
		e.preventDefault();
		const entries = input.split(/\s*[\r\n]+\s*/).filter(Boolean);
		if (!entries.length) return;
		setBusy(true);
		setError("");
		setResult(null);
		try {
			setResult(
				await api.post<ListImportResult>(`/lists/${kind}`, { entries }),
			);
			setInput("");
			load(0);
			setOffset(0);
		} catch (err) {
			setError(err instanceof Error ? err.message : "failed");
		} finally {
			setBusy(false);
		}
	}

	async function upload(e: ChangeEvent<HTMLInputElement>) {
		const file = e.target.files?.[0];
		e.target.value = "";
		if (!file) return;
		setError("");
		setResult(null);
		if (file.size >= MAX_UPLOAD_BYTES) {
			setError(`${file.name} is too large (must be smaller than 1 GiB)`);
			return;
		}
		setBusy(true);
		try {
			setResult(
				await api.upload<ListImportResult>(`/lists/${kind}/upload`, file),
			);
			load(0);
			setOffset(0);
		} catch (err) {
			setError(err instanceof Error ? err.message : "upload failed");
		} finally {
			setBusy(false);
		}
	}

	return (
		<section>
			<p className="muted">{hint} Upload limit: strictly smaller than 1 GiB.</p>
			<form onSubmit={add} className="list-form">
				<textarea
					rows={4}
					placeholder={`one ${itemLabel} per line, e.g.\n${placeholder}`}
					value={input}
					onChange={(e) => setInput(e.target.value)}
				/>
				<button disabled={busy || !input.trim()}>Add {itemLabel}s</button>
				<label className={busy ? "file-upload disabled" : "file-upload"}>
					or upload .txt
					<input
						type="file"
						accept=".txt,text/plain"
						disabled={busy}
						onChange={(e) => void upload(e)}
					/>
				</label>
				{busy && <span className="muted">Working…</span>}
			</form>
			{result && (
				<p className="muted">
					added {result.added}
					{result.duplicates > 0 && ` · duplicates ${result.duplicates}`}
					{result.invalid > 0 && ` · invalid ${result.invalid}`}
				</p>
			)}
			{error && <div className="error">{error}</div>}
			<table>
				<thead>
					<tr>
						<th>{itemLabel}</th>
					</tr>
				</thead>
				<tbody>
					{(page?.entries ?? []).map((entry) => (
						<tr key={entry}>
							<td>
								<code>{entry}</code>
							</td>
						</tr>
					))}
					{page && !page.entries.length && (
						<tr>
							<td className="muted">empty</td>
						</tr>
					)}
				</tbody>
			</table>
			{page && page.total > limit && (
				<div className="pager">
					<button
						disabled={offset === 0}
						onClick={() => {
							const o = offset - limit;
							setOffset(o);
							load(o);
						}}
					>
						Prev
					</button>
					<span className="muted">
						{offset + 1}–{Math.min(offset + limit, page.total)} of {page.total}
					</span>
					<button
						disabled={offset + limit >= page.total}
						onClick={() => {
							const o = offset + limit;
							setOffset(o);
							load(o);
						}}
					>
						Next
					</button>
				</div>
			)}
		</section>
	);
}
