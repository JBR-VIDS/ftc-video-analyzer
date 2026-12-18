import { useEffect, useState } from 'react'
import { NavLink, Route, Routes, useLocation } from 'react-router-dom'
import { api } from './api.js'
import Dashboard from './pages/Dashboard.jsx'
import Recoil from './pages/Recoil.jsx'
import Season from './pages/Season.jsx'
import Settings from './pages/Settings.jsx'
import NewMatch from './pages/NewMatch.jsx'
import MatchWorkspace from './pages/MatchWorkspace.jsx'
import Report from './pages/Report.jsx'
import Team from './pages/Team.jsx'
import Phone from './pages/Phone.jsx'
import AI from './pages/AI.jsx'

function Sidebar() {
  const [teams, setTeams] = useState([])
  const location = useLocation()
  useEffect(() => { api.teams().then(setTeams).catch(() => {}) }, [location.pathname])

  return (
    <aside className="sidebar">
      <div className="brand">
        <div className="brand-mark">FV</div>
        <div className="brand-name">FTC Video Analyzer<span>Match analytics</span></div>
      </div>
      <NavLink to="/" end className="nav-link">Season</NavLink>
      <NavLink to="/recoil" className="nav-link">Recoil 16311</NavLink>
      <NavLink to="/matches" end className="nav-link">Matches</NavLink>
      <NavLink to="/phone" className="nav-link">Phone recorder</NavLink>
      <NavLink to="/settings" className="nav-link">Settings</NavLink>
      <div className="nav-section">Advanced</div>
      <NavLink to="/matches/new" className="nav-link">Add match by hand</NavLink>
      <NavLink to="/ai" className="nav-link">AI detection</NavLink>
      {teams.length > 0 && <div className="nav-section">Teams</div>}
      {teams.map((t) => (
        <NavLink key={t.number} to={`/teams/${t.number}`} className="nav-link">
          {t.number}{t.name ? ` · ${t.name}` : ''}
        </NavLink>
      ))}
      <div className="sidebar-foot">
        Data stays on this computer.<br />
        <a href={api.allJsonUrl()} download="ftc-analyzer-export.json">Export all data</a>
      </div>
    </aside>
  )
}

export default function App() {
  return (
    <div className="shell">
      <Sidebar />
      <main className="main">
        <Routes>
          <Route path="/" element={<Season />} />
          <Route path="/recoil" element={<Recoil />} />
          <Route path="/matches" element={<Dashboard />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="/matches/new" element={<NewMatch />} />
          <Route path="/matches/:id" element={<MatchWorkspace />} />
          <Route path="/matches/:id/report" element={<Report />} />
          <Route path="/teams/:number" element={<Team />} />
          <Route path="/phone" element={<Phone />} />
          <Route path="/ai" element={<AI />} />
          <Route path="*" element={<div className="empty"><h2>Page not found</h2></div>} />
        </Routes>
      </main>
    </div>
  )
}
