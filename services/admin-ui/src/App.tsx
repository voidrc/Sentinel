import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./auth";
import { Nav } from "./components/Nav";
import { Dashboard } from "./pages/Dashboard";
import { GraphPage } from "./pages/Graph";
import { Handles } from "./pages/Handles";
import { Login } from "./pages/Login";
import { Sessions } from "./pages/Sessions";
import { TargetDetailPage } from "./pages/TargetDetail";
import { Targets } from "./pages/Targets";

export default function App() {
	const { user, loading } = useAuth();
	if (loading) return <div className="loading">loading…</div>;
	if (!user) return <Login />;
	return (
		<div className="shell">
			<Nav />
			<main>
				<Routes>
					<Route path="/" element={<Dashboard />} />
					<Route path="/handles" element={<Handles />} />
					<Route path="/targets" element={<Targets />} />
					<Route path="/targets/:handle" element={<TargetDetailPage />} />
					<Route path="/graph" element={<GraphPage />} />
					{user.role === "admin" && (
						<Route path="/sessions" element={<Sessions />} />
					)}
					<Route path="*" element={<Navigate to="/" replace />} />
				</Routes>
			</main>
		</div>
	);
}
