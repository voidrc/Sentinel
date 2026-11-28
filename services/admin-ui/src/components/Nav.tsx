import { NavLink } from "react-router-dom";
import { useAuth } from "../auth";

const LINKS = [
	{ to: "/", label: "Dashboard" },
	{ to: "/handles", label: "Handles" },
	{ to: "/graph", label: "Graph" },
	{ to: "/targets", label: "Targets" },
	{ to: "/sessions", label: "Sessions", roles: ["admin"] },
];

export function Nav() {
	const { user, logout } = useAuth();
	const links = LINKS.filter(
		(l) => !l.roles || (user && l.roles.includes(user.role)),
	);
	return (
		<aside className="nav">
			<h1 className="brand">Sentinel</h1>
			{links.map((l) => (
				<NavLink key={l.to} to={l.to} end={l.to === "/"}>
					{l.label}
				</NavLink>
			))}
			<div className="nav-footer">
				<span className="user">
					{user?.username} · {user?.role}
				</span>
				<button onClick={() => void logout()}>Sign out</button>
			</div>
		</aside>
	);
}
