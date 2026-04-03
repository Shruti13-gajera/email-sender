import { Navigate, Route, Routes } from 'react-router-dom'
import './App.css'
import { DashboardPage } from './pages/DashboardPage'
import { TrackerPage } from './pages/TrackerPage'

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<DashboardPage />} />
      <Route path="/t/:messageId" element={<TrackerPage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
