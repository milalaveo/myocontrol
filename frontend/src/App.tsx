import { GlobalTheme } from '@carbon/react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import ErrorBoundary from './components/ErrorBoundary'
import WorkspaceLayout from './components/WorkspaceLayout'
import { AuthProvider } from './context/AuthContext'
import LoginPage from './pages/LoginPage'
import RegistryPage from './pages/RegistryPage'
import RecordingsPage from './pages/RecordingsPage'
import RecordingDetailPage from './pages/RecordingDetailPage'
import DatasetDetailPage from './pages/DatasetDetailPage'
import ResultComparisonPage from './pages/ResultComparisonPage'
import HowItWorksPage from './pages/HowItWorksPage'
import WorkstationJobsPage from './pages/WorkstationJobsPage'

export default function App() {
  return (
    <ErrorBoundary>
      <GlobalTheme theme="white">
        <BrowserRouter>
          <Routes>
            <Route path="/how-it-works" element={<HowItWorksPage />} />
            <Route path="*" element={<AuthenticatedApp />} />
          </Routes>
        </BrowserRouter>
      </GlobalTheme>
    </ErrorBoundary>
  )
}

function AuthenticatedApp() {
  return (
    <AuthProvider>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route element={<WorkspaceLayout />}>
          <Route path="/recordings" element={<RecordingsPage />} />
          <Route path="/recordings/:id" element={<RecordingDetailPage />} />
          <Route path="/datasets/:id" element={<DatasetDetailPage />} />
          <Route path="/experiments" element={<RegistryPage key="runs" collection="runs" />} />
          <Route path="/experiments/jobs" element={<WorkstationJobsPage />} />
          <Route
            path="/experiments/:id"
            element={<RegistryPage key="run-detail" collection="runs" />}
          />
          <Route path="/models" element={<RegistryPage key="models" collection="models" />} />
          <Route
            path="/models/:id"
            element={<RegistryPage key="model-detail" collection="models" />}
          />
          <Route path="/results" element={<RegistryPage key="results" collection="results" />} />
          <Route path="/results/compare" element={<ResultComparisonPage />} />
          <Route
            path="/results/:id"
            element={<RegistryPage key="result-detail" collection="results" />}
          />
        </Route>
        <Route path="*" element={<Navigate to="/experiments" replace />} />
      </Routes>
    </AuthProvider>
  )
}
