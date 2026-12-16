import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import { AppErrorBoundary } from './components/shared/AppErrorBoundary'
import { installDesktopFetchHeader } from './lib/clientContext'
import { installPreloadRecovery } from './lib/preloadRecovery'

installDesktopFetchHeader()
installPreloadRecovery()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <AppErrorBoundary>
      <App />
    </AppErrorBoundary>
  </StrictMode>,
)
