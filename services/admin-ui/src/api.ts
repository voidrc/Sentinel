const BASE = "/api";

export class ApiError extends Error {
	status: number;
	constructor(status: number, message: string) {
		super(message);
		this.status = status;
	}
}

export function getToken(): string | null {
	return localStorage.getItem("sentinel_token");
}
export function setToken(token: string | null): void {
	if (token) localStorage.setItem("sentinel_token", token);
	else localStorage.removeItem("sentinel_token");
}

async function request<T>(path: string, opts: RequestInit = {}): Promise<T> {
	const headers: Record<string, string> = {
		"Content-Type": "application/json",
		...(opts.headers as Record<string, string>),
	};
	const token = getToken();
	if (token) headers.Authorization = `Bearer ${token}`;
	const res = await fetch(`${BASE}${path}`, { ...opts, headers });
	if (res.status === 401) {
		setToken(null);
		throw new ApiError(401, "unauthorized");
	}
	if (!res.ok) {
		const body = await res.text();
		throw new ApiError(res.status, body || res.statusText);
	}
	return (await res.json()) as T;
}

export const api = {
	get: <T>(path: string) => request<T>(path),
	post: <T>(path: string, body?: unknown) =>
		request<T>(path, { method: "POST", body: JSON.stringify(body ?? {}) }),
	put: <T>(path: string, body?: unknown) =>
		request<T>(path, { method: "PUT", body: JSON.stringify(body ?? {}) }),
	patch: <T>(path: string, body?: unknown) =>
		request<T>(path, { method: "PATCH", body: JSON.stringify(body ?? {}) }),
	delete: <T>(path: string) => request<T>(path, { method: "DELETE" }),
	upload: <T>(path: string, file: File) =>
		request<T>(path, {
			method: "POST",
			body: file,
			headers: { "Content-Type": "text/plain" },
		}),
};

export function wsUrl(): string {
	const proto = location.protocol === "https:" ? "wss" : "ws";
	return `${proto}://${location.host}/api/ws`;
}
